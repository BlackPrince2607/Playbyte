"""Overview, quality analytics, and periodic audit findings from stored content data."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cms import editorial as ed
from app.modules.content.demand import CATEGORIES, LANGUAGES

DIMENSION_LABELS = {
    "factual_accuracy": "Factual accuracy",
    "relevance_freshness": "Relevance and freshness",
    "engagement": "Engagement",
    "language_quality": "Language quality",
    "originality": "Originality",
}


def _day(value: datetime | None) -> str | None:
    value = ed.aware(value)
    return value.date().isoformat() if value else None


def _dimension_scores(details: Any) -> dict[str, float]:
    if not isinstance(details, dict):
        return {}
    dimensions = details.get("dimensions")
    if not isinstance(dimensions, dict):
        return {}
    out = {}
    for name in ed.DIMENSIONS:
        item = dimensions.get(name)
        if isinstance(item, dict) and isinstance(item.get("score"), (int, float)):
            out[name] = float(item["score"])
    return out


def _is_duplicate(row: dict[str, Any]) -> bool:
    return row.get("stage") == "duplicate" or "duplicate" in str(row.get("reason") or "")


def _is_factual(row: dict[str, Any]) -> bool:
    reason = str(row.get("reason") or "")
    return row.get("stage") == "factual" or any(
        token in reason
        for token in ("incorrect", "factual", "unsupported-current-event", "missing-source", "verification-required")
    )


def _is_weak_poll(row: dict[str, Any]) -> bool:
    reason = str(row.get("reason") or "")
    return any(token in reason for token in ("meaningless-poll", "lazy-poll"))


def _is_invalid_quiz(row: dict[str, Any]) -> bool:
    reason = str(row.get("reason") or "")
    return any(
        token in reason
        for token in ("invalid-quiz", "multiple-correct", "broken-puzzle", "quiz-correct", "multiple-solutions")
    )


async def dataset(session: AsyncSession) -> dict[str, Any]:
    moments = await ed.load_moments(session)
    items = await ed.load_items(session)
    rejections = await ed.load_rejections(session)
    runs = await ed.load_runs(session)
    topics = await ed.load_topics(session)
    return {
        "moments": moments,
        "items": items,
        "rejections": rejections,
        "runs": runs,
        "topics": topics,
    }


def filter_content(
    data: dict[str, Any], category: str | None, language: str | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    moments = [
        row
        for row in data["moments"]
        if ed.matches_filters(category, language, row.get("category_slug"), row.get("content_lang"))
    ]
    items = [
        row
        for row in data["items"]
        if ed.matches_filters(
            category,
            language,
            next((slug for slug in (row.get("categories") or []) if slug in CATEGORIES), None),
            ed.item_language(row.get("locale")),
        )
    ]
    rejections = [
        row
        for row in data["rejections"]
        if ed.matches_filters(category, language, row.get("category"), row.get("language"))
    ]
    runs = [
        row
        for row in data["runs"]
        if (not category or row.get("category") in {None, category})
        and (not language or row.get("language") in {None, language})
    ]
    return moments, items, rejections, runs


async def overview(
    session: AsyncSession,
    *,
    start: datetime,
    end: datetime,
    category: str | None,
    language: str | None,
) -> dict[str, Any]:
    now = ed.utcnow()
    data = await dataset(session)
    moments, items, rejections, runs = filter_content(data, category, language)
    engagement = await ed.engagement_by_moment(session, start, end)

    published_moments = [row for row in moments if ed.moment_library_status(row, now) == "published"]
    published_items = [row for row in items if ed.item_library_status(row, now) == "published"]
    generated = [row for row in moments if ed.in_period(row.get("created_at"), start, end)]
    generated_items = [row for row in items if ed.in_period(row.get("created_at"), start, end)]
    period_rejections = [row for row in rejections if ed.in_period(row.get("created_at"), start, end)]
    period_runs = [row for row in runs if ed.in_period(row.get("started_at"), start, end)]

    scores = [ed.quality_on_100(row.get("quality_score")) for row in generated]
    scores = [score for score in scores if score is not None]
    if not scores:
        scores = [
            score
            for score in (ed.quality_on_100(row.get("quality_score")) for row in moments)
            if score is not None
        ]

    approved = len([row for row in generated if row.get("status") in {"live", "closed", "retired", "ready", "scheduled"}])
    approved += len([row for row in generated_items if row.get("status") == "approved"])
    rejected = len([row for row in period_rejections if row.get("stage") != "human-review"])
    rejected += len(
        [
            row
            for row in period_rejections
            if row.get("stage") == "human-review" and row.get("review_status") == "rejected"
        ]
    )
    decided = approved + rejected

    pending = [
        row
        for row in rejections
        if row.get("stage") == "human-review" and (row.get("review_status") or "pending") in ed.OPEN_REVIEW_STATUSES
    ]

    expired = [row for row in moments if ed.moment_library_status(row, now) == "expired"]
    expired += [row for row in items if ed.item_library_status(row, now) == "expired"]
    expiring = []
    for row in moments:
        if ed.moment_library_status(row, now) != "published":
            continue
        deadlines = [ed.aware(row.get("ends_at")), ed.aware(row.get("topic_expires_at"))]
        deadlines = [value for value in deadlines if value is not None]
        if deadlines and min(deadlines) <= now + ed.EXPIRING_WINDOW:
            expiring.append(row)
    expiring_topics = [
        topic
        for topic in data["topics"]
        if (not category or topic.get("category") == category)
        and topic.get("topic_status") == "EXPIRING"
    ]

    inventory: dict[str, Any]
    try:
        from app.modules.content.inventory import inventory_report

        async with session.begin_nested():
            inventory = await inventory_report(session)
    except Exception as exc:  # noqa: BLE001
        inventory = {"unavailable": str(exc)[:200], "categories": [], "inventoryByCategory": {}, "inventoryByLanguage": {}}
    inventory_rows = [
        row
        for row in inventory.get("categories", [])
        if ed.matches_filters(category, language, row.get("category"), row.get("language"))
    ]

    failures = [row for row in period_runs if row.get("status") == "failed"]

    moment_ids = {str(row["id"]) for row in moments}
    viewers = skips = answered = responses = likes = shares = impressions = 0
    for moment_id, counts in engagement.items():
        if moment_id not in moment_ids:
            continue
        viewers += counts["viewers"]
        skips += counts["skips"]
        answered += counts["answered"]
        responses += counts["responses"]
        likes += counts["likes"]
        shares += counts["shares"]
        impressions += counts["impressions"]

    inventory_matrix = []
    by_pair = {(row["category"], row["language"]): row for row in inventory_rows}
    for slug in CATEGORIES:
        if category and slug != category:
            continue
        entry: dict[str, Any] = {"category": slug}
        for lang in LANGUAGES:
            if language and lang != language:
                continue
            row = by_pair.get((slug, lang), {})
            entry[lang] = {
                "inventory": row.get("inventory", 0),
                "minimum": row.get("minimumInventory"),
                "target": row.get("targetInventory"),
                "belowMinimum": row.get("belowMinimum", False),
                "needsGeneration": row.get("needsGeneration", False),
                "expired": row.get("expired", 0),
            }
        inventory_matrix.append(entry)

    return {
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "filters": {"category": category, "language": language},
        "categories": list(CATEGORIES),
        "languages": list(LANGUAGES),
        "totalPublished": len(published_moments) + len(published_items),
        "publishedMoments": len(published_moments),
        "publishedGameItems": len(published_items),
        "generatedInPeriod": len(generated) + len(generated_items),
        "generatedMoments": len(generated),
        "generatedGameItems": len(generated_items),
        "averageQualityScore": ed.average(scores),
        "approvalRate": ed.ratio(approved, decided),
        "rejectionRate": ed.ratio(rejected, decided),
        "approvedCount": approved,
        "rejectedCount": rejected,
        "pendingHumanReviews": len(pending),
        "pendingByStatus": ed.count_by([str(row.get("review_status") or "pending") for row in pending]),
        "expiredContent": len(expired),
        "expiringContent": len(expiring),
        "expiringTopics": len(expiring_topics),
        "inventoryByCategory": inventory_matrix,
        "inventoryByLanguage": {
            lang: sum(int((entry.get(lang) or {}).get("inventory") or 0) for entry in inventory_matrix)
            for lang in LANGUAGES
            if not language or lang == language
        },
        "generationFailures": len(failures),
        "generationFailureDetails": [
            {
                "id": str(row["id"]),
                "category": row.get("category"),
                "language": row.get("language"),
                "startedAt": ed.iso(row.get("started_at")),
                "notes": row.get("notes"),
                "triggerReason": row.get("trigger_reason"),
            }
            for row in failures[:50]
        ],
        "engagement": {
            "viewers": viewers,
            "impressions": impressions,
            "answered": answered,
            "responses": responses,
            "likes": likes,
            "shares": shares,
            "skips": skips,
            "skipRate": ed.ratio(skips, viewers),
            "answerRate": ed.ratio(answered, viewers),
            "source": "Recorded views, responses, likes and shares. Seeded display counts are excluded.",
        },
        "generatedByDay": _daily_counts(generated + generated_items, "created_at", start, end),
    }


def _daily_counts(items: list[dict[str, Any]], field: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    for row in items:
        day = _day(row.get(field))
        if day:
            counts[day] += 1
    out = []
    cursor = start.astimezone(UTC).date()
    last = (end - timedelta(microseconds=1)).astimezone(UTC).date()
    while cursor <= last and len(out) < 400:
        key = cursor.isoformat()
        out.append({"date": key, "count": counts.get(key, 0)})
        cursor += timedelta(days=1)
    return out


async def quality_analytics(
    session: AsyncSession,
    *,
    start: datetime,
    end: datetime,
    category: str | None,
    language: str | None,
) -> dict[str, Any]:
    data = await dataset(session)
    moments, _items, rejections, _runs = filter_content(data, category, language)
    period_moments = [
        row for row in moments if ed.in_period(row.get("created_at"), start, end) and row.get("quality_score") is not None
    ]
    period_rejections = [row for row in rejections if ed.in_period(row.get("created_at"), start, end)]

    trend: dict[str, list[float]] = defaultdict(list)
    for row in period_moments:
        day = _day(row.get("created_at"))
        score = ed.quality_on_100(row.get("quality_score"))
        if day and score is not None:
            trend[day].append(score)
    rejection_trend: dict[str, int] = Counter(_day(row.get("created_at")) for row in period_rejections)

    dimension_values: dict[str, list[float]] = defaultdict(list)
    dimension_by_language: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row in period_moments:
        lang = row.get("content_lang") or "en"
        for name, score in _dimension_scores(row.get("quality_details")).items():
            dimension_values[name].append(score)
            dimension_by_language[lang][name].append(score)
    for row in period_rejections:
        lang = row.get("language") or "en"
        for name, score in _dimension_scores(row.get("details")).items():
            dimension_values[name].append(score)
            dimension_by_language[lang][name].append(score)

    by_language: dict[str, dict[str, Any]] = {}
    for lang in LANGUAGES:
        lang_scores = [
            score
            for score in (
                ed.quality_on_100(row.get("quality_score"))
                for row in period_moments
                if (row.get("content_lang") or "en") == lang
            )
            if score is not None
        ]
        lang_rejections = [row for row in period_rejections if (row.get("language") or "en") == lang]
        by_language[lang] = {
            "averageQualityScore": ed.average(lang_scores),
            "scoredContent": len(lang_scores),
            "rejections": len(lang_rejections),
            "dimensions": {
                name: ed.average(dimension_by_language[lang].get(name, [])) for name in ed.DIMENSIONS
            },
        }

    by_category = []
    for slug in CATEGORIES:
        if category and slug != category:
            continue
        cat_scores = [
            score
            for score in (
                ed.quality_on_100(row.get("quality_score"))
                for row in period_moments
                if row.get("category_slug") == slug
            )
            if score is not None
        ]
        cat_rejections = [row for row in period_rejections if row.get("category") == slug]
        by_category.append(
            {
                "category": slug,
                "averageQualityScore": ed.average(cat_scores),
                "scoredContent": len(cat_scores),
                "rejections": len(cat_rejections),
                "duplicateRejections": sum(1 for row in cat_rejections if _is_duplicate(row)),
                "byLanguage": {
                    lang: ed.average(
                        [
                            score
                            for score in (
                                ed.quality_on_100(row.get("quality_score"))
                                for row in period_moments
                                if row.get("category_slug") == slug and (row.get("content_lang") or "en") == lang
                            )
                            if score is not None
                        ]
                    )
                    for lang in LANGUAGES
                },
            }
        )

    logged = [row for row in period_rejections if row.get("stage") != "human-review" or row.get("review_status") != "pending"]
    reviews = [row for row in period_rejections if row.get("stage") == "human-review"]
    outcomes = Counter(str(row.get("review_status") or "pending") for row in reviews)
    days = sorted(set(trend) | {day for day in rejection_trend if day})
    return {
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "filters": {"category": category, "language": language},
        "qualityTrends": [
            {
                "date": day,
                "averageQualityScore": ed.average(trend.get(day, [])),
                "scoredContent": len(trend.get(day, [])),
                "rejections": rejection_trend.get(day, 0),
            }
            for day in days
        ],
        "dimensions": [
            {
                "key": name,
                "label": DIMENSION_LABELS[name],
                "averageScore": ed.average(dimension_values.get(name, [])),
                "samples": len(dimension_values.get(name, [])),
            }
            for name in ed.DIMENSIONS
        ],
        "byLanguage": by_language,
        "byCategory": by_category,
        "rejectionCount": len(logged),
        "duplicateRejections": sum(1 for row in logged if _is_duplicate(row)),
        "duplicateRejectionRate": ed.ratio(sum(1 for row in logged if _is_duplicate(row)), len(logged)),
        "factualVerificationFailures": sum(1 for row in logged if _is_factual(row)),
        "factualVerificationFailureRate": ed.ratio(sum(1 for row in logged if _is_factual(row)), len(logged)),
        "weakPollRejections": sum(1 for row in logged if _is_weak_poll(row)),
        "weakPollRate": ed.ratio(sum(1 for row in logged if _is_weak_poll(row)), len(logged)),
        "invalidQuizRejections": sum(1 for row in logged if _is_invalid_quiz(row)),
        "invalidQuizRate": ed.ratio(sum(1 for row in logged if _is_invalid_quiz(row)), len(logged)),
        "rejectionReasons": dict(Counter(str(row.get("reason") or "unknown") for row in logged).most_common(25)),
        "humanReviewOutcomes": {
            "total": len(reviews),
            "byStatus": dict(outcomes),
            "approved": outcomes.get("approved", 0),
            "rejected": outcomes.get("rejected", 0),
            "pending": outcomes.get("pending", 0),
            "factualInvestigation": outcomes.get("factual_investigation", 0),
            "regenerationRequested": outcomes.get("regeneration_requested", 0),
        },
    }


def audit_period(cadence: str, anchor: datetime | None = None) -> tuple[datetime, datetime]:
    """Completed period immediately before the anchor: previous day, ISO week, or calendar month."""
    anchor = (anchor or ed.utcnow()).astimezone(UTC)
    day = datetime(anchor.year, anchor.month, anchor.day, tzinfo=UTC)
    if cadence == "daily":
        return day - timedelta(days=1), day
    if cadence == "weekly":
        monday = day - timedelta(days=day.weekday())
        return monday - timedelta(days=7), monday
    if cadence == "monthly":
        first = day.replace(day=1)
        previous = (first - timedelta(days=1)).replace(day=1)
        return previous, first
    raise ValueError(cadence)


async def active_actors(session: AsyncSession, start: datetime, end: datetime) -> set[str]:
    found = await ed.rows(
        session,
        """
        SELECT DISTINCT COALESCE(user_id::text, 'guest:' || guest_session_id::text) AS actor
        FROM (
          SELECT user_id, guest_session_id FROM responses WHERE created_at >= :start AND created_at < :end
          UNION ALL
          SELECT user_id, guest_session_id FROM moment_views
            WHERE COALESCE(last_seen_at, seen_at) >= :start AND COALESCE(last_seen_at, seen_at) < :end
          UNION ALL
          SELECT user_id, guest_session_id FROM game_plays WHERE created_at >= :start AND created_at < :end
        ) activity
        WHERE user_id IS NOT NULL OR guest_session_id IS NOT NULL
        """,
        {"start": start, "end": end},
    )
    return {row["actor"] for row in found if row.get("actor")}


async def build_audit(session: AsyncSession, cadence: str, start: datetime, end: datetime) -> dict[str, Any]:
    now = ed.utcnow()
    data = await dataset(session)
    moments = data["moments"]
    rejections = [row for row in data["rejections"] if ed.in_period(row.get("created_at"), start, end)]
    runs = [row for row in data["runs"] if ed.in_period(row.get("started_at"), start, end)]
    period_moments = [row for row in moments if ed.in_period(row.get("created_at"), start, end)]
    engagement = await ed.engagement_by_moment(session, start, end)
    quality = await quality_analytics(session, start=start, end=end, category=None, language=None)
    summary = await overview(session, start=start, end=end, category=None, language=None)

    findings: list[dict[str, Any]] = []
    examples: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {
        "averageQualityScore": quality["averageQualityScore"] if "averageQualityScore" in quality else summary["averageQualityScore"],
        "generated": summary["generatedInPeriod"],
        "rejections": len(rejections),
        "pendingHumanReviews": summary["pendingHumanReviews"],
        "generationFailures": summary["generationFailures"],
        "skipRate": summary["engagement"]["skipRate"],
    }

    def finding(key: str, title: str, severity: str, detail: str, count: int) -> None:
        findings.append({"key": key, "title": title, "severity": severity, "detail": detail, "count": count})

    def example(kind: str, identifier: str, prompt: str | None, note: str, **extra: Any) -> None:
        if len(examples) < 40:
            examples.append({"kind": kind, "id": identifier, "prompt": prompt, "note": note, **extra})

    failed = [row for row in runs if row.get("status") == "failed"]
    factual = [row for row in rejections if _is_factual(row)]
    flagged = [
        row
        for row in data["rejections"]
        if row.get("stage") == "human-review" and row.get("review_status") == "factual_investigation"
    ]
    pending = [
        row
        for row in data["rejections"]
        if row.get("stage") == "human-review" and (row.get("review_status") or "pending") == "pending"
    ]
    expired_live = [
        row
        for row in moments
        if row.get("status") == "live" and ed.moment_library_status(row, now) in {"expired", "invalidated"}
    ]

    if cadence == "daily":
        finding("failed-jobs", "Failed generation jobs", "high" if failed else "ok", f"{len(failed)} generation runs failed in this period.", len(failed))
        finding(
            "factual-issues",
            "Urgent factual issues",
            "high" if factual or flagged else "ok",
            f"{len(factual)} factual verification failures and {len(flagged)} candidates flagged for factual investigation.",
            len(factual) + len(flagged),
        )
        finding("pending-reviews", "Pending reviews", "medium" if pending else "ok", f"{len(pending)} candidates are waiting for human review.", len(pending))
        finding(
            "expired-live",
            "Expired content still requiring attention",
            "medium" if expired_live else "ok",
            f"{len(expired_live)} cards are still marked live after expiry or invalidation.",
            len(expired_live),
        )
        for row in failed[:8]:
            example("generation-run", str(row["id"]), None, row.get("notes") or "Generation failed", category=row.get("category"), language=row.get("language"))
        for row in (flagged + factual)[:8]:
            example("rejection", str(row["id"]), row.get("prompt"), row.get("reason") or "Factual issue", category=row.get("category"), language=row.get("language"))
        for row in pending[:8]:
            example("review", str(row["id"]), row.get("prompt"), row.get("reason") or "Pending review", category=row.get("category"), language=row.get("language"))
        for row in expired_live[:8]:
            example("moment", str(row["id"]), row.get("prompt"), "Live card is expired or invalidated", category=row.get("category_slug"), language=row.get("content_lang"))

    elif cadence == "weekly":
        reasons = Counter(str(row.get("reason") or "unknown") for row in rejections if row.get("stage") != "human-review")
        weak = reasons.most_common(5)
        finding(
            "weak-patterns",
            "Weak content patterns",
            "medium" if weak else "ok",
            "; ".join(f"{reason}: {count}" for reason, count in weak) or "No rejection patterns recorded.",
            sum(count for _, count in weak),
        )
        weak_categories = sorted(
            [row for row in quality["byCategory"] if row["averageQualityScore"] is not None],
            key=lambda row: row["averageQualityScore"],
        )[:3]
        finding(
            "category-quality",
            "Category-level quality",
            "medium" if weak_categories and (weak_categories[0]["averageQualityScore"] or 100) < 90 else "ok",
            "; ".join(f"{row['category']}: {row['averageQualityScore']}" for row in weak_categories) or "No scored content by category.",
            len(weak_categories),
        )
        lang = quality["byLanguage"]
        finding(
            "language-quality",
            "Language quality",
            "medium",
            f"English average {lang['en']['averageQualityScore']}; Hindi average {lang['hi']['averageQualityScore']}.",
            int(lang["en"]["scoredContent"] + lang["hi"]["scoredContent"]),
        )
        concepts = Counter(
            row.get("content_concept_id")
            for row in period_moments
            if row.get("content_concept_id")
        )
        repeated = [(concept, count) for concept, count in concepts.most_common(10) if count > 1]
        duplicate_rejections = sum(1 for row in rejections if _is_duplicate(row))
        finding(
            "repeated-concepts",
            "Repeated concepts",
            "medium" if repeated or duplicate_rejections else "ok",
            f"{len(repeated)} concepts appear more than once in content created this week; {duplicate_rejections} duplicate rejections.",
            len(repeated) + duplicate_rejections,
        )
        high_skip = []
        moment_map = {str(row["id"]): row for row in moments}
        for moment_id, counts in engagement.items():
            if counts["viewers"] >= 5 and counts["skips"] / counts["viewers"] >= 0.5 and moment_id in moment_map:
                high_skip.append((moment_id, counts["skips"] / counts["viewers"], counts["viewers"]))
        high_skip.sort(key=lambda item: item[1], reverse=True)
        finding(
            "high-skip",
            "Content with high skip rates",
            "medium" if high_skip else "ok",
            f"{len(high_skip)} cards with at least 5 viewers were skipped by half or more of them.",
            len(high_skip),
        )
        for reason, count in weak:
            example("rejection-reason", reason, reason, f"{count} rejections")
        for concept, count in repeated[:8]:
            sample = next((row for row in period_moments if row.get("content_concept_id") == concept), None)
            example("concept", str(concept), sample.get("prompt") if sample else None, f"Appears {count} times", category=sample.get("category_slug") if sample else None)
        for moment_id, rate, viewers in high_skip[:8]:
            row = moment_map[moment_id]
            example("moment", moment_id, row.get("prompt"), f"Skip rate {round(rate * 100)}% across {viewers} viewers", category=row.get("category_slug"), language=row.get("content_lang"))
        metrics["duplicateRejections"] = duplicate_rejections
        metrics["qualityByLanguage"] = {key: value["averageQualityScore"] for key, value in lang.items()}
        metrics["qualityByCategory"] = {row["category"]: row["averageQualityScore"] for row in quality["byCategory"]}

    else:
        previous_start = start - (end - start)
        current_actors = await active_actors(session, start, end)
        previous_actors = await active_actors(session, previous_start, start)
        retained = current_actors & previous_actors
        retention = ed.ratio(len(retained), len(previous_actors))
        finding(
            "retention",
            "Retention and engagement trends",
            "info",
            f"{len(current_actors)} active players this period; {len(retained)} of {len(previous_actors)} players from the previous period returned"
            + (f" ({round(retention * 100, 1)}%)." if retention is not None else "."),
            len(current_actors),
        )
        inventory_rows = summary["inventoryByCategory"]
        demand = []
        try:
            from app.modules.content.inventory import inventory_report

            async with session.begin_nested():
                report = await inventory_report(session)
            demand = sorted(report.get("categories", []), key=lambda row: row.get("demandScore") or 0, reverse=True)
        except Exception:  # noqa: BLE001
            demand = []
        finding(
            "category-demand",
            "Category demand",
            "info",
            "; ".join(
                f"{row['category']}/{row['language']}: demand {row.get('demandScore')}, {row.get('selectedUsers')} selections"
                for row in demand[:6]
            )
            or f"{len(inventory_rows)} categories tracked.",
            len(demand),
        )
        cost = round(sum(float(row.get("estimated_cost_usd") or 0) for row in runs), 4)
        calls = sum(int(row.get("model_calls") or 0) for row in runs)
        finding("generation-cost", "Generation costs", "info", f"{calls} model calls with an estimated cost of ${cost}.", calls)
        previous_scores = [
            score
            for score in (
                ed.quality_on_100(row.get("quality_score"))
                for row in moments
                if ed.in_period(row.get("created_at"), previous_start, start)
            )
            if score is not None
        ]
        current_scores = [
            score
            for score in (ed.quality_on_100(row.get("quality_score")) for row in period_moments)
            if score is not None
        ]
        previous_avg = ed.average(previous_scores)
        current_avg = ed.average(current_scores)
        change = None if previous_avg is None or current_avg is None else round(current_avg - previous_avg, 2)
        finding(
            "quality-improvement",
            "Content quality improvements",
            "info",
            f"Average quality {current_avg} this period versus {previous_avg} in the previous period"
            + (f" (change {change:+})." if change is not None else "."),
            len(current_scores),
        )
        recommendations = []
        for row in quality["byCategory"]:
            if row["averageQualityScore"] is not None and row["averageQualityScore"] < 85:
                recommendations.append(f"Review briefs for {row['category']}; average quality is {row['averageQualityScore']}.")
        if quality["duplicateRejectionRate"]:
            recommendations.append(f"Duplicate rejection rate is {round(quality['duplicateRejectionRate'] * 100, 1)}%; diversify concepts.")
        if quality["factualVerificationFailures"]:
            recommendations.append(f"Resolve {quality['factualVerificationFailures']} factual verification failures and require sources.")
        en_score = quality["byLanguage"]["en"]["averageQualityScore"]
        hi_score = quality["byLanguage"]["hi"]["averageQualityScore"]
        if en_score is not None and hi_score is not None and abs(en_score - hi_score) >= 5:
            lower = "Hindi" if hi_score < en_score else "English"
            recommendations.append(f"{lower} content scores lower; review language quality for that pool.")
        if summary["pendingHumanReviews"]:
            recommendations.append(f"Clear {summary['pendingHumanReviews']} candidates waiting for human review.")
        if not recommendations:
            recommendations.append("Quality and review queues are within expected ranges; keep the current editorial cadence.")
        finding("recommendations", "Editorial recommendations", "info", " ".join(recommendations), len(recommendations))
        for row in demand[:8]:
            example(
                "demand",
                f"{row['category']}:{row['language']}",
                None,
                f"Demand score {row.get('demandScore')}; inventory {row.get('inventory')}; reason {row.get('generationReason')}",
                category=row["category"],
                language=row["language"],
            )
        for recommendation in recommendations:
            example("recommendation", recommendation[:60], None, recommendation)
        metrics.update(
            {
                "activePlayers": len(current_actors),
                "previousActivePlayers": len(previous_actors),
                "retainedPlayers": len(retained),
                "retentionRate": retention,
                "estimatedCostUsd": cost,
                "modelCalls": calls,
                "previousAverageQualityScore": previous_avg,
                "qualityChange": change,
                "engagement": summary["engagement"],
                "recommendations": recommendations,
            }
        )

    metrics["qualityByDimension"] = {row["key"]: row["averageScore"] for row in quality["dimensions"]}
    return {
        "cadence": cadence,
        "periodStart": start,
        "periodEnd": end,
        "findings": findings,
        "metrics": metrics,
        "examples": examples,
    }
