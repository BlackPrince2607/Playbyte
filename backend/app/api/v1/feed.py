
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import Actor, require_user
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.modules.feed.service import build_feed, record_moment_views
from app.modules.runtime_config.store import current_config, refresh_runtime_config

router = APIRouter(tags=["feed"])


@router.get("/feed")
async def get_feed(
    response: Response,
    limit: int = Query(default=10, ge=1, le=20),
    cursor: str | None = Query(default=None, max_length=128),
    lang: str | None = Query(default=None, max_length=16),
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    await refresh_runtime_config(session)
    cfg = current_config()
    if not cfg["flags"]["feedEnabled"] or cfg["flags"]["maintenanceMode"]:
        raise AppError("disabled", "The feed is temporarily unavailable.", 503)
    max_page = int(cfg["feed"]["maxPageSize"])
    if limit > max_page:
        limit = max_page
    response.headers["Cache-Control"] = "no-store"
    return await build_feed(
        session, user_id=actor.user_id, guest_id=None, limit=limit, cursor=cursor, lang=lang
    )


class FeedSeenIn(BaseModel):
    momentIds: list[UUID] = Field(min_length=1, max_length=40)
    status: str = Field(default="SEEN", pattern="^(SEEN|SKIPPED)$")


@router.post("/feed/seen")
async def post_feed_seen(
    body: FeedSeenIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    recorded = await record_moment_views(
        session, body.momentIds, actor.user_id, None, status=body.status
    )
    return {"recorded": recorded}
