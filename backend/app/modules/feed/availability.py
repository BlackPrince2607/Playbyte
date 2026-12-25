"""Temporary category availability. Configuration only — no category rows are changed."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.common.errors import AppError
from app.infrastructure.postgres.models import Category, MiniGame, Moment
from app.modules.feed.game_interests import GAME_INTERESTS

# Maths, Math Puzzles, and Word Puzzles stay hidden until backend content is ready.
# Set DISABLED_CATEGORIES to an empty string to reactivate every configured category.
DEFAULT_DISABLED_CATEGORIES = "maths,math-puzzles,word-puzzles"


def parse_disabled_categories(raw: str | None) -> frozenset[str]:
    if raw is None:
        raw = DEFAULT_DISABLED_CATEGORIES
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def disabled_category_slugs() -> frozenset[str]:
    from app.modules.runtime_config.store import current_config

    return frozenset(current_config()["visibility"]["disabledCategories"])


def disabled_game_keys() -> frozenset[str]:
    from app.modules.runtime_config.store import current_config

    return frozenset(current_config()["visibility"]["disabledGames"])


def games_enabled() -> bool:
    from app.modules.runtime_config.store import current_config

    flags = current_config()["flags"]
    return bool(flags["gamesEnabled"]) and not bool(flags["maintenanceMode"])


def category_available(slug: str | None) -> bool:
    if not slug:
        return True
    return slug not in disabled_category_slugs()


def category_row_available(category: Any) -> bool:
    if category is None:
        return True
    if getattr(category, "active", True) is False:
        return False
    return category_available(str(getattr(category, "slug", "") or ""))


def moment_available(moment: Any) -> bool:
    return category_row_available(getattr(moment, "category", None))


def game_available(key: str, engine: str | None = None) -> bool:
    """A mapped game stays available while at least one of its categories is available."""
    del engine
    if not games_enabled() or key in disabled_game_keys():
        return False
    mapped = GAME_INTERESTS.get(key)
    if mapped is None:
        return True
    return any(category_available(slug) for slug in mapped)


def visible_interest_ids(submitted: list[UUID], existing: list[UUID], categories: dict[UUID, Any]) -> list[UUID]:
    """Keep previously saved disabled interests when a client can no longer send them."""
    kept = [
        cid
        for cid in existing
        if cid in categories and not category_row_available(categories[cid])
    ]
    accepted: list[UUID] = []
    for cid in submitted:
        category = categories.get(cid)
        if category is not None and not category_row_available(category):
            continue
        accepted.append(cid)
    merged: list[UUID] = []
    for cid in [*accepted, *kept]:
        if cid not in merged:
            merged.append(cid)
    return merged


async def assert_moment_available(session: AsyncSession, moment_id: UUID) -> Moment:
    moment = await session.get(Moment, moment_id, options=[selectinload(Moment.category)])
    if moment is None or not moment_available(moment):
        raise AppError("not_found", "Moment not found.", 404)
    category = getattr(moment, "category", None)
    if category is None and moment.category_id:
        category = await session.get(Category, moment.category_id)
        if category is not None and not category_row_available(category):
            raise AppError("not_found", "Moment not found.", 404)
    return moment


async def assert_game_available(session: AsyncSession, game_key: str) -> MiniGame:
    game = await session.get(MiniGame, game_key)
    if game is None or game.status != "enabled" or not game_available(game_key, getattr(game, "engine", None)):
        raise AppError("not_found", "Game not available.", 404)
    return game
