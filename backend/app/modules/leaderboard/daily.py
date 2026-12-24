"""Per-game daily score leaderboards (Asia/Kolkata calendar day), with bot seeding for cold start."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.errors import AppError
from app.infrastructure.postgres.models import GamePlay, MiniGame, Profile, User
from app.modules.games.scoring import clamp_score, min_plausible_duration_ms
from app.modules.leaderboard.daily_categories import daily_game_keys
from app.modules.leaderboard.service import rank_rows
from app.modules.matchmaking import bots as bot_ops

SEED_TARGET = 24
MAX_LIMIT = 100

# One shared Daily Arena day for every player. Asia/Kolkata is UTC+05:30 with no DST,
# so midnight is the same instant worldwide.
DAILY_TZ = timezone(timedelta(hours=5, minutes=30))


def _as_utc(now: datetime | None) -> datetime:
    n = now or datetime.now(UTC)
    if n.tzinfo is None:
        return n.replace(tzinfo=UTC)
    return n.astimezone(UTC)


def daily_day_start(now: datetime | None = None) -> datetime:
    """Start of the current Daily Arena day (midnight Asia/Kolkata), as UTC."""
    local = _as_utc(now).astimezone(DAILY_TZ)
    start_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start_local.astimezone(UTC)


def daily_day_end(now: datetime | None = None) -> datetime:
    """Next midnight Asia/Kolkata, as UTC."""
    local = _as_utc(now).astimezone(DAILY_TZ)
    start_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return (start_local + timedelta(days=1)).astimezone(UTC)


def utc_day_start(now: datetime | None = None) -> datetime:
    """Alias kept for callers; Daily Arena uses the shared midnight day."""
    return daily_day_start(now)


def utc_day_end(now: datetime | None = None) -> datetime:
    return daily_day_end(now)


def _daily_clause():
    return GamePlay.summary.contains({"daily": True})


def _visible():
    return [
        User.status == "active",
        or_(Profile.user_id.is_(None), Profile.default_visibility != "private"),
    ]


def share_tier(rank: int | None, total: int) -> str | None:
    """Generous share framing so solid scores often read as Top 1% / Top 5%."""
    if rank is None or total <= 0 or rank < 1:
        return None
    if rank <= max(1, int(total * 0.03)):
        return "top1"
    if rank <= max(2, int(total * 0.08)):
        return "top5"
    if rank <= max(4, int(total * 0.15)):
        return "top10"
    return None


def _rank_by(game: MiniGame | None) -> str:
    if game is None:
        return "score"
    cfg = game.config or {}
    explicit = cfg.get("rankBy")
    if explicit in ("duration", "score"):
        return explicit
    engine = getattr(game, "engine", None)
    if engine in {"word_search", "spot_difference", "memory", "maze", "connect_dots", "arrow_puzzle"}:
        return "duration"
    return "score"


def _seed_score(*, max_score: int, direction: str, rank_by: str) -> tuple[int, int]:
    """Mid-skewed scores so a strong human run lands near the top."""
    if rank_by == "duration" or direction == "lower_is_better":
        duration = random.randint(28_000, 95_000)
        score = clamp_score(random.randint(20, max(40, int(max_score * 0.55))), max_score)
        return score, max(min_plausible_duration_ms(None), duration)

    roll = random.random()
    if roll < 0.08:
        frac = random.uniform(0.78, 0.92)
    elif roll < 0.25:
        frac = random.uniform(0.62, 0.78)
    else:
        frac = random.uniform(0.28, 0.62)
    score = clamp_score(int(max_score * frac), max_score)
    duration = random.randint(18_000, 70_000)
    return score, max(min_plausible_duration_ms(None), duration)


async def _ensure_bots_public(session: AsyncSession) -> None:
    await bot_ops.ensure_bot_pool(session)
    bot_ids = list(await session.scalars(select(User.id).where(User.is_bot.is_(True))))
    if not bot_ids:
        return
    profiles = list(await session.scalars(select(Profile).where(Profile.user_id.in_(bot_ids))))
    dirty = False
    for p in profiles:
        if p.default_visibility != "public":
            p.default_visibility = "public"
            dirty = True
    if dirty:
        await session.flush()


async def ensure_daily_seeds(session: AsyncSession, game_key: str) -> int:
    """Idempotent: ensure ~SEED_TARGET bot daily plays for the current Daily Arena day."""
    game = await session.get(MiniGame, game_key)
    if game is None or game.status != "enabled":
        return 0

    await _ensure_bots_public(session)
    day_start = daily_day_start()
    existing = int(
        await session.scalar(
            select(func.count())
            .select_from(GamePlay)
            .join(User, User.id == GamePlay.user_id)
            .where(
                GamePlay.game_key == game_key,
                GamePlay.created_at >= day_start,
                _daily_clause(),
                User.is_bot.is_(True),
            )
        )
        or 0
    )
    if existing >= SEED_TARGET:
        return existing

    bots = list(
        await session.scalars(
            select(User).where(User.is_bot.is_(True), User.status == "active").order_by(User.auth_subject)
        )
    )
    if not bots:
        return existing

    already = set(
        await session.scalars(
            select(GamePlay.user_id).where(
                GamePlay.game_key == game_key,
                GamePlay.created_at >= day_start,
                _daily_clause(),
                GamePlay.user_id.in_([b.id for b in bots]),
            )
        )
    )

    direction = getattr(game, "score_direction", None) or "higher_is_better"
    max_score = int((game.config or {}).get("maxScore") or 1_000_000)
    rank_by = _rank_by(game)
    need = SEED_TARGET - existing
    created = 0
    for bot in bots:
        if created >= need:
            break
        if bot.id in already:
            continue
        score, duration_ms = _seed_score(max_score=max_score, direction=direction, rank_by=rank_by)
        session.add(
            GamePlay(
                game_key=game_key,
                user_id=bot.id,
                score=score,
                duration_ms=duration_ms,
                idempotency_key=f"daily-seed:{game_key}:{day_start.date().isoformat()}:{bot.auth_subject}",
                engine=getattr(game, "engine", None),
                variation=getattr(game, "variation", None),
                config_version=getattr(game, "config_version", None),
                summary={"daily": True, "seed": True},
            )
        )
        created += 1
    if created:
        await session.flush()
    return existing + created


async def viewer_daily_play(
    session: AsyncSession, game_key: str, viewer: UUID | None, day_start: datetime | None = None
) -> GamePlay | None:
    if not viewer:
        return None
    start = day_start or daily_day_start()
    return await session.scalar(
        select(GamePlay)
        .where(
            GamePlay.game_key == game_key,
            GamePlay.user_id == viewer,
            GamePlay.created_at >= start,
            _daily_clause(),
        )
        .order_by(GamePlay.created_at.asc())
        .limit(1)
    )


async def _ranked_rows(
    session: AsyncSession,
    game_key: str,
    day_start: datetime,
    rank_by: str,
    ascending: bool,
):
    value_col = GamePlay.duration_ms if rank_by == "duration" else GamePlay.score
    q = (
        select(
            GamePlay.user_id,
            GamePlay.score,
            GamePlay.duration_ms,
            value_col.label("sort_value"),
            Profile,
        )
        .join(User, User.id == GamePlay.user_id)
        .outerjoin(Profile, Profile.user_id == GamePlay.user_id)
        .where(
            GamePlay.game_key == game_key,
            GamePlay.created_at >= day_start,
            GamePlay.user_id.is_not(None),
            _daily_clause(),
            *_visible(),
        )
    )
    rows = (await session.execute(q)).all()
    by_user: dict[UUID, object] = {}
    for r in rows:
        if r.user_id not in by_user:
            by_user[r.user_id] = r
    unique = list(by_user.values())
    unique.sort(key=lambda r: (int(r.sort_value), str(r.user_id)), reverse=not ascending)
    if ascending:
        ranks = rank_rows([-int(r.sort_value) for r in unique])
    else:
        ranks = rank_rows([int(r.sort_value) for r in unique])
    return list(zip(ranks, unique, strict=True))


async def daily_board(
    session: AsyncSession,
    game_key: str,
    viewer: UUID | None,
    limit: int = 50,
    *,
    seed: bool = True,
) -> dict:
    game = await session.get(MiniGame, game_key)
    from app.modules.feed.availability import game_available

    if game is None or game.status != "enabled" or not game_available(game_key, getattr(game, "engine", None)):
        raise AppError("not_found", "Game not available.", 404)

    limit = max(1, min(limit, MAX_LIMIT))
    if seed:
        await ensure_daily_seeds(session, game_key)

    day_start = daily_day_start()
    resets_at = daily_day_end()
    direction = getattr(game, "score_direction", None) or "higher_is_better"
    rank_by = _rank_by(game)
    ascending = rank_by == "duration" or direction == "lower_is_better"

    ranked = await _ranked_rows(session, game_key, day_start, rank_by, ascending)
    total = len(ranked)
    entries = []
    you_entry = None
    for rank, r in ranked:
        entry = {
            "rank": rank,
            "userId": str(r.user_id),
            "displayName": r.Profile.display_name if r.Profile else "Player",
            "avatarKey": r.Profile.avatar_key if r.Profile else None,
            "score": int(r.score),
            "durationMs": int(r.duration_ms),
            "isYou": viewer is not None and r.user_id == viewer,
        }
        if entry["isYou"]:
            you_entry = {**entry, "shareTier": share_tier(rank, total)}
        if len(entries) < limit:
            entries.append(entry)

    mine = await viewer_daily_play(session, game_key, viewer, day_start)
    played = mine is not None
    if played and you_entry is None and viewer is not None and mine is not None:
        you_entry = {
            "rank": None,
            "userId": str(viewer),
            "displayName": "You",
            "avatarKey": None,
            "score": int(mine.score),
            "durationMs": int(mine.duration_ms),
            "isYou": True,
            "hidden": True,
            "shareTier": None,
        }

    return {
        "gameKey": game_key,
        "period": "day",
        "resetsAt": resets_at.isoformat().replace("+00:00", "Z"),
        "rankBy": rank_by,
        "scoreDirection": direction,
        "played": played,
        "locked": played,
        "totalPlayers": total,
        "entries": entries,
        "you": you_entry,
    }


async def daily_summary(session: AsyncSession, game_keys: list[str], viewer: UUID | None) -> dict:
    """Compact per-game status for the Daily home list."""
    from app.modules.feed.availability import game_available

    keys = [k for k in game_keys if k and game_available(k)][:80]
    if not keys:
        keys = [k for k in daily_game_keys() if game_available(k)][:40]

    day_start = daily_day_start()
    resets_at = daily_day_end()

    # Seed a handful of popular keys so the first board open isn't empty.
    for key in keys[:12]:
        await ensure_daily_seeds(session, key)

    games: dict[str, dict] = {}
    for key in keys:
        mine = await viewer_daily_play(session, key, viewer, day_start)
        count = int(
            await session.scalar(
                select(func.count())
                .select_from(GamePlay)
                .where(
                    GamePlay.game_key == key,
                    GamePlay.created_at >= day_start,
                    GamePlay.user_id.is_not(None),
                    _daily_clause(),
                )
            )
            or 0
        )
        if mine and viewer:
            # Cheap rank among today's daily plays without full board payload.
            game = await session.get(MiniGame, key)
            direction = (
                (getattr(game, "score_direction", None) or "higher_is_better") if game else "higher_is_better"
            )
            rank_by = _rank_by(game)
            ascending = rank_by == "duration" or direction == "lower_is_better"
            my_val = int(mine.duration_ms if rank_by == "duration" else mine.score)
            others = list(
                await session.scalars(
                    select(GamePlay.duration_ms if rank_by == "duration" else GamePlay.score).where(
                        GamePlay.game_key == key,
                        GamePlay.created_at >= day_start,
                        GamePlay.user_id.is_not(None),
                        _daily_clause(),
                    )
                )
            )
            if ascending:
                better = sum(1 for s in others if int(s) < my_val)
            else:
                better = sum(1 for s in others if int(s) > my_val)
            rank = better + 1
            games[key] = {
                "played": True,
                "locked": True,
                "rank": rank,
                "score": int(mine.score),
                "players": count,
                "shareTier": share_tier(rank, max(count, 1)),
            }
        else:
            games[key] = {
                "played": False,
                "locked": False,
                "rank": None,
                "score": None,
                "players": count,
                "shareTier": None,
            }

    return {"resetsAt": resets_at.isoformat().replace("+00:00", "Z"), "games": games}


async def daily_stats_for_submit(
    session: AsyncSession,
    game_key: str,
    viewer: UUID,
) -> dict:
    """Rank + shareTier after a daily submit (board includes this play)."""
    board = await daily_board(session, game_key, viewer, limit=50, seed=True)
    you = board.get("you") or {}
    total = int(board.get("totalPlayers") or 0)
    rank = you.get("rank")
    tier = you.get("shareTier") or share_tier(rank if isinstance(rank, int) else None, total)
    if isinstance(rank, int) and total:
        pct = round(100.0 * (total - rank) / max(total, 1), 1)
    else:
        pct = 50.0
    return {
        "percentile": max(0.0, min(100.0, pct)),
        "dailyRank": rank,
        "dailyTotal": total,
        "shareTier": tier,
        "playsToday": total,
        "averageScore": 0,
    }
