from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import Actor, require_user
from app.infrastructure.postgres.db import get_session
from app.modules.leaderboard.daily import daily_board, daily_game_keys, daily_summary
from app.modules.leaderboard.service import leaderboard

router = APIRouter(prefix="/leaderboards", tags=["leaderboards"])


@router.get("/daily")
async def get_daily_summary(
    games: str | None = Query(
        default=None,
        description="Comma-separated game keys. Defaults to daily category pools.",
        max_length=4000,
    ),
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    keys = [k.strip() for k in (games or "").split(",") if k.strip()] or daily_game_keys()
    return await daily_summary(session, keys, viewer=actor.user_id)


@router.get("/daily/{game_key}")
async def get_daily_game_board(
    game_key: str,
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    return await daily_board(session, game_key, viewer=actor.user_id, limit=limit)


@router.get("/{scope}")
async def get_leaderboard(
    scope: str,
    period: str = Query(default="week", max_length=8),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    return await leaderboard(session, scope=scope, period=period, viewer=actor.user_id, limit=limit)
