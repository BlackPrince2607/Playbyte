from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import Actor, require_user
from app.common.errors import AppError
from app.common.security import rate_limiter
from app.config import get_settings
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import MiniGame
from app.modules.economy.rules import parse_local_date
from app.modules.feed.availability import assert_game_available, game_available
from app.modules.games.service import catalog_entry, game_stats, submit_play
from app.modules.sharing.service import play_share_card
from app.modules.social.service import (
    add_game_comment,
    delete_game_comment,
    list_game_comments,
    record_game_share,
    set_game_like,
)

router = APIRouter(prefix="/games", tags=["games"])


class PlaySummary(BaseModel):
    correct: int | None = Field(default=None, ge=0, le=100_000)
    attempts: int | None = Field(default=None, ge=0, le=100_000)
    breakdown: dict[str, int] | None = None


class ShareIn(BaseModel):
    channel: str | None = Field(default=None, max_length=40)


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class PlayIn(BaseModel):
    score: int = Field(ge=0, le=1_000_000)
    # Align with service/DB clamp (2h) so endless sessions can submit.
    durationMs: int = Field(ge=0, le=7_200_000)
    # Game Engine SDK metadata (optional; legacy clients omit it).
    engine: str | None = Field(default=None, max_length=40)
    variation: str | None = Field(default=None, max_length=60)
    engineVersion: int | None = Field(default=None, ge=0, le=10_000)
    seed: str | None = Field(default=None, max_length=80)
    level: float | None = Field(default=None, ge=0, le=1)
    summary: PlaySummary | None = None
    challengeId: UUID | None = None
    matchId: UUID | None = None
    # One-attempt daily leaderboard mode.
    daily: bool = False

    def meta(self) -> dict | None:
        summary = self.summary.model_dump(exclude_none=True) if self.summary else {}
        if "breakdown" in summary:
            summary["breakdown"] = dict(list(summary["breakdown"].items())[:20])
        if self.level is not None:
            summary["level"] = round(self.level, 3)
        if self.daily:
            summary["daily"] = True
        if not self.engine and not summary:
            return None
        return {
            "engine": self.engine,
            "variation": self.variation,
            "engine_version": self.engineVersion,
            "seed": self.seed,
            "summary": summary or None,
        }


async def _enabled_games(session: AsyncSession) -> list[MiniGame]:
    games = list(await session.scalars(select(MiniGame).where(MiniGame.status == "enabled").order_by(MiniGame.sort_order)))
    return [game for game in games if game_available(game.key, getattr(game, "engine", None))]


@router.get("")
async def list_games(session: AsyncSession = Depends(get_session), actor: Actor = Depends(require_user)) -> dict:
    return {"games": [catalog_entry(g) for g in await _enabled_games(session)]}


@router.get("/catalog")
async def get_catalog(session: AsyncSession = Depends(get_session), actor: Actor = Depends(require_user)) -> dict:
    """Game discovery: every enabled game with its engine, variation and scoring direction.

    Clients show only entries whose engine they support (or whose retired key maps to one).
    """
    return {"games": [catalog_entry(g) for g in await _enabled_games(session)]}


@router.get("/{game_key}/stats")
async def get_stats(
    game_key: str,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    await assert_game_available(session, game_key)
    return await game_stats(session, game_key)


@router.post("/{game_key}/plays")
async def post_play(
    game_key: str,
    body: PlayIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_local_date: str | None = Header(default=None, alias="X-Local-Date"),
) -> dict:
    if body.challengeId is not None and body.matchId is not None:
        raise AppError("invalid", "Use challengeId or matchId, not both.", 422)
    await assert_game_available(session, game_key)
    return await submit_play(
        session,
        actor,
        game_key,
        body.score,
        body.durationMs,
        idempotency_key,
        meta=body.meta(),
        local_day=parse_local_date(x_local_date),
        challenge_id=body.challengeId,
        match_id=body.matchId,
        daily=body.daily,
    )


def _limit_social(actor: Actor, bucket: str, limit: int) -> None:
    if not rate_limiter.allow(f"{bucket}:{actor.user_id or actor.guest_id}", limit=limit, window_seconds=60):
        raise AppError("rate_limited", "Slow down a little.", 429)


@router.post("/{game_key}/plays/{play_id}/share-card")
async def post_play_share_card(
    game_key: str,
    play_id: UUID,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    await assert_game_available(session, game_key)
    return await play_share_card(session, actor, game_key, play_id)


@router.put("/{game_key}/like")
async def put_game_like(
    game_key: str,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    await assert_game_available(session, game_key)
    _limit_social(actor, "like", get_settings().rate_limit_social_per_minute)
    return await set_game_like(session, actor, game_key, liked=True)


@router.delete("/{game_key}/like")
async def delete_game_like(
    game_key: str,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    await assert_game_available(session, game_key)
    _limit_social(actor, "like", get_settings().rate_limit_social_per_minute)
    return await set_game_like(session, actor, game_key, liked=False)


@router.post("/{game_key}/shares")
async def post_game_share(
    game_key: str,
    body: ShareIn | None = None,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    await assert_game_available(session, game_key)
    _limit_social(actor, "share", get_settings().rate_limit_social_per_minute)
    return await record_game_share(session, actor, game_key, body.channel if body else None)


@router.get("/{game_key}/comments")
async def get_game_comments(
    game_key: str,
    cursor: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=20, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    await assert_game_available(session, game_key)
    return await list_game_comments(session, actor, game_key, cursor=cursor, limit=limit)


@router.post("/{game_key}/comments")
async def post_game_comment(
    game_key: str,
    body: CommentIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    await assert_game_available(session, game_key)
    _limit_social(actor, "comment", get_settings().rate_limit_comments_per_minute)
    return await add_game_comment(session, actor, game_key, body.body)


@router.delete("/{game_key}/comments/{comment_id}")
async def remove_game_comment(
    game_key: str,
    comment_id: UUID,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    await assert_game_available(session, game_key)
    return await delete_game_comment(session, actor, game_key, comment_id)
