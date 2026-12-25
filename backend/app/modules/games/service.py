from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import Actor
from app.common.errors import AppError
from app.config import get_settings
from app.infrastructure.postgres.models import GamePlay, GuestSession, MiniGame
from app.modules.challenges.service import attach_play_to_challenge, serialize_challenge
from app.modules.economy.service import grant_game, lookup_game_reward
from app.modules.games.scoring import clamp_score, min_plausible_duration_ms, percentile
from app.modules.matchmaking.service import attach_play_to_match, serialize_match
from app.modules.responses.service import _bump_daily

PLAYS_PER_MINUTE_LIMIT = 30

# Inline board puzzles: faster finish ranks higher (percentile from durationMs).
_DURATION_RANK_ENGINES = frozenset(
    {"word_search", "spot_difference", "memory", "maze", "connect_dots", "arrow_puzzle"}
)


def _rank_by(game: MiniGame) -> str:
    cfg = game.config or {}
    explicit = cfg.get("rankBy")
    if explicit in ("duration", "score"):
        return explicit
    engine = getattr(game, "engine", None)
    if engine in _DURATION_RANK_ENGINES:
        return "duration"
    return "score"


def catalog_entry(g: MiniGame) -> dict:
    from app.modules.runtime_config.difficulty import apply_runtime_game_config

    entry = {"key": g.key, "title": g.title, "blurb": g.blurb, "config": apply_runtime_game_config(g.key, g.config or {})}
    if getattr(g, "engine", None):
        entry["engine"] = g.engine
        entry["variation"] = g.variation
        entry["configVersion"] = g.config_version
    entry["scoreDirection"] = getattr(g, "score_direction", None) or "higher_is_better"
    entry["rankBy"] = _rank_by(g)
    return entry


async def _recent_play_count(session: AsyncSession, actor: Actor) -> int:
    since = datetime.now(UTC) - timedelta(minutes=1)
    stmt = select(func.count()).select_from(GamePlay).where(GamePlay.created_at >= since)
    if actor.user_id:
        stmt = stmt.where(GamePlay.user_id == actor.user_id)
    else:
        stmt = stmt.where(GamePlay.guest_session_id == actor.guest_id)
    return int(await session.scalar(stmt) or 0)


async def _existing_play(
    session: AsyncSession,
    actor: Actor,
    game_key: str,
    idempotency_key: str,
) -> GamePlay | None:
    stmt = select(GamePlay).where(GamePlay.game_key == game_key, GamePlay.idempotency_key == idempotency_key)
    if actor.user_id:
        stmt = stmt.where(GamePlay.user_id == actor.user_id)
    else:
        stmt = stmt.where(GamePlay.guest_session_id == actor.guest_id)
    return await session.scalar(stmt)


def _no_coins() -> dict:
    return {"coinsEarned": 0, "balance": None}


async def _play_coins(session: AsyncSession, actor: Actor, play_id, *, created: bool, local_day) -> dict:
    if not actor.user_id or play_id is None:
        return _no_coins()
    if created:
        return await grant_game(session, actor.user_id, play_id, local_day)
    # Replay still returns the prior grant so the result screen can show "+N coins",
    # but clients must treat coinsEarned as display-only unless this submit created the play.
    return await lookup_game_reward(session, actor.user_id, play_id)


async def _challenge_payload(
    session: AsyncSession, actor: Actor, challenge_id: UUID | None
) -> dict:
    if not challenge_id or not actor.user_id:
        return {}
    from app.infrastructure.postgres.models import Challenge

    row = await session.get(Challenge, challenge_id)
    if row is None:
        return {}
    return {"challenge": await serialize_challenge(session, row, viewer_id=actor.user_id)}


async def _match_payload(session: AsyncSession, actor: Actor, match_id: UUID | None) -> dict:
    if not match_id or not actor.user_id:
        return {}
    from app.infrastructure.postgres.models import Match

    row = await session.get(Match, match_id)
    if row is None:
        return {}
    return {"match": await serialize_match(session, row, viewer_id=actor.user_id)}


async def submit_play(
    session: AsyncSession,
    actor: Actor,
    game_key: str,
    score: int,
    duration_ms: int,
    idempotency_key: str | None,
    meta: dict | None = None,
    local_day=None,
    challenge_id: UUID | None = None,
    match_id: UUID | None = None,
    daily: bool = False,
) -> dict:
    game = await session.get(MiniGame, game_key)
    if game is None or game.status != "enabled":
        raise AppError("not_found", "Game not available.", 404)
    from app.modules.feed.availability import game_available

    if not game_available(game_key, getattr(game, "engine", None)):
        raise AppError("not_found", "Game not available.", 404)
    max_score = int((game.config or {}).get("maxScore") or 1000000)
    score = clamp_score(score, max_score)
    duration_ms = max(0, min(duration_ms, 7_200_000))  # 2h safety max
    direction = getattr(game, "score_direction", None) or "higher_is_better"
    rank_by = _rank_by(game)

    if challenge_id is not None and match_id is not None:
        raise AppError("invalid", "Use challengeId or matchId, not both.", 422)
    if challenge_id is not None and not actor.user_id:
        raise AppError("user_required", "Sign in to play a challenge.", 401)
    if match_id is not None and not actor.user_id:
        raise AppError("user_required", "Sign in to play an online match.", 401)
    if daily and (challenge_id is not None or match_id is not None):
        raise AppError("invalid", "Daily plays cannot be attached to a battle.", 422)
    if daily and not actor.user_id:
        raise AppError("user_required", "Sign in to play today's challenge.", 401)

    # Ensure daily marker lands in summary even if meta was engine-less.
    if daily:
        meta = dict(meta or {})
        summary = dict(meta.get("summary") or {})
        summary["daily"] = True
        meta["summary"] = summary

    if daily and actor.user_id:
        from app.modules.leaderboard.daily import daily_day_start, viewer_daily_play

        existing_daily = await viewer_daily_play(session, game_key, actor.user_id, daily_day_start())
        if existing_daily is not None:
            # Idempotent retry of the same play should still succeed below via idempotency_key.
            if not idempotency_key or existing_daily.idempotency_key != idempotency_key:
                raise AppError(
                    "already_played_today",
                    "You already locked today's score for this game.",
                    409,
                )

    if meta:
        attempts = (meta.get("summary") or {}).get("attempts")
        if score > 0 and duration_ms < min_plausible_duration_ms(attempts):
            raise AppError("implausible_play", "This play could not be recorded.", 422)

    if idempotency_key:
        existing = await _existing_play(session, actor, game_key, idempotency_key)
        if existing:
            if challenge_id and actor.user_id and existing.challenge_id != challenge_id:
                await attach_play_to_challenge(
                    session, challenge_id=challenge_id, user_id=actor.user_id, play=existing
                )
            if match_id and actor.user_id and existing.match_id != match_id:
                await attach_play_to_match(
                    session, match_id=match_id, user_id=actor.user_id, play=existing
                )
            if daily and actor.user_id:
                from app.modules.leaderboard.daily import daily_stats_for_submit

                stats = await daily_stats_for_submit(session, game_key, actor.user_id)
            else:
                stats = await game_stats(
                    session,
                    game_key,
                    existing.score,
                    direction,
                    duration_ms=existing.duration_ms,
                    rank_by=rank_by,
                )
            coins = await _play_coins(session, actor, existing.id, created=False, local_day=local_day)
            return {
                "playId": str(existing.id),
                "score": existing.score,
                "created": False,
                **stats,
                "promptAccountCreation": _prompt(actor),
                **coins,
                **(
                    await _challenge_payload(
                        session, actor, challenge_id or getattr(existing, "challenge_id", None)
                    )
                ),
                **(
                    await _match_payload(
                        session, actor, match_id or getattr(existing, "match_id", None)
                    )
                ),
            }

    if await _recent_play_count(session, actor) >= PLAYS_PER_MINUTE_LIMIT:
        raise AppError("rate_limited", "Too many plays — take a short break.", 429)

    play = GamePlay(
        game_key=game_key,
        user_id=actor.user_id,
        guest_session_id=actor.guest_id,
        score=score,
        duration_ms=duration_ms,
        idempotency_key=idempotency_key,
        engine=(meta or {}).get("engine"),
        variation=(meta or {}).get("variation"),
        seed=(meta or {}).get("seed"),
        engine_version=(meta or {}).get("engine_version"),
        config_version=getattr(game, "config_version", None) if meta else None,
        summary=(meta or {}).get("summary"),
        challenge_id=challenge_id,
        match_id=match_id,
    )
    session.add(play)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        if not idempotency_key:
            raise AppError("conflict", "Could not record play.", 409) from None
        existing = await _existing_play(session, actor, game_key, idempotency_key)
        if existing is None:
            raise AppError("conflict", "Could not record play.", 409) from None
        stats = await game_stats(
            session,
            game_key,
            existing.score,
            direction,
            duration_ms=existing.duration_ms,
            rank_by=rank_by,
        )
        coins = await _play_coins(session, actor, existing.id, created=False, local_day=local_day)
        return {
            "playId": str(existing.id),
            "score": existing.score,
            "created": False,
            **stats,
            "promptAccountCreation": _prompt(actor),
            **coins,
            **(
                await _challenge_payload(
                    session, actor, challenge_id or getattr(existing, "challenge_id", None)
                )
            ),
            **(
                await _match_payload(
                    session, actor, match_id or getattr(existing, "match_id", None)
                )
            ),
        }

    if challenge_id and actor.user_id:
        await attach_play_to_challenge(
            session, challenge_id=challenge_id, user_id=actor.user_id, play=play
        )
    if match_id and actor.user_id:
        await attach_play_to_match(session, match_id=match_id, user_id=actor.user_id, play=play)

    if actor.guest_id:
        guest = await session.get(GuestSession, actor.guest_id)
        if guest:
            guest.games_played_count += 1
            actor.engagements = guest.moments_responded_count + guest.games_played_count
    if actor.user_id:
        await _bump_daily(session, actor.user_id, games=1)
    await session.flush()
    coins = await _play_coins(session, actor, play.id, created=True, local_day=local_day)
    if daily and actor.user_id:
        from app.modules.leaderboard.daily import daily_stats_for_submit

        stats = await daily_stats_for_submit(session, game_key, actor.user_id)
    else:
        stats = await game_stats(
            session, game_key, score, direction, duration_ms=duration_ms, rank_by=rank_by
        )
    return {
        "playId": str(play.id),
        "score": score,
        "created": True,
        **stats,
        "promptAccountCreation": _prompt(actor),
        **coins,
        **(await _challenge_payload(session, actor, challenge_id)),
        **(await _match_payload(session, actor, match_id)),
    }


def _prompt(actor: Actor) -> bool:
    return actor.kind == "guest" and actor.engagements >= get_settings().account_prompt_after


async def game_stats(
    session: AsyncSession,
    game_key: str,
    score: int | None = None,
    direction: str = "higher_is_better",
    *,
    duration_ms: int | None = None,
    rank_by: str = "score",
) -> dict:
    day_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    plays_today = await session.scalar(
        select(func.count()).select_from(GamePlay).where(
            GamePlay.game_key == game_key, GamePlay.created_at >= day_start
        )
    )
    scores = list(
        await session.scalars(
            select(GamePlay.score).where(GamePlay.game_key == game_key, GamePlay.created_at >= day_start)
        )
    )
    avg = round(sum(scores) / len(scores), 1) if scores else 0.0
    payload = {"playsToday": int(plays_today or 0), "averageScore": avg}
    if rank_by == "duration" and duration_ms is not None:
        durations = list(
            await session.scalars(
                select(GamePlay.duration_ms).where(
                    GamePlay.game_key == game_key, GamePlay.created_at >= day_start
                )
            )
        )
        payload["percentile"] = percentile(duration_ms, durations, lower_is_better=True)
    elif score is not None:
        payload["percentile"] = percentile(score, scores, lower_is_better=direction == "lower_is_better")
    return payload
