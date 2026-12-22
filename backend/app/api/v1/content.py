import re
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import Actor, get_actor
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import ContentItem, ContentItemExposure, GameEvent
from app.modules.content.freshness import game_concept_keys
from app.modules.content.service import load_pack, pack_etag
from app.modules.feed.exposure import actor_guest_ids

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
    Omitting locale defaults to en-IN. A missing Hindi pack is a 404 so the client can fall back.
    """
    if not _PACK_ID_RE.match(pack_id):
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
    actor: Actor = Depends(get_actor),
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
                        "quiz_timeout",
                        "choice_pick",
                        "choice_timeout",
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

    items = list(await session.scalars(select(ContentItem)))
    by_id = {item.id: item for item in items}
    exposed_keys: set[str] = set()
    completed_keys: set[str] = set()
    concepts = {row.content_concept_id for row in rows if row.content_concept_id}
    for item_id in item_ids:
        item = by_id.get(item_id)
        if item is None:
            continue
        keys = game_concept_keys(
            item_id=item.id,
            item_type=item.type,
            concept_id=item.content_concept_id,
            answer=item.answer,
        )
        exposed_keys |= keys
        if item_id in completed:
            completed_keys |= keys
        if item.content_concept_id:
            concepts.add(item.content_concept_id)
    for item in items:
        keys = game_concept_keys(
            item_id=item.id,
            item_type=item.type,
            concept_id=item.content_concept_id,
            answer=item.answer,
        )
        if keys & exposed_keys:
            item_ids.add(item.id)
        if keys & completed_keys:
            completed.add(item.id)
    return {
        "itemIds": sorted(item_ids),
        "conceptIds": sorted(concepts),
        "completedItemIds": sorted(completed),
    }


@router.post("/exposures")
async def post_exposures(
    body: ExposureIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(get_actor),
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
