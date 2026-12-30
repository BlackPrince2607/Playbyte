"""Claim generation work for the grounded pipeline."""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.errors import AppError
from app.infrastructure.postgres.models import GenerationRun
from app.modules.content.budget import (
    PIPELINE,
    Budget,
    PoolState,
    decide_pool,
    needs_generation,
    needs_verification,
    select_pools,
)
from app.modules.content.demand import (
    ESTIMATED_COST_PER_CALL_USD,
    available_inventory,
    demand_score,
    normalize_pool_allowlist,
    validate_generation_count,
)
from app.modules.content.lifecycle import aware
from app.modules.content.topics import PUBLICATION_LOCK_KEY

log = logging.getLogger("maja.content.grounded")
METRICS_MARKER = " metrics="
DEFERRED_PREFIX = "deferred="


def encode_notes(summary: str, metrics: dict[str, Any] | None) -> str:
    return summary + (METRICS_MARKER + json.dumps(metrics, separators=(",", ":"), sort_keys=True) if metrics else "")


def decode_metrics(notes: str | None) -> dict[str, Any]:
    if not notes or METRICS_MARKER not in notes:
        return {}
    try:
        value = json.loads(notes.split(METRICS_MARKER, 1)[1])
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def was_deferred(run: Any) -> bool:
    return str(getattr(run, "notes", "") or "").startswith(DEFERRED_PREFIX)


def pool_states(data: dict[str, Any], cfg: dict[str, Any], *, allowlist: frozenset | None,
                hidden: set[str] | frozenset[str]) -> list[PoolState]:
    now = data["now"]
    generation = cfg["generation"]
    by_pool: dict[tuple[str, str], list[Any]] = {}
    for run in data["runs"]:
        by_pool.setdefault((run.category, run.language), []).append(run)
    states: list[PoolState] = []
    for snapshot in data["snapshots"]:
        key = (snapshot.category, snapshot.language)
        if allowlist is not None and key not in allowlist:
            continue
        policy = data["policies"][snapshot.category]
        runs = [run for run in by_pool.get(key, []) if not was_deferred(run)]
        last = runs[0] if runs else None
        started = aware(last.started_at) if last else None
        in_progress = bool(last and last.status == "running" and started and (now - started).total_seconds() < 3600)
        failures = 0
        success = None
        for run in runs:
            if run.status == "running" and run is last and in_progress:
                continue
            if run.status in {"published", "partial"} and int(run.published or 0) > 0:
                success = aware(run.started_at)
                break
            if f"pipeline={PIPELINE}" not in str(run.notes or ""):
                # Failures of the earlier pipeline say nothing about this one.
                success = next((aware(r.started_at) for r in runs
                                if r.status in {"published", "partial"} and int(r.published or 0) > 0), None)
                break
            failures += 1
        blocked = None
        if snapshot.category not in generation["categories"]:
            blocked = "category-disabled"
        elif snapshot.language not in generation["languages"]:
            blocked = "language-disabled"
        elif f"{snapshot.category}:{snapshot.language}" in generation["disabledPools"]:
            blocked = "pool-disabled"
        elif allowlist is None and snapshot.category in hidden:
            blocked = "category-hidden"
        quizzes = max(0, snapshot.active_eligible - snapshot.active_polls) if snapshot.category != "memory-games" else 0
        states.append(PoolState(
            category=snapshot.category,
            language=snapshot.language,
            available=available_inventory(snapshot),
            unseen=snapshot.unseen,
            quizzes=quizzes,
            minimum=policy.min_inventory,
            target=policy.target_inventory,
            maximum=policy.max_inventory,
            demand=demand_score(data["signals"][snapshot.category], snapshot, policy),
            last_attempt=started,
            last_success=success,
            consecutive_failures=failures,
            in_progress=in_progress,
            blocked=blocked,
        ))
    return states


async def rotatable_cards(session: AsyncSession, now: Any) -> dict[tuple[str, str], list[str]]:
    """Seen, generated cards older than three days, oldest first.

    Hand-made cards and quizzes from before this pipeline are never candidates.
    """
    rows = await session.execute(text(
        """
        SELECT c.slug, COALESCE(m.content_lang, 'en'), m.id
        FROM moments m JOIN categories c ON c.id = m.category_id
        WHERE m.status = 'live' AND m.generation_batch_id IS NOT NULL
          AND (m.ends_at IS NULL OR m.ends_at > :now)
          AND COALESCE(m.starts_at, m.created_at) < :cutoff
          AND (m.quality_details ->> 'pipeline' = :pipeline OR COALESCE(m.scoring_mode, 'none') <> 'correct_option')
          AND (EXISTS (SELECT 1 FROM moment_views v WHERE v.moment_id = m.id)
               OR EXISTS (SELECT 1 FROM responses r WHERE r.moment_id = m.id))
        ORDER BY COALESCE(m.starts_at, m.created_at)
        """
    ), {"now": now, "cutoff": now - timedelta(hours=72), "pipeline": PIPELINE})
    out: dict[tuple[str, str], list[str]] = {}
    for slug, language, mid in rows:
        out.setdefault((slug, language), []).append(str(mid))
    return out


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


async def claim_grounded_plan(session: AsyncSession, *, max_calls: int | None = None, pools: Any = None,
                              ignore_cooldown: bool = False, trigger: str = "manual",
                              rotate: bool = True) -> dict[str, Any]:
    from app.modules.content.inventory import collect_inventory
    from app.modules.feed.availability import disabled_category_slugs
    from app.modules.runtime_config.store import current_config, refresh_runtime_config

    try:
        allowlist = normalize_pool_allowlist(pools)
    except ValueError as exc:
        raise AppError("invalid_generation_pools", str(exc), 400) from exc
    await refresh_runtime_config(session)
    cfg = current_config()
    settings = dict(cfg["generationBudget"])
    base: dict[str, Any] = {
        "pipeline": PIPELINE,
        "jobs": [],
        "decisions": [],
        "unclaimedPools": [],
        "estimatedCostUsd": 0,
        "modelCalls": 0,
        "allowlistApplied": allowlist is not None,
        "ignoreCooldownApplied": bool(ignore_cooldown),
        "requestedPools": [{"category": c, "language": lang} for c, lang in sorted(allowlist or ())],
        "settings": settings,
        "quality": cfg["quality"],
        "duplicates": cfg["duplicates"],
        "publishing": cfg["publishing"],
        "promptSuffix": cfg["generation"]["promptSuffix"],
        "promptOverrides": cfg["generation"]["promptOverrides"],
    }
    if not cfg["flags"]["generationEnabled"]:
        return {**base, "generationDisabled": True}
    if trigger == "scheduled" and not cfg["generation"]["scheduleEnabled"]:
        return {**base, "scheduleDisabled": True, "scheduleCron": cfg["generation"]["scheduleCron"]}

    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": PUBLICATION_LOCK_KEY + 1})
    data = await collect_inventory(session)
    now = data["now"]
    budget = Budget.from_config(settings, max_calls=max_calls)
    batch = int(cfg["generation"]["maxBatchPerCall"])
    states = pool_states(data, cfg, allowlist=allowlist, hidden=disabled_category_slugs())
    full = [s for s in states if s.maximum - s.available < batch and s.unseen < int(settings["minUnseen"])]
    if full and rotate and settings.get("rotateSeenCards", True):
        rotatable = await rotatable_cards(session, now)
        for state in full:
            state.rotatable = rotatable.get((state.category, state.language), [])
    plans = []
    for state in states:
        policy = data["policies"][state.category]
        limit = min(batch, policy.generation_batch_size) if state.available >= policy.target_inventory else batch
        plan = decide_pool(state, settings, now=now, batch=limit,
                           cooldown_hours=data["policies"][state.category].cooldown_hours,
                           ignore_cooldown=ignore_cooldown, forced=allowlist is not None)
        if plan.generate and not cfg["publishing"]["allowTrivia"]:
            if needs_verification(state.category):
                plan.quiz_target, plan.poll_target = 0, plan.count
            elif not needs_generation(state.category):
                plan.generate, plan.reason = False, "trivia-disabled"
        if plan.generate and not cfg["publishing"]["allowPolls"]:
            if state.category == "boys-girls":
                plan.generate, plan.reason = False, "polls-disabled"
            else:
                plan.quiz_target, plan.poll_target = plan.count, 0
        plans.append(plan)
    chosen, unclaimed = select_pools(plans, budget, settings, now=now)

    jobs = []
    for plan in chosen:
        state = plan.state
        try:
            validate_generation_count(available=max(0, state.available - len(plan.rotate)), count=plan.count,
                                      policy=data["policies"][state.category], max_batch_per_call=batch)
        except ValueError as exc:
            unclaimed.append({"category": state.category, "language": state.language, "reason": f"invalid-count:{exc}"})
            continue
        cost = ESTIMATED_COST_PER_CALL_USD if needs_generation(state.category) else 0.0
        run = GenerationRun(status="running", category=state.category, language=state.language,
                            trigger_reason=plan.reason, estimated_cost_usd=cost, model_calls=0,
                            candidates=plan.count, notes=f"available={state.available} pipeline={PIPELINE}")
        session.add(run)
        await session.flush()
        jobs.append({
            "runId": str(run.id), "category": state.category, "language": state.language, "count": plan.count,
            "reason": plan.reason, "priority": state.demand, "quizOnly": not needs_generation(state.category),
            "quizTarget": plan.quiz_target, "pollTarget": plan.poll_target, "estimatedCostUsd": cost,
            "available": state.available, "unseen": state.unseen, "rotate": plan.rotate,
        })
    log.info("grounded_plan jobs=%s unclaimed=%s", len(jobs), len(unclaimed))
    return {
        **base,
        "jobs": jobs,
        "decisions": [{
            "category": p.state.category, "language": p.state.language, "generate": p.generate, "count": p.count,
            "reason": p.reason, "priority": p.state.demand,
            "inventory": {"available": p.state.available, "unseen": p.state.unseen, "quizzes": p.state.quizzes},
            "lastAttemptAt": _iso(p.state.last_attempt), "lastSuccessAt": _iso(p.state.last_success),
            "consecutiveFailures": p.state.consecutive_failures,
        } for p in plans],
        "unclaimedPools": unclaimed,
        "estimatedCostUsd": round(sum(job["estimatedCostUsd"] for job in jobs), 4),
        "modelCalls": budget.generation_calls + budget.verification_calls,
        "generationCallBudget": budget.generation_calls,
        "verificationCallBudget": budget.verification_calls,
        "budget": budget.to_dict(),
        "claimedJobs": len(jobs),
    }
