"""Aggregate quality monitoring for admin review. No individual user identities."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.postgres.models import GenerationRejection, GenerationRun, Moment


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 3)


async def quality_report(session: AsyncSession) -> dict[str, Any]:
    moments = list(
        await session.scalars(select(Moment).options(selectinload(Moment.category)).order_by(Moment.created_at.desc()).limit(5000))
    )
    rejections = list(
        await session.scalars(select(GenerationRejection).order_by(GenerationRejection.created_at.desc()).limit(5000))
    )
    runs = list(await session.scalars(select(GenerationRun).order_by(GenerationRun.started_at.desc()).limit(100)))

    by_category: dict[str, list[float]] = defaultdict(list)
    by_language: dict[str, list[float]] = defaultdict(list)
    by_batch: dict[str, list[float]] = defaultdict(list)
    for moment in moments:
        if moment.quality_score is None:
            continue
        score = float(moment.quality_score)
        slug = moment.category.slug if moment.category else "unknown"
        by_category[slug].append(score)
        by_language[moment.content_lang or "en"].append(score)
        if moment.generation_batch_id:
            by_batch[str(moment.generation_batch_id)].append(score)

    reason_counts = Counter(row.reason for row in rejections if row.stage != "human-review" or row.review_status != "pending")
    factual = sum(
        1
        for row in rejections
        if row.stage == "factual"
        or any(token in (row.reason or "") for token in ("incorrect", "factual", "unsupported-current-event", "missing-source"))
    )
    duplicates = sum(1 for row in rejections if row.stage == "duplicate" or "duplicate" in (row.reason or ""))
    weak_polls = sum(1 for row in rejections if any(token in (row.reason or "") for token in ("meaningless-poll", "lazy-poll")))
    invalid_quizzes = sum(
        1
        for row in rejections
        if any(token in (row.reason or "") for token in ("invalid-quiz", "multiple-correct", "broken-puzzle", "quiz-correct", "multiple-solutions"))
    )
    published = sum(int(run.published or 0) for run in runs)
    rejected = sum(int(run.rejected or 0) for run in runs)
    logged_rejections = sum(1 for row in rejections if row.stage != "human-review")
    denominator = published + max(rejected, logged_rejections)
    review_queue = [
        {
            "id": str(row.id),
            "category": row.category,
            "language": row.language,
            "prompt": row.prompt,
            "reason": row.reason,
            "qualityScore": row.quality_score,
            "details": row.details,
            "createdAt": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rejections
        if row.stage == "human-review" and row.review_status == "pending"
    ]
    run_order = {str(run.id): run.started_at for run in runs}
    trends = [
        {
            "generationBatchId": batch_id,
            "startedAt": run_order[batch_id].isoformat() if run_order.get(batch_id) else None,
            "averageQualityScore": _avg(scores),
            "cards": len(scores),
        }
        for batch_id, scores in by_batch.items()
    ]
    trends.sort(key=lambda row: row["startedAt"] or "", reverse=True)
    poll_rejections = weak_polls
    return {
        "averageQualityByCategory": {key: _avg(values) for key, values in sorted(by_category.items())},
        "averageQualityByLanguage": {key: _avg(values) for key, values in sorted(by_language.items())},
        "rejectionRate": round(max(rejected, logged_rejections) / denominator, 3) if denominator else 0.0,
        "rejectionReasons": dict(reason_counts.most_common(30)),
        "factualVerificationFailures": factual,
        "duplicateRejections": duplicates,
        "weakPollRate": round(poll_rejections / len(rejections), 3) if rejections else 0.0,
        "invalidQuizRate": round(invalid_quizzes / len(rejections), 3) if rejections else 0.0,
        "approvalRate": round(published / denominator, 3) if denominator else 0.0,
        "humanReviewQueue": review_queue,
        "humanReviewQueueCount": len(review_queue),
        "qualityTrends": trends[:30],
    }
