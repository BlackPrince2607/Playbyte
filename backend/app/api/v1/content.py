import re
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import Actor, require_user
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import ContentItem, ContentItemExposure, GameEvent
from app.modules.content.freshness import game_concept_keys
from app.modules.content.service import load_pack, pack_etag
from app.modules.feed.exposure import actor_guest_ids

_ITEM_IDENTITIES: list[Any] | None = None
_ITEM_FINGERPRINT: tuple[int, object] | None = None
CONTENT_IDENTITY_LOADS = 0


def reset_content_identity_cache() -> None:
    global _ITEM_IDENTITIES, _ITEM_FINGERPRINT, CONTENT_IDENTITY_LOADS
    _ITEM_IDENTITIES = None
    _ITEM_FINGERPRINT = None
    CONTENT_IDENTITY_LOADS = 0


async def content_item_identities(session: AsyncSession) -> list[Any]:
    """Slim identity rows used only to expand shared game concepts."""
    global _ITEM_IDENTITIES, _ITEM_FINGERPRINT, CONTENT_IDENTITY_LOADS
    fingerprint_row = (
        await session.execute(select(func.count(ContentItem.id), func.max(ContentItem.updated_at)))
    ).one()
    fingerprint = (int(fingerprint_row[0] or 0), fingerprint_row[1])
    if _ITEM_IDENTITIES is not None and _ITEM_FINGERPRINT == fingerprint:
        return list(_ITEM_IDENTITIES)
    CONTENT_IDENTITY_LOADS += 1
    rows = list(
        await session.execute(
            select(ContentItem.id, ContentItem.type, ContentItem.content_concept_id, ContentItem.answer)
        )
    )
    _ITEM_IDENTITIES = rows
    _ITEM_FINGERPRINT = fingerprint
    return list(rows)

router = APIRouter(prefix="/content", tags=["content"])

_PACK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,79}$")


@router.get("/packs/{pack_id}")
async def get_pack(
    pack_id: str,
    response: Response,
    session: AsyncSession = Depends(get_session),
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
    locale: str | None = Query(default=None, max_length=16),
):
    """Versioned content pack. Public (no personal data); clients revalidate with If-None-Match.

    Pass `locale=en-IN` or `locale=hi-IN` — each response is one language package only.
    Omitting locale defaults to en-IN. A missing Hindi pack is a 404; the client does not substitute English.
    """
    if not _PACK_ID_RE.match(pack_id):
        raise AppError("not_found", "Content pack not found.", 404)
    from app.modules.feed.availability import games_enabled

    if not games_enabled():
        raise AppError("not_found", "Content pack not found.", 404)
    now = datetime.now(UTC)
    found = await pack_etag(session, pack_id, locale, now=now)
    if found is None:
        raise AppError("not_found", "Content pack not found.", 404)
    etag, pack = found
    headers = {"ETag": etag, "Cache-Control": "public, max-age=300"}
    if if_none_match and etag in [t.strip() for t in if_none_match.split(",")]:
        return Response(status_code=304, headers=headers)
    items = await load_pack(session, pack_id, pack, locale, now=now)
    response.headers.update(headers)
    return {"packId": pack_id, "etag": etag, "items": items}


class ExposureIn(BaseModel):
    itemIds: list[str] = Field(min_length=1, max_length=200)
    gameKey: str | None = None
    status: str = Field(default="SEEN", pattern="^(SEEN|COMPLETED)$")


async def _exposure_owner(session: AsyncSession, actor: Actor, model=ContentItemExposure):
    guests = await actor_guest_ids(session, actor.user_id, actor.guest_id)
    clauses = []
    if actor.user_id:
        clauses.append(model.user_id == actor.user_id)
    if guests:
        clauses.append(model.guest_session_id.in_(guests))
    return or_(*clauses) if clauses else None


def _event_item_ids(props: object) -> set[str]:
    if not isinstance(props, dict):
        return set()
    found = set()
    for key in ("item", "itemId", "contentId", "contentItemId"):
        value = props.get(key)
        if isinstance(value, str) and value:
            found.add(value)
    return found


@router.get("/exposures")
async def get_exposures(
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    if not (actor.user_id or actor.guest_id):
        return {"itemIds": [], "conceptIds": [], "completedItemIds": []}
    owner = await _exposure_owner(session, actor)
    rows = list(await session.scalars(select(ContentItemExposure).where(owner)))
    item_ids = {row.content_item_id for row in rows}
    completed = {row.content_item_id for row in rows if row.exposure_status == "COMPLETED"}

    event_owner = await _exposure_owner(session, actor, GameEvent)
    event_rows = await session.execute(
        select(GameEvent.props).where(
            event_owner,
            or_(
                GameEvent.type.in_(("ANSWER_SUBMITTED", "ROUND_COMPLETED")),
                GameEvent.name.in_(
                    (
                        "quiz_answer",
                        "choice_pick",
                        "spot_found",
                        "ws_found",
                        "connect_pair",
                    )
                ),
            ),
        )
    )
    for (props,) in event_rows:
        ids = _event_item_ids(props)
        item_ids.update(ids)
        completed.update(ids)

    needed = (
        list(
            await session.execute(
                select(ContentItem.id, ContentItem.type, ContentItem.content_concept_id, ContentItem.answer).where(
                    ContentItem.id.in_(item_ids)
                )
            )
        )
        if item_ids
        else []
    )
    identities = await content_item_identities(session) if item_ids else []
    by_id = {item_id: (item_type, concept_id, answer) for item_id, item_type, concept_id, answer in needed}
    for item_id, item_type, concept_id, answer in identities:
        by_id.setdefault(item_id, (item_type, concept_id, answer))
    exposed_keys: set[str] = set()
    completed_keys: set[str] = set()
    concepts = {row.content_concept_id for row in rows if row.content_concept_id}
    for item_id in item_ids:
        found = by_id.get(item_id)
        if found is None:
            continue
        item_type, concept_id, answer = found
        keys = game_concept_keys(
            item_id=item_id,
            item_type=item_type,
            concept_id=concept_id,
            answer=answer,
        )
        exposed_keys |= keys
        if item_id in completed:
            completed_keys |= keys
        if concept_id:
            concepts.add(concept_id)
    for item_id, item_type, concept_id, answer in identities:
        keys = game_concept_keys(
            item_id=item_id,
            item_type=item_type,
            concept_id=concept_id,
            answer=answer,
        )
        if keys & exposed_keys:
            item_ids.add(item_id)
        if keys & completed_keys:
            completed.add(item_id)
    return {
        "itemIds": sorted(item_ids),
        "conceptIds": sorted(concepts),
        "completedItemIds": sorted(completed),
    }


@router.post("/exposures")
async def post_exposures(
    body: ExposureIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    if not (actor.user_id or actor.guest_id):
        return {"recorded": 0}
    items = list(await session.execute(
        select(ContentItem.id, ContentItem.content_concept_id)
        .where(ContentItem.id.in_(set(body.itemIds)))
        .order_by(ContentItem.id)
    ))
    if not items:
        return {"recorded": 0}
    col = ContentItemExposure.__table__.c
    owner = col.user_id if actor.user_id else col.guest_session_id
    now = datetime.now(UTC)
    stmt = insert(ContentItemExposure).values([
        {
            "content_item_id": item_id,
            "content_concept_id": concept_id,
            "game_key": body.gameKey,
            owner.name: actor.user_id or actor.guest_id,
            "exposure_status": body.status,
            "first_seen_at": now,
            "last_seen_at": now,
            "completed_at": now if body.status == "COMPLETED" else None,
        }
        for item_id, concept_id in items
    ])
    changes = {
        "last_seen_at": func.greatest(col.last_seen_at, stmt.excluded.last_seen_at),
        "content_concept_id": func.coalesce(stmt.excluded.content_concept_id, col.content_concept_id),
    }
    if body.status == "COMPLETED":
        changes.update(exposure_status="COMPLETED", completed_at=func.coalesce(col.completed_at, stmt.excluded.completed_at))
    result = await session.execute(stmt.on_conflict_do_update(
        index_elements=[col.content_item_id, owner],
        index_where=owner.is_not(None),
        set_=changes,
    ).returning(col.content_item_id))
    return {"recorded": len(result.scalars().all())}
