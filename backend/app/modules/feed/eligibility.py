"""Shared feed eligibility for moment cards and mini-game cards.

Genre describes what the content is (trivia, poll, puzzle). Delivery format describes
how the feed carries it (moment or mini_game). Eligibility uses the viewer's history
and the stable content identity, so a trivia game delivered as a mini_game follows
the same kind of history check as a trivia moment.

Interaction states are kept apart:
- displayed or opened without an answer does not consume the card
- dismissed without an answer does not consume the card
- partially played and completed sessions count as played
- a content game whose questions are all answered stays out until new questions exist
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgres.models import ContentItem, ContentItemExposure, GameEvent, GamePlay

# Rotation spacing for a played game that still has questions or uses repeatable play.
GAME_COOLDOWN = timedelta(minutes=30)

CONTENT_ENGINES = frozenset(
    {"guess", "emoji_guess", "fact_fake", "odd_one_out", "choice", "spot_difference", "word_search"}
)

ANSWERED_EVENT_NAMES = (
    "quiz_answer",
    "choice_pick",
    "spot_found",
    "ws_found",
    "connect_pair",
)

GUESS_TYPES = {
    "flag": "flag",
    "indian_state": "indian_state",
    "food": "food",
    "landmark": "landmark",
    "cricket": "cricketer",
    "football": "footballer",
    "mythology": "myth_figure",
    "movie": "movie",
    "dialogue": "movie",
    "logo": "logo",
    "brand": "brand",
}

EMOJI_TYPES = {
    "movie": "emoji_movie",
    "phrase": "emoji_phrase",
    "word": "emoji_word",
    "song": "emoji_song",
    "cricket": "emoji_cricket",
    "football": "emoji_football",
    "mythology": "emoji_mythology",
    "celebrity": "emoji_celebrity",
    "brand": "emoji_brand",
}


@dataclass(frozen=True)
class ContentIdentity:
    content_id: str
    genre: str
    delivery_format: str


@dataclass
class GameInteraction:
    last_played_at: datetime | None = None
    completed: bool = False
    answered_ids: set[str] = field(default_factory=set)


def game_genre(game: Any) -> str:
    config = getattr(game, "config", None)
    config = config if isinstance(config, dict) else {}
    genre = config.get("genre")
    if isinstance(genre, str) and genre.strip():
        return genre.strip().lower()
    tag = config.get("tag")
    if isinstance(tag, str) and tag.strip():
        return tag.strip().lower()
    engine = getattr(game, "engine", None)
    return str(engine or "game").lower()


def game_identity(game: Any) -> ContentIdentity:
    return ContentIdentity(
        content_id=f"game:{game.key}",
        genre=game_genre(game),
        delivery_format="mini_game",
    )


def is_content_game(game: Any) -> bool:
    engine = getattr(game, "engine", None) or ""
    if engine not in CONTENT_ENGINES:
        return False
    variation = getattr(game, "variation", None) or ""
    if engine == "odd_one_out" and variation in {"numbers", "lookalike"}:
        return False
    return True


def content_type_for(game: Any) -> str | None:
    engine = getattr(game, "engine", None) or ""
    variation = getattr(game, "variation", None) or ""
    if engine == "guess":
        return GUESS_TYPES.get(variation)
    if engine == "emoji_guess":
        return EMOJI_TYPES.get(variation)
    if engine == "fact_fake":
        return "fact"
    if engine == "odd_one_out" and variation in {"words", "emoji"}:
        return "word_group"
    if engine == "choice":
        return "choice_pair"
    if engine == "spot_difference":
        return "spot_pair"
    if engine == "word_search":
        return "word_group"
    return None


def _aware(value: datetime, reference: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=reference.tzinfo)
    return value


def game_is_eligible(
    interaction: GameInteraction | datetime | None,
    now: datetime,
    *,
    content_game: bool = False,
    exhausted: bool = False,
    cooldown: timedelta = GAME_COOLDOWN,
) -> bool:
    if isinstance(interaction, datetime):
        interaction = GameInteraction(last_played_at=interaction, completed=True)
    if content_game and exhausted:
        return False
    if interaction is None or interaction.last_played_at is None:
        return True
    return now - _aware(interaction.last_played_at, now) >= cooldown


def select_eligible_games(
    games: list[Any],
    last_interactions: Mapping[str, GameInteraction | datetime],
    now: datetime,
    *,
    other_content_available: bool,
    exhausted_keys: set[str] | None = None,
) -> list[Any]:
    """Drop duplicate game keys and games that the viewer's history excludes.

    Exhausted content games stay out. If every remaining game is only waiting on
    rotation and no other feed content is available, repeatable games can return
    so the feed is not empty. Exhausted content games are not used for that.
    """
    exhausted_keys = exhausted_keys or set()
    unique: list[Any] = []
    seen: set[str] = set()
    for game in games:
        key = str(game.key)
        if key in seen:
            continue
        seen.add(key)
        unique.append(game)

    def allowed(game: Any) -> bool:
        return game_is_eligible(
            last_interactions.get(str(game.key)),
            now,
            content_game=is_content_game(game),
            exhausted=str(game.key) in exhausted_keys,
        )

    eligible = [game for game in unique if allowed(game)]
    if not eligible and unique and not other_content_available:
        return [
            game
            for game in unique
            if not (is_content_game(game) and str(game.key) in exhausted_keys)
        ]
    return eligible


async def game_last_interactions(
    session: AsyncSession,
    user_id,
    guest_id,
    *,
    before: datetime | None = None,
) -> dict[str, GameInteraction]:
    """Played sessions for each game. Opening, display, and dismissal without an answer are ignored."""
    if not (user_id or guest_id):
        return {}
    guests: list = []
    if guest_id:
        guests.append(guest_id)
    if user_id:
        from app.infrastructure.postgres.models import GuestSession

        converted = await session.execute(
            select(GuestSession.id).where(GuestSession.converted_user_id == user_id)
        )
        for row in _rows(converted):
            gid = row[0] if isinstance(row, (tuple, list)) else getattr(row, "id", row)
            if isinstance(gid, type(user_id)) and gid not in guests:
                guests.append(gid)

    latest: dict[str, GameInteraction] = {}

    def visible(when: datetime) -> bool:
        if before is None:
            return True
        return _aware(when, before) < _aware(before, when)

    def remember(key: str | None, when: datetime | None, *, completed: bool, item_id: str | None = None) -> None:
        if not isinstance(key, str) or not isinstance(when, datetime) or not visible(when):
            return
        entry = latest.setdefault(key, GameInteraction())
        if entry.last_played_at is None or when > entry.last_played_at:
            entry.last_played_at = when
        if completed:
            entry.completed = True
        if item_id:
            entry.answered_ids.add(item_id)

    def owner(model):
        clauses = []
        if user_id:
            clauses.append(model.user_id == user_id)
        if guests:
            clauses.append(model.guest_session_id.in_(guests))
        return or_(*clauses) if clauses else None

    play_owner = owner(GamePlay)
    if play_owner is not None:
        rows = await session.execute(select(GamePlay.game_key, GamePlay.created_at).where(play_owner))
        for key, when in _pairs(rows):
            remember(key, when, completed=True)

    event_owner = owner(GameEvent)
    if event_owner is not None:
        rows = await session.execute(
            select(GameEvent.game_key, GameEvent.received_at, GameEvent.type, GameEvent.name, GameEvent.props).where(
                event_owner,
                or_(
                    GameEvent.type == "GAME_COMPLETED",
                    GameEvent.name.in_(ANSWERED_EVENT_NAMES),
                ),
            )
        )
        for row in _rows(rows):
            if not isinstance(row, (tuple, list)) or len(row) < 5:
                continue
            key, when, event_type, name, props = row[:5]
            item_id = None
            if isinstance(props, dict):
                for field_name in ("item", "itemId", "contentId", "contentItemId"):
                    value = props.get(field_name)
                    if isinstance(value, str) and value:
                        item_id = value
                        break
            if event_type == "GAME_COMPLETED":
                remember(key, when, completed=True)
            elif name in ANSWERED_EVENT_NAMES:
                remember(key, when, completed=False, item_id=item_id)

    exposure_owner = owner(ContentItemExposure)
    if exposure_owner is not None:
        rows = await session.execute(
            select(
                ContentItemExposure.game_key,
                ContentItemExposure.content_item_id,
                ContentItemExposure.last_seen_at,
                ContentItemExposure.exposure_status,
            ).where(exposure_owner, ContentItemExposure.exposure_status == "COMPLETED")
        )
        for row in _rows(rows):
            if not isinstance(row, (tuple, list)) or len(row) < 4:
                continue
            key, item_id, when, _status = row[:4]
            remember(key, when, completed=False, item_id=item_id if isinstance(item_id, str) else None)
    return latest


async def exhausted_game_keys(
    session: AsyncSession,
    games: list[Any],
    interactions: dict[str, GameInteraction],
    *,
    locale: str | None = None,
) -> set[str]:
    """Content games whose stored questions have all been answered by this viewer."""
    answered: set[str] = set()
    for interaction in interactions.values():
        answered.update(interaction.answered_ids)
        for item_id in list(interaction.answered_ids):
            answered.add(item_id[: -len(".hi")] if item_id.endswith(".hi") else f"{item_id}.hi")
    if not answered:
        return set()
    types = {content_type_for(game) for game in games if is_content_game(game)}
    types.discard(None)
    if not types:
        return set()
    clauses = [
        ContentItem.type.in_(list(types)),
        ContentItem.status == "approved",
    ]
    if locale:
        clauses.append(ContentItem.locale == locale)
    rows = await session.execute(select(ContentItem.id, ContentItem.type).where(*clauses))
    by_type: dict[str, set[str]] = {}
    for row in _rows(rows):
        if not isinstance(row, (tuple, list)) or len(row) < 2:
            continue
        item_id, item_type = row[0], row[1]
        if isinstance(item_id, str) and isinstance(item_type, str):
            by_type.setdefault(item_type, set()).add(item_id)
    exhausted: set[str] = set()
    for game in games:
        if not is_content_game(game):
            continue
        item_type = content_type_for(game)
        available = by_type.get(item_type or "", set())
        if available and available <= answered:
            exhausted.add(str(game.key))
    return exhausted


def _rows(result) -> list:
    try:
        return list(result)
    except TypeError:
        return []


def _pairs(result) -> list[tuple]:
    pairs = []
    for row in _rows(result):
        if isinstance(row, (tuple, list)) and len(row) >= 2:
            pairs.append((row[0], row[1]))
    return pairs
