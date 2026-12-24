"""Run-scoped publication history for duplicate detection and quality review.

Historical cards are loaded once per process as slim columns, then reused until the
database-maintained publication revision changes. Each API worker reads that
revision independently, so CMS edits, inserts, and deletions invalidate every
worker without shared memory or full-table prompt hashing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgres.models import ContentItem, Moment
from app.modules.content.duplicates import PublishedPrompt

# Incremented only when the slim historical moment query runs in full.
FULL_HISTORY_LOADS = 0
DELTA_HISTORY_LOADS = 0
GAME_PROMPT_LOADS = 0
REVISION_LOOKUPS = 0


def _game_text(payload: Any) -> list[str]:
    found: list[str] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key in {"prompt", "question", "text", "title"} and isinstance(value, str):
                found.append(value)
            else:
                found.extend(_game_text(value))
    elif isinstance(payload, list):
        for value in payload:
            found.extend(_game_text(value))
    return found


@dataclass(frozen=True)
class HistoryRevision:
    revision: int
    inserts: int
    mutations: int


@dataclass
class PublicationContext:
    history: list[PublishedPrompt] = field(default_factory=list)
    game_prompts: list[str] = field(default_factory=list)
    revision: HistoryRevision | None = None
    moment_count: int = 0
    latest_created_at: datetime | None = None
    item_count: int = 0
    item_updated_at: datetime | None = None


_CONTEXT: PublicationContext | None = None


def reset_publication_context() -> None:
    """Clear process cache. Tests call this between cases and to simulate another worker."""
    global _CONTEXT, FULL_HISTORY_LOADS, DELTA_HISTORY_LOADS, GAME_PROMPT_LOADS, REVISION_LOOKUPS
    _CONTEXT = None
    FULL_HISTORY_LOADS = 0
    DELTA_HISTORY_LOADS = 0
    GAME_PROMPT_LOADS = 0
    REVISION_LOOKUPS = 0


def history_load_counts() -> dict[str, int]:
    return {
        "full": FULL_HISTORY_LOADS,
        "delta": DELTA_HISTORY_LOADS,
        "gamePrompts": GAME_PROMPT_LOADS,
        "revisionLookups": REVISION_LOOKUPS,
    }


def _prompt_from_row(prompt: str | None, language: str | None, concept_id: str | None, topic_id: Any, status: str | None) -> PublishedPrompt:
    return PublishedPrompt(
        prompt=prompt or "",
        language=language or "en",
        concept_id=concept_id,
        topic_id=str(topic_id) if topic_id else None,
        status=status or "live",
    )


async def read_publication_revision(session: AsyncSession) -> HistoryRevision:
    """Read the singleton revision. Cache hits use this constant-size lookup only."""
    global REVISION_LOOKUPS
    REVISION_LOOKUPS += 1
    row = (
        await session.execute(
            text(
                """
                SELECT revision, inserts, mutations
                FROM publication_history_state
                WHERE singleton
                """
            )
        )
    ).one()
    return HistoryRevision(revision=int(row.revision), inserts=int(row.inserts), mutations=int(row.mutations))


async def _item_fingerprint(session: AsyncSession) -> tuple[int, datetime | None]:
    row = (
        await session.execute(
            select(func.count(ContentItem.id), func.max(ContentItem.updated_at)).where(ContentItem.status == "approved")
        )
    ).one()
    return int(row[0] or 0), row[1]


async def _moment_watermark(session: AsyncSession) -> tuple[int, datetime | None]:
    row = (await session.execute(select(func.count(Moment.id), func.max(Moment.created_at)))).one()
    return int(row[0] or 0), row[1]


async def _load_history_rows(session: AsyncSession, *, created_after: datetime | None = None) -> list[PublishedPrompt]:
    stmt = select(
        Moment.prompt,
        Moment.content_lang,
        Moment.content_concept_id,
        Moment.topic_id,
        Moment.status,
    ).order_by(Moment.created_at.desc())
    if created_after is not None:
        stmt = stmt.where(Moment.created_at >= created_after)
    rows = await session.execute(stmt)
    return [_prompt_from_row(prompt, language, concept, topic_id, status) for prompt, language, concept, topic_id, status in rows]


async def _load_game_prompts(session: AsyncSession) -> list[str]:
    global GAME_PROMPT_LOADS
    GAME_PROMPT_LOADS += 1
    rows = await session.execute(
        select(ContentItem.attributes, ContentItem.facts).where(ContentItem.status == "approved")
    )
    prompts: list[str] = []
    for attributes, facts in rows:
        prompts.extend(_game_text(attributes))
        prompts.extend(_game_text(facts))
    return prompts


async def _reload_history(session: AsyncSession, context: PublicationContext, revision: HistoryRevision) -> None:
    global FULL_HISTORY_LOADS, DELTA_HISTORY_LOADS
    previous = context.revision
    insert_only = (
        previous is not None
        and revision.mutations == previous.mutations
        and revision.inserts > previous.inserts
        and context.latest_created_at is not None
    )
    count, latest_created = await _moment_watermark(session)
    if insert_only:
        DELTA_HISTORY_LOADS += 1
        delta = await _load_history_rows(session, created_after=context.latest_created_at)
        known = {(row.prompt, row.language, row.concept_id, row.topic_id, row.status) for row in context.history}
        for row in delta:
            key = (row.prompt, row.language, row.concept_id, row.topic_id, row.status)
            if key not in known:
                context.history.append(row)
                known.add(key)
        if len(context.history) < count:
            FULL_HISTORY_LOADS += 1
            context.history = await _load_history_rows(session)
    else:
        FULL_HISTORY_LOADS += 1
        context.history = await _load_history_rows(session)
    context.revision = revision
    context.moment_count = count
    context.latest_created_at = latest_created


async def get_publication_context(session: AsyncSession) -> PublicationContext:
    """Return duplicate-detection history, reusing the cache until the revision changes."""
    global _CONTEXT
    revision = await read_publication_revision(session)
    item_count, item_updated = await _item_fingerprint(session)

    if (
        _CONTEXT is not None
        and _CONTEXT.revision == revision
        and _CONTEXT.item_count == item_count
        and _CONTEXT.item_updated_at == item_updated
    ):
        return _CONTEXT

    context = _CONTEXT or PublicationContext()
    if _CONTEXT is None or context.revision != revision:
        await _reload_history(session, context, revision)

    if _CONTEXT is None or context.item_count != item_count or context.item_updated_at != item_updated:
        context.game_prompts = await _load_game_prompts(session)
        context.item_count = item_count
        context.item_updated_at = item_updated

    _CONTEXT = context
    return context
