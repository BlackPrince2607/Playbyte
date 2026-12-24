"""Per-user exposure history used to suppress cards and concepts from the feed."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgres.models import (
    Category,
    ContentTopic,
    GuestSession,
    Moment,
    MomentView,
    Response,
)
from app.modules.content.freshness import ContentRecord, aware, view_suppresses


def _remember(
    found: dict[str, tuple[ContentRecord, str, datetime | None]],
    record: ContentRecord,
    status: str,
    when: datetime | None,
) -> None:
    if previous := found.get(record.id):
        earlier = previous[2]
        if when is not None and (earlier is None or earlier < when):
            when = earlier
        if previous[1] == "ANSWERED":
            status = "ANSWERED"
    found[record.id] = (record, status, when)


async def actor_guest_ids(session: AsyncSession, user_id: UUID | None, guest_id: UUID | None) -> list[UUID]:
    """Guest sessions that belong to this actor, including sessions converted at sign-in."""
    ids: list[UUID] = []
    if guest_id:
        ids.append(guest_id)
    if user_id:
        converted = await session.scalars(
            select(GuestSession.id).where(GuestSession.converted_user_id == user_id)
        )
        ids.extend(gid for gid in converted if gid not in ids)
    return ids


def _owner(model, user_id: UUID | None, guest_ids: list[UUID]):
    clauses = []
    if user_id:
        clauses.append(model.user_id == user_id)
    if guest_ids:
        clauses.append(model.guest_session_id.in_(guest_ids))
    if not clauses:
        return None
    return or_(*clauses)


def _record(moment: Moment, category: str | None, topic: ContentTopic | None) -> ContentRecord:
    return ContentRecord(
        id=str(moment.id),
        kind="moment",
        prompt=moment.prompt or "",
        language=moment.content_lang or "en",
        category=category,
        created_at=moment.created_at,
        status=moment.status,
        concept_id=moment.content_concept_id,
        prompt_hi=moment.prompt_hi,
        content_class=moment.content_class,
        topic_status=topic.topic_status if topic else None,
        topic_expires_at=topic.expires_at if topic else None,
        ends_at=moment.ends_at,
        quality_score=moment.quality_score,
        last_verified_at=moment.last_verified_at,
        source_reference=moment.source_reference,
    )


async def exposed_moments(
    session: AsyncSession,
    user_id: UUID | None,
    guest_id: UUID | None,
    *,
    before: datetime | None = None,
) -> list[tuple[ContentRecord, str, datetime | None]]:
    """Cards this actor genuinely saw, skipped, or answered, with the interaction state.

    Rows marked FETCHED are ignored. Exposures at or after `before` are left out so a
    scroll in progress keeps a stable page order.
    """
    if not (user_id or guest_id):
        return []
    guests = await actor_guest_ids(session, user_id, guest_id)
    found: dict[str, tuple[ContentRecord, str, datetime | None]] = {}

    view_owner = _owner(MomentView, user_id, guests)
    if view_owner is not None:
        rows = await session.execute(
            select(MomentView, Moment, Category.slug, ContentTopic)
            .join(Moment, Moment.id == MomentView.moment_id)
            .outerjoin(Category, Category.id == Moment.category_id)
            .outerjoin(ContentTopic, ContentTopic.id == Moment.topic_id)
            .where(view_owner)
        )
        for view, moment, slug, topic in rows:
            if not view_suppresses(view.interaction_status):
                continue
            when = aware(view.first_seen_at or view.seen_at)
            if before is not None and when is not None and when >= before:
                continue
            _remember(found, _record(moment, slug, topic), view.interaction_status or "SEEN", when)

    response_owner = _owner(Response, user_id, guests)
    if response_owner is not None:
        rows = await session.execute(
            select(Response.created_at, Moment, Category.slug, ContentTopic)
            .join(Moment, Moment.id == Response.moment_id)
            .outerjoin(Category, Category.id == Moment.category_id)
            .outerjoin(ContentTopic, ContentTopic.id == Moment.topic_id)
            .where(response_owner)
        )
        for created_at, moment, slug, topic in rows:
            when = aware(created_at)
            if before is not None and when is not None and when >= before:
                continue
            _remember(found, _record(moment, slug, topic), "ANSWERED", when)
    return list(found.values())


_CONCEPT_HISTORY: list[ContentRecord] | None = None
_CONCEPT_FINGERPRINT: tuple[int, object] | None = None
CONCEPT_HISTORY_LOADS = 0


def reset_concept_history_cache() -> None:
    global _CONCEPT_HISTORY, _CONCEPT_FINGERPRINT, CONCEPT_HISTORY_LOADS
    _CONCEPT_HISTORY = None
    _CONCEPT_FINGERPRINT = None
    CONCEPT_HISTORY_LOADS = 0


async def concept_history(session: AsyncSession) -> list[ContentRecord]:
    """Prompt and concept identity for stored cards, including retired cards."""
    global _CONCEPT_HISTORY, _CONCEPT_FINGERPRINT, CONCEPT_HISTORY_LOADS
    fingerprint_row = (await session.execute(select(func.count(Moment.id), func.max(Moment.updated_at)))).one()
    fingerprint = (int(fingerprint_row[0] or 0), fingerprint_row[1])
    if _CONCEPT_HISTORY is not None and _CONCEPT_FINGERPRINT == fingerprint:
        return list(_CONCEPT_HISTORY)
    CONCEPT_HISTORY_LOADS += 1
    rows = await session.execute(
        select(
            Moment.id,
            Moment.prompt,
            Moment.prompt_hi,
            Moment.content_lang,
            Moment.content_concept_id,
            Moment.created_at,
            Moment.status,
            Category.slug,
        ).outerjoin(Category, Category.id == Moment.category_id)
    )
    records = [
        ContentRecord(
            id=str(moment_id),
            kind="moment",
            prompt=prompt or "",
            language=language or "en",
            category=slug,
            created_at=created_at,
            status=status,
            concept_id=concept,
            prompt_hi=prompt_hi,
        )
        for moment_id, prompt, prompt_hi, language, concept, created_at, status, slug in rows
    ]
    _CONCEPT_HISTORY = records
    _CONCEPT_FINGERPRINT = fingerprint
    return list(records)
