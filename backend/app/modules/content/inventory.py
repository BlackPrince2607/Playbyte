"""Load aggregate inventory and demand, then claim generation work for needed categories."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.common.errors import AppError
from app.infrastructure.postgres.models import (
    Category,
    ContentCategoryPolicy,
    ContentItem,
    ContentItemExposure,
    ContentTopic,
    GamePlay,
    GenerationRejection,
    GenerationRun,
    Moment,
    MomentView,
    Response,
    User,
    UserInterest,
)
from app.modules.content.demand import (
    CATEGORIES,
    ESTIMATED_COST_PER_CALL_USD,
    LANGUAGES,
    DemandSignals,
    GenerationDecision,
    InventoryPolicy,
    InventorySnapshot,
    available_inventory,
    decide_generation,
    generation_job_slots,
    normalize_pool_allowlist,
    select_fair_jobs,
    split_model_call_budget,
    validate_generation_count,
    withhold_hidden_generation,
)
from app.modules.content.topics import PUBLICATION_LOCK_KEY

log = logging.getLogger("maja.content.demand")

# Find-the-difference pairs are filed under scene categories such as city and garden.
MEMORY_GAME_ITEM_TYPES = frozenset({"spot_pair", "spot_difference", "find_the_difference", "memory", "memory_pair"})


def feed_can_show(moment: Moment) -> bool:
    """Mirror the feed's checks that hide cards users cannot see."""
    from app.modules.content.verification import moment_deliverable

    if getattr(moment, "scoring_mode", None) == "correct_option":
        options = list(getattr(moment, "options", None) or [])
        if len(options) != 4 or sum(bool(getattr(option, "is_correct", False)) for option in options) != 1:
            return False
    return moment_deliverable(
        getattr(moment, "prompt", "") or "",
        list(getattr(moment, "options", None) or []),
        scoring_mode=getattr(moment, "scoring_mode", None),
        content_format=getattr(moment, "content_format", None),
        quality_details=getattr(moment, "quality_details", None),
    )


def item_can_show(item: ContentItem, peers: list[dict]) -> bool:
    """Game items held for review or rejected are not delivered, so they are not inventory."""
    from app.modules.content.verification import game_item_deliverable

    return game_item_deliverable(
        {
            "id": item.id,
            "type": item.type,
            "locale": item.locale,
            "answer": item.answer,
            "aliases": list(item.aliases or []),
            "attributes": item.attributes or {},
            "media": item.media or [],
            "facts": item.facts or [],
            "hints": list(item.hints or []),
            "source": item.source,
        },
        peers=peers,
    )


def _policy(row: ContentCategoryPolicy | None) -> InventoryPolicy:
    from app.modules.runtime_config.store import current_config

    inventory = current_config()["inventory"]
    return InventoryPolicy(
        min_inventory=int(inventory["minInventory"]),
        target_inventory=int(inventory["targetInventory"]),
        max_inventory=int(inventory["maxInventory"]),
        generation_batch_size=int(inventory["generationBatchSize"]),
        category_priority=float(getattr(row, "category_priority", 1) or 1) if row is not None else 1.0,
        cooldown_hours=int(inventory["cooldownHours"]),
    )


async def collect_inventory(session: AsyncSession, *, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    categories = {
        row.slug: row.id
        for row in await session.scalars(select(Category).where(Category.slug.in_(CATEGORIES)))
    }
    policies = {
        row.category_slug: row
        for row in await session.scalars(select(ContentCategoryPolicy))
    }
    topics = {topic.id: topic for topic in await session.scalars(select(ContentTopic))}

    moments = list(
        await session.scalars(
            select(Moment)
            .options(selectinload(Moment.options))
            .where(Moment.category_id.in_(list(categories.values()) or [UUID(int=0)]))
        )
    )
    moment_ids = [moment.id for moment in moments]
    viewed: set[UUID] = set()
    answered: set[UUID] = set()
    view_counts: dict[UUID, int] = {}
    skip_counts: dict[UUID, int] = {}
    response_counts: dict[UUID, int] = {}
    if moment_ids:
        for moment_id, status, count in await session.execute(
            select(MomentView.moment_id, MomentView.interaction_status, func.count())
            .where(MomentView.moment_id.in_(moment_ids))
            .group_by(MomentView.moment_id, MomentView.interaction_status)
        ):
            viewed.add(moment_id)
            view_counts[moment_id] = view_counts.get(moment_id, 0) + int(count)
            if status == "SKIPPED":
                skip_counts[moment_id] = skip_counts.get(moment_id, 0) + int(count)
        for moment_id, count in await session.execute(
            select(Response.moment_id, func.count())
            .where(Response.moment_id.in_(moment_ids))
            .group_by(Response.moment_id)
        ):
            answered.add(moment_id)
            response_counts[moment_id] = int(count)

    active_user_ids = set(
        await session.scalars(select(User.id).where(User.status == "active", User.is_bot.is_(False)))
    )
    user_interest_rows = list(await session.execute(select(UserInterest.user_id, UserInterest.category_id)))
    selectors: dict[UUID, set[str]] = {}
    actors_with_selection: set[str] = set()
    for user_id, category_id in user_interest_rows:
        if user_id not in active_user_ids:
            continue
        selectors.setdefault(category_id, set()).add(f"u:{user_id}")
        actors_with_selection.add(f"u:{user_id}")
    active_users = len(actors_with_selection)

    plays = list(await session.scalars(select(GamePlay)))
    game_plays = len(plays)

    approved_items = list(await session.scalars(select(ContentItem).where(ContentItem.status == "approved")))
    item_peers = [
        {"id": row.id, "type": row.type, "locale": row.locale, "answer": row.answer, "aliases": list(row.aliases or [])}
        for row in approved_items
    ]
    items = [item for item in approved_items if item_can_show(item, item_peers)]
    exposed_items = set(await session.scalars(select(ContentItemExposure.content_item_id)))

    recent_topics = list(
        await session.scalars(
            select(ContentTopic).where(ContentTopic.discovered_at >= now - timedelta(hours=4))
        )
    )

    runs = list(
        await session.scalars(
            select(GenerationRun)
            .where(GenerationRun.category.is_not(None))
            .order_by(GenerationRun.started_at.desc())
        )
    )
    pending_reviews = list(
        await session.scalars(
            select(GenerationRejection).where(GenerationRejection.review_status == "pending")
        )
    )

    snapshots: list[InventorySnapshot] = []
    signals: dict[str, DemandSignals] = {}
    slug_by_id = {category_id: slug for slug, category_id in categories.items()}

    for slug in CATEGORIES:
        category_id = categories.get(slug)
        category_moments = [moment for moment in moments if moment.category_id == category_id]
        selected = len(selectors.get(category_id, set())) if category_id else 0
        views = sum(view_counts.get(moment.id, 0) for moment in category_moments)
        responses = sum(response_counts.get(moment.id, 0) for moment in category_moments)
        skips = sum(skip_counts.get(moment.id, 0) for moment in category_moments)
        polls = [moment for moment in category_moments if moment.scoring_mode != "correct_option"]
        trivia = [moment for moment in category_moments if moment.scoring_mode == "correct_option"]
        poll_answers = sum(response_counts.get(moment.id, 0) for moment in polls)
        poll_views = sum(view_counts.get(moment.id, 0) for moment in polls)
        trivia_answers = sum(response_counts.get(moment.id, 0) for moment in trivia)
        trivia_views = sum(view_counts.get(moment.id, 0) for moment in trivia)
        category_topics = [topic for topic in topics.values() if topic.category == slug]
        fresh_trends = sum(
            1
            for topic in category_topics
            if topic.topic_status not in {"EXPIRED", "INVALIDATED", "ARCHIVED"}
            and (topic.expires_at is None or topic.expires_at > now)
            and topic.content_class in {"trending", "current_event"}
        )
        new_trends = sum(1 for topic in recent_topics if topic.category == slug and topic.content_class in {"trending", "current_event"})
        stale_topics = sum(
            1
            for topic in category_topics
            if topic.topic_status in {"EXPIRED", "EXPIRING"} or (topic.expires_at is not None and topic.expires_at <= now)
        )
        game_items = [
            item
            for item in items
            if (slug in (item.categories or []) or (slug == "memory-games" and item.type in MEMORY_GAME_ITEM_TYPES))
            and (item.expires_at is None or item.expires_at > now)
        ]
        signals[slug] = DemandSignals(
            category=slug,
            selected_users=selected,
            active_users=active_users,
            selection_share=(selected / active_users) if active_users else 0.0,
            consumption_rate=(responses / views) if views else 0.0,
            poll_participation=(poll_answers / poll_views) if poll_views else 0.0,
            trivia_completion=(trivia_answers / trivia_views) if trivia_views else 0.0,
            game_completion=min(1.0, game_plays / max(1, len(game_items))) if game_items else 0.0,
            recent_skips=skips,
            engagement=(responses / views) if views else 0.0,
            fresh_trends=fresh_trends,
            new_trends=new_trends,
            stale_topics=stale_topics,
        )
        for language in LANGUAGES:
            snapshot = InventorySnapshot(category=slug, language=language)
            locale_prefix = "hi" if language == "hi" else "en"
            lang_items = [item for item in game_items if (item.locale or "en").lower().startswith(locale_prefix)]
            snapshot.game_items = len(lang_items)
            snapshot.game_exposed = sum(1 for item in lang_items if item.id in exposed_items)
            for moment in category_moments:
                if (moment.content_lang or "en") != language:
                    continue
                topic = topics.get(moment.topic_id) if moment.topic_id else None
                topic_inactive = topic is not None and (
                    topic.topic_status in {"EXPIRED", "INVALIDATED", "ARCHIVED"}
                    or (topic.expires_at is not None and topic.expires_at <= now)
                )
                card_expired = moment.ends_at is not None and moment.ends_at <= now
                started = moment.starts_at is None or moment.starts_at <= now
                eligible = moment.status == "live" and started and not card_expired and not topic_inactive
                if eligible and not feed_can_show(moment):
                    # Cards the feed hides, such as three-option trivia or rejected answers,
                    # cannot serve users, so they do not count as available inventory.
                    eligible = False
                if moment.status == "live":
                    snapshot.live += 1
                    if not card_expired and not topic_inactive:
                        snapshot.unexpired += 1
                if moment.status in {"draft", "ready", "scheduled"}:
                    snapshot.drafts += 1
                details = moment.quality_details if isinstance(getattr(moment, "quality_details", None), dict) else {}
                if details.get("outcome") == "review" or details.get("editorialStatus") == "review":
                    snapshot.review_holds += 1
                if card_expired or topic_inactive or moment.status in {"closed", "retired"}:
                    snapshot.expired += 1
                if not eligible:
                    continue
                snapshot.active_eligible += 1
                if moment.id in viewed or moment.id in answered:
                    snapshot.exposed += 1
                    snapshot.consumed += 1
                else:
                    snapshot.unseen += 1
                if moment.scoring_mode == "correct_option":
                    audience = max(selected, 1)
                    if response_counts.get(moment.id, 0) >= audience and moment.id in answered:
                        snapshot.answered_trivia += 1
                else:
                    snapshot.active_polls += 1
                if (moment.content_class or "") in {"evergreen", "educational"}:
                    snapshot.evergreen += 1
                starts = moment.starts_at or moment.created_at
                if starts is not None:
                    if starts.tzinfo is None:
                        starts = starts.replace(tzinfo=UTC)
                    from app.modules.runtime_config.store import current_config

                    if now - starts <= timedelta(hours=int(current_config()["freshness"]["freshHours"])):
                        snapshot.fresh += 1
            if slug == "memory-games" and snapshot.game_items:
                snapshot.active_eligible += max(0, snapshot.game_items - snapshot.game_exposed)
                snapshot.unseen += max(0, snapshot.game_items - snapshot.game_exposed)
            snapshots.append(snapshot)

    return {
        "now": now,
        "snapshots": snapshots,
        "signals": signals,
        "policies": {slug: _policy(policies.get(slug)) for slug in CATEGORIES},
        "runs": runs,
        "pendingReviews": pending_reviews,
        "slug_by_id": slug_by_id,
    }


def _last_run(runs: list[GenerationRun], category: str, language: str) -> GenerationRun | None:
    for run in runs:
        if run.category == category and run.language == language:
            return run
    return None


def build_decisions(data: dict, *, ignore_cooldown: bool = False) -> list[GenerationDecision]:
    from app.modules.runtime_config.store import current_config

    now = data["now"]
    max_batch = int(current_config()["generation"]["maxBatchPerCall"])
    decisions: list[GenerationDecision] = []
    for snapshot in data["snapshots"]:
        last = _last_run(data["runs"], snapshot.category, snapshot.language)
        in_progress = bool(
            last
            and last.status == "running"
            and last.started_at
            and now - (last.started_at if last.started_at.tzinfo else last.started_at.replace(tzinfo=UTC)) < timedelta(hours=1)
        )
        inventory_then = None
        if last and last.notes and last.notes.startswith("available="):
            try:
                inventory_then = int(last.notes.split("=", 1)[1].split()[0])
            except ValueError:
                inventory_then = None
        decisions.append(
            decide_generation(
                data["signals"][snapshot.category],
                snapshot,
                data["policies"][snapshot.category],
                now=now,
                last_generated_at=last.started_at if last else None,
                inventory_at_last_generation=inventory_then,
                generation_in_progress=in_progress,
                last_run_unproductive=bool(
                    last
                    and (
                        last.status == "failed"
                        or (last.status in {"published", "partial"} and int(last.published or 0) == 0)
                    )
                ),
                ignore_cooldown=ignore_cooldown,
                max_batch_per_call=max_batch,
            )
        )
    return decisions


async def claim_generation_plan(
    session: AsyncSession,
    *,
    max_calls: int | None = None,
    pools: list[dict[str, str]] | list[str] | str | None = None,
    ignore_cooldown: bool = False,
    trigger: str = "manual",
) -> dict:
    """Choose category/language jobs and record them as running so concurrent refreshes skip them."""
    try:
        allowlist = normalize_pool_allowlist(pools)
    except ValueError as exc:
        raise AppError("invalid_generation_pools", str(exc), 400) from exc
    from app.modules.runtime_config.store import current_config, refresh_runtime_config

    await refresh_runtime_config(session)
    cfg = current_config()
    if not cfg["flags"]["generationEnabled"]:
        return {
            "jobs": [],
            "decisions": [],
            "estimatedCostUsd": 0,
            "modelCalls": 0,
            "allowlistApplied": allowlist is not None,
            "ignoreCooldownApplied": bool(ignore_cooldown),
            "requestedPools": [],
            "generationDisabled": True,
        }
    if trigger == "scheduled" and not cfg["generation"]["scheduleEnabled"]:
        return {
            "jobs": [],
            "decisions": [],
            "estimatedCostUsd": 0,
            "modelCalls": 0,
            "allowlistApplied": allowlist is not None,
            "ignoreCooldownApplied": bool(ignore_cooldown),
            "requestedPools": [],
            "scheduleDisabled": True,
            "scheduleCron": cfg["generation"]["scheduleCron"],
        }
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": PUBLICATION_LOCK_KEY + 1})
    data = await collect_inventory(session)
    decisions = build_decisions(data, ignore_cooldown=ignore_cooldown)
    allowed_categories = set(cfg["generation"]["categories"])
    allowed_languages = set(cfg["generation"]["languages"])
    disabled_pools = set(cfg["generation"]["disabledPools"])
    decisions = [
        decision
        for decision in decisions
        if decision.category in allowed_categories
        and decision.language in allowed_languages
        and f"{decision.category}:{decision.language}" not in disabled_pools
    ]
    if allowlist is not None:
        decisions = [decision for decision in decisions if (decision.category, decision.language) in allowlist]
    else:
        from app.modules.feed.availability import disabled_category_slugs

        withhold_hidden_generation(decisions, disabled_category_slugs())
    configured_limit = int(cfg["generation"]["maxModelCallsPerRun"])
    limit = min(max_calls, configured_limit) if max_calls is not None else configured_limit

    def last_attempt(decision: GenerationDecision) -> float:
        last = _last_run(data["runs"], decision.category, decision.language)
        if last is None or last.started_at is None:
            return 0.0
        started = last.started_at if last.started_at.tzinfo else last.started_at.replace(tzinfo=UTC)
        return started.timestamp()

    # Least recently attempted shortages go first so a failing category cannot occupy every run.
    decisions.sort(key=lambda decision: (0 if decision.reason == "below-minimum" else 1, last_attempt(decision), -decision.priority))
    ordered = list(decisions)
    budget = int(cfg["generation"]["maxModelCallsPerRun"]) if limit is None else limit
    generation_budget, verification_budget = split_model_call_budget(budget)
    planned = select_fair_jobs(ordered, generation_job_slots(budget))
    for decision in planned:
        policy = data["policies"][decision.category]
        try:
            validate_generation_count(
                available=int(decision.inventory.get("available", 0) or 0),
                count=decision.count,
                policy=policy,
                max_batch_per_call=int(cfg["generation"]["maxBatchPerCall"]),
            )
        except ValueError as exc:
            raise AppError("invalid_generation_count", str(exc), 400) from exc
        if allowlist is not None and (decision.category, decision.language) not in allowlist:
            raise AppError("invalid_generation_pools", "Planner selected a pool outside the allowlist", 400)
    jobs = []
    for decision in planned:
        run = GenerationRun(
            status="running",
            category=decision.category,
            language=decision.language,
            trigger_reason=decision.reason,
            estimated_cost_usd=decision.estimated_cost_usd,
            model_calls=1,
            candidates=decision.count,
            notes=f"available={decision.inventory.get('available', 0)}",
        )
        session.add(run)
        await session.flush()
        jobs.append(
            {
                "runId": str(run.id),
                "category": decision.category,
                "language": decision.language,
                "count": decision.count,
                "reason": decision.reason,
                "priority": decision.priority,
                "quizOnly": decision.quiz_only,
                "estimatedCostUsd": decision.estimated_cost_usd,
            }
        )
    log.info("generation_plan jobs=%s skipped=%s", len(jobs), len(decisions) - len(planned))
    return {
        "jobs": jobs,
        "decisions": [decision_payload(decision) for decision in decisions],
        "estimatedCostUsd": round(sum(job["estimatedCostUsd"] for job in jobs), 4),
        "modelCalls": budget,
        "generationCallBudget": generation_budget,
        "verificationCallBudget": verification_budget,
        "claimedJobs": len(jobs),
        "unclaimedPools": [
            {"category": decision.category, "language": decision.language, "reason": "model-budget"}
            for decision in decisions
            if decision.generate and (decision.category, decision.language) not in {
                (job["category"], job["language"]) for job in jobs
            }
        ],
        "allowlistApplied": allowlist is not None,
        "ignoreCooldownApplied": bool(ignore_cooldown),
        "requestedPools": [
            {"category": category, "language": language}
            for category, language in sorted(allowlist or ())
        ],
    }


def decision_payload(decision: GenerationDecision) -> dict:
    return {
        "category": decision.category,
        "language": decision.language,
        "generate": decision.generate,
        "count": decision.count,
        "priority": decision.priority,
        "demandScore": decision.demand_score,
        "reason": decision.reason,
        "quizOnly": decision.quiz_only,
        "inventory": decision.inventory,
    }


async def inventory_report(session: AsyncSession) -> dict:
    from app.modules.feed.availability import disabled_category_slugs

    data = await collect_inventory(session)
    hidden = disabled_category_slugs()
    decisions = {
        (d.category, d.language): d
        for d in withhold_hidden_generation(build_decisions(data), hidden)
    }
    runs: list[GenerationRun] = data["runs"]
    pending_holds: dict[tuple[str, str], int] = {}
    for rejection in data.get("pendingReviews") or []:
        key = (str(rejection.category or ""), str(rejection.language or "en"))
        pending_holds[key] = pending_holds.get(key, 0) + 1
    rows = []
    for snapshot in data["snapshots"]:
        decision = decisions[(snapshot.category, snapshot.language)]
        signal = data["signals"][snapshot.category]
        policy = data["policies"][snapshot.category]
        category_runs = [run for run in runs if run.category == snapshot.category and run.language == snapshot.language]
        finished = [run for run in category_runs if run.status in {"published", "partial", "failed"}]
        successes = [run for run in finished if run.status in {"published", "partial"} and run.published > 0]
        candidates = sum(run.candidates for run in category_runs)
        rejected = sum(run.rejected for run in category_runs)
        review_holds = snapshot.review_holds + pending_holds.get((snapshot.category, snapshot.language), 0)
        rows.append(
            {
                "category": snapshot.category,
                "language": snapshot.language,
                "inventory": available_inventory(snapshot),
                "activeEligible": snapshot.active_eligible,
                "fresh": snapshot.fresh,
                "expired": snapshot.expired,
                "unseen": snapshot.unseen,
                "exposed": snapshot.exposed,
                "consumed": snapshot.consumed,
                "live": snapshot.live,
                "unexpired": snapshot.unexpired,
                "drafts": snapshot.drafts,
                "reviewHolds": review_holds,
                "publiclyHidden": snapshot.category in hidden,
                "answeredTrivia": snapshot.answered_trivia,
                "activePolls": snapshot.active_polls,
                "evergreen": snapshot.evergreen,
                "gameItems": snapshot.game_items,
                "gameExposed": snapshot.game_exposed,
                "minimumInventory": policy.min_inventory,
                "targetInventory": policy.target_inventory,
                "maximumInventory": policy.max_inventory,
                "selectedUsers": signal.selected_users,
                "selectionShare": round(signal.selection_share, 4),
                "consumptionRate": round(signal.consumption_rate, 4),
                "pollParticipation": round(signal.poll_participation, 4),
                "triviaCompletion": round(signal.trivia_completion, 4),
                "gameCompletion": round(signal.game_completion, 4),
                "recentSkips": signal.recent_skips,
                "engagement": round(signal.engagement, 4),
                "demandScore": decision.demand_score,
                "generationPriority": decision.priority,
                "generationReason": decision.reason,
                "needsGeneration": decision.generate,
                "generationEligible": decision.generate,
                "generationFrequency": len(category_runs),
                "generationSuccessRate": round(len(successes) / len(finished), 4) if finished else None,
                "rejectionRate": round(rejected / candidates, 4) if candidates else None,
                "estimatedGenerationCostUsd": round(
                    sum(float(run.estimated_cost_usd or 0) for run in category_runs), 4
                ),
                "belowMinimum": available_inventory(snapshot) < policy.min_inventory,
            }
        )
    by_category: dict[str, dict] = {}
    by_language = {"en": 0, "hi": 0}
    for row in rows:
        bucket = by_category.setdefault(row["category"], {"en": 0, "hi": 0, "total": 0})
        bucket[row["language"]] = row["inventory"]
        bucket["total"] += row["inventory"]
        by_language[row["language"]] += row["inventory"]
    return {
        "inventoryByCategory": by_category,
        "inventoryByLanguage": by_language,
        "categories": rows,
        "estimatedCostPerCallUsd": ESTIMATED_COST_PER_CALL_USD,
    }
