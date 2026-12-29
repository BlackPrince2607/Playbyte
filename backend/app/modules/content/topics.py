"""Persist topic identity, RSS history, invalidation, and generation records."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgres.models import (
    ContentCategoryPolicy,
    ContentTopic,
    ContentTopicHistory,
    GenerationRejection,
    GenerationRun,
    Moment,
)
from app.modules.content.lifecycle import (
    CategoryPolicy,
    aware,
    cap_card_expiry,
    classify_content,
    reverify_expiry,
    topic_expiry,
    topic_key,
    topic_status_at,
)

log = logging.getLogger("maja.content")
PUBLICATION_LOCK_KEY = 190019


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return aware(value)
    if not value:
        return None
    text_value = str(value).strip()
    if text_value.endswith("Z"):
        text_value = text_value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text_value)
    except ValueError:
        return None
    return aware(parsed)


async def stored_policy(session: AsyncSession, category: str) -> CategoryPolicy | None:
    row = await session.get(ContentCategoryPolicy, category)
    if row is None:
        return None
    return CategoryPolicy(row.validity_hours, row.expiry_mode, row.evergreen_allowed, row.min_quality)


async def upsert_topic(
    session: AsyncSession,
    *,
    category: str,
    name: str,
    source_type: str,
    source_reference: str | None = None,
    source_published_at: datetime | None = None,
    event_ends_at: datetime | None = None,
    content_class: str | None = None,
    key: str | None = None,
    now: datetime | None = None,
) -> ContentTopic:
    now = aware(now) or datetime.now(UTC)
    topic_key_value = key or topic_key(category, name)
    topic = await session.scalar(select(ContentTopic).where(ContentTopic.topic_key == topic_key_value))
    policy = await stored_policy(session, category)
    expiry = topic_expiry(
        category,
        discovered_at=now,
        source_published_at=source_published_at,
        event_ends_at=event_ends_at,
        policy=policy,
    )
    classification = content_class or classify_content(
        category=category,
        has_live_trend=source_type in {"rss", "brief"},
        source_type=source_type,
        is_knowledge=category in {"general-knowledge", "mythology"},
        policy=policy,
    )
    if topic is None:
        topic = ContentTopic(
            topic_key=topic_key_value,
            topic_name=name,
            category=category,
            source_type=source_type,
            source_reference=source_reference,
            source_published_at=source_published_at,
            discovered_at=now,
            last_verified_at=now,
            topic_status="ACTIVE",
            freshness_score=1.0,
            relevance_score=0.8,
            content_class=classification,
            expires_at=expiry,
        )
        session.add(topic)
        await session.flush()
    elif topic.topic_status not in {"INVALIDATED", "ARCHIVED"}:
        status, extended = reverify_expiry(
            category,
            now=now,
            source_still_supports=True,
            current_expires_at=topic.expires_at,
            status=topic.topic_status,
            event_ends_at=event_ends_at,
            policy=policy,
        )
        current_expiry = aware(topic.expires_at)
        published = aware(source_published_at) or aware(topic.source_published_at)
        publication_expiry = topic_expiry(
            category,
            discovered_at=aware(topic.discovered_at) or now,
            source_published_at=published,
            event_ends_at=event_ends_at,
            policy=policy,
        )
        # Re-observation keeps an active window. An expired topic returns only when its
        # source publication is still inside the category window.
        if current_expiry is not None and current_expiry > now:
            extended = topic.expires_at
            status = topic_status_at("ACTIVE", topic.expires_at, now=now)
        elif publication_expiry is not None and publication_expiry <= now:
            status, extended = "EXPIRED", publication_expiry
        elif event_ends_at is not None and aware(event_ends_at) is not None and aware(event_ends_at) <= now:
            status, extended = "EXPIRED", aware(event_ends_at)
        topic.topic_status = status
        topic.expires_at = extended
        topic.last_verified_at = now
        topic.updated_at = now
        if source_reference and not topic.source_reference:
            topic.source_reference = source_reference
    existing_history = await session.scalar(
        select(ContentTopicHistory.id).where(
            ContentTopicHistory.topic_id == topic.id,
            ContentTopicHistory.headline == name,
            ContentTopicHistory.source_reference == source_reference,
        )
    )
    if existing_history is None:
        session.add(
            ContentTopicHistory(
                topic_id=topic.id,
                source_reference=source_reference,
                headline=name,
                source_published_at=source_published_at or topic.source_published_at,
                observed_at=now,
            )
        )
    await session.flush()
    log.info(
        "topic_upsert key=%s category=%s status=%s class=%s expires=%s",
        topic.topic_key,
        category,
        topic.topic_status,
        topic.content_class,
        topic.expires_at,
    )
    return topic


async def expire_due_topics(session: AsyncSession, *, now: datetime | None = None) -> int:
    now = aware(now) or datetime.now(UTC)
    rows = list(
        await session.scalars(
            select(ContentTopic).where(
                ContentTopic.topic_status.notin_(("EXPIRED", "INVALIDATED", "ARCHIVED")),
                ContentTopic.expires_at.is_not(None),
                ContentTopic.expires_at <= now,
            )
        )
    )
    for topic in rows:
        topic.topic_status = "EXPIRED"
        topic.updated_at = now
    if rows:
        await session.flush()
    return len(rows)


async def invalidate_stored_topic(session: AsyncSession, topic_id: UUID) -> ContentTopic | None:
    topic = await session.get(ContentTopic, topic_id)
    if topic is None:
        return None
    topic.topic_status = "INVALIDATED"
    topic.updated_at = datetime.now(UTC)
    await session.flush()
    log.info("topic_invalidated id=%s key=%s", topic.id, topic.topic_key)
    return topic


async def attach_moment_metadata(
    session: AsyncSession,
    moment: Moment,
    *,
    topic_id: UUID | None,
    concept: str | None,
    batch_id: UUID | None,
    source_reference: str | None,
    quality_score: float | None,
    content_class: str | None,
    quality_details: dict | None = None,
) -> None:
    moment.topic_id = topic_id
    moment.content_concept_id = concept
    moment.generation_batch_id = batch_id
    moment.source_reference = source_reference
    moment.quality_score = quality_score
    moment.content_class = content_class
    if quality_details is not None:
        moment.quality_details = quality_details
    verification = (quality_details or {}).get("verification") if isinstance(quality_details, dict) else None
    if isinstance(verification, dict) and verification.get("status") == "verified":
        moment.last_verified_at = datetime.now(UTC)
    else:
        moment.last_verified_at = None
    if topic_id is not None:
        topic = await session.get(ContentTopic, topic_id)
        if topic is not None:
            moment.ends_at = cap_card_expiry(moment.ends_at, topic.expires_at)
    moment.updated_at = datetime.now(UTC)
    await session.flush()


async def acquire_publication_lock(session: AsyncSession) -> None:
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": PUBLICATION_LOCK_KEY})


async def start_generation_run(session: AsyncSession, *, candidates: int = 0) -> GenerationRun:
    run = GenerationRun(status="running", candidates=candidates)
    session.add(run)
    await session.flush()
    log.info("generation_started run=%s candidates=%s", run.id, candidates)
    return run


async def finish_generation_run(
    session: AsyncSession,
    run: GenerationRun,
    *,
    status: str,
    published: int,
    rejected: int,
    notes: str | None = None,
) -> None:
    run.status = status
    run.published = published
    run.rejected = rejected
    run.finished_at = datetime.now(UTC)
    run.notes = notes
    await session.flush()
    log.info(
        "generation_finished run=%s status=%s published=%s rejected=%s",
        run.id,
        status,
        published,
        rejected,
    )


async def record_rejection(
    session: AsyncSession,
    *,
    run_id: UUID | None,
    category: str | None,
    language: str | None,
    prompt: str | None,
    stage: str,
    reason: str,
    quality_score: float | None = None,
    details: dict | None = None,
    payload: dict | None = None,
    review_status: str | None = None,
) -> None:
    # A rejected publication rolls its request transaction back, so the rejection is stored separately.
    from app.infrastructure.postgres.db import SessionLocal

    try:
        async with SessionLocal() as log_session:
            trimmed = (prompt or "")[:500] or None
            if stage == "human-review" and (review_status or "pending") == "pending" and trimmed:
                existing = await log_session.scalar(
                    select(GenerationRejection.id)
                    .where(
                        GenerationRejection.stage == "human-review",
                        GenerationRejection.review_status == "pending",
                        GenerationRejection.category == category,
                        GenerationRejection.language == language,
                        GenerationRejection.prompt == trimmed,
                    )
                    .limit(1)
                )
                if existing is not None:
                    return
            log_session.add(
                GenerationRejection(
                    generation_run_id=run_id,
                    category=category,
                    language=language,
                    prompt=trimmed,
                    stage=stage,
                    reason=reason[:500],
                    quality_score=quality_score,
                    details=details,
                    payload=payload,
                    review_status=review_status,
                )
            )
            await log_session.commit()
    except Exception as exc:  # noqa: BLE001 — rejection logging must not hide the rejection itself
        log.warning("generation_rejection_log_failed: %s", exc)
        if quality_score is not None or details is not None or payload is not None or review_status is not None:
            try:
                async with SessionLocal() as log_session:
                    log_session.add(
                        GenerationRejection(
                            generation_run_id=run_id,
                            category=category,
                            language=language,
                            prompt=(prompt or "")[:500] or None,
                            stage=stage,
                            reason=reason[:500],
                        )
                    )
                    await log_session.commit()
            except Exception as retry_exc:  # noqa: BLE001
                log.warning("generation_rejection_log_failed: %s", retry_exc)
    log.info("generation_rejected stage=%s category=%s reason=%s", stage, category, reason)


def parse_time(value: Any) -> datetime | None:
    return _parse_time(value)
