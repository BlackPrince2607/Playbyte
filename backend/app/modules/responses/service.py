from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.common.auth import Actor
from app.common.errors import AppError
from app.config import get_settings
from app.infrastructure.postgres.models import (
    ContentTopic,
    CrowdSnapshot,
    GuestSession,
    Moment,
    Response,
    UserDailyStat,
)
from app.infrastructure.queue.outbox import enqueue
from app.modules.content.lifecycle import topic_is_active
from app.modules.crowd.volume import volume_state
from app.modules.economy.service import grant_moment, lookup_moment_reward
from app.modules.feed.availability import moment_available
from app.modules.feed.service import my_response, serialize_snapshot


async def submit_response(
    session: AsyncSession,
    actor: Actor,
    moment_id: UUID,
    option_id: UUID,
    idempotency_key: str | None,
    local_day=None,
) -> dict:
    moment = await session.get(Moment, moment_id, options=[selectinload(Moment.options), selectinload(Moment.category)])
    if moment is None:
        raise AppError("not_found", "Moment not found.", 404)
    if not moment_available(moment):
        raise AppError("not_found", "Moment not found.", 404)
    existing = await my_response(session, moment_id, actor.user_id, actor.guest_id)
    if existing:
        snap = await session.get(CrowdSnapshot, moment_id)
        coins = await _response_coins(session, actor, existing.id, created=False, local_day=local_day, correct=False)
        return _result_payload(actor, existing, snap, created=False, moment=moment, coins=coins)
    now = datetime.now(UTC)
    if moment.status != "live":
        raise AppError("moment_closed", "This moment is not live.", 409)
    if moment.starts_at and moment.starts_at > now:
        raise AppError("moment_closed", "This moment is not open yet.", 409)
    if moment.ends_at and moment.ends_at <= now:
        raise AppError("moment_closed", "This moment has closed.", 409)
    if moment.topic_id is not None:
        topic = await session.get(ContentTopic, moment.topic_id)
        if topic is None or not topic_is_active(topic.topic_status, topic.expires_at, now=now):
            raise AppError("moment_closed", "This moment's topic is no longer active.", 409)
    option = next((o for o in moment.options if o.id == option_id), None)
    if option is None:
        raise AppError("invalid_option", "Option does not belong to this moment.", 422)

    if idempotency_key:
        stmt = select(Response).where(Response.moment_id == moment_id, Response.idempotency_key == idempotency_key)
        if actor.user_id:
            stmt = stmt.where(Response.user_id == actor.user_id)
        else:
            stmt = stmt.where(Response.guest_session_id == actor.guest_id)
        dup = await session.scalar(stmt)
        if dup:
            snap = await session.get(CrowdSnapshot, moment_id)
            coins = await _response_coins(session, actor, dup.id, created=False, local_day=local_day, correct=False)
            return _result_payload(actor, dup, snap, created=False, moment=moment, coins=coins)

    row = Response(
        moment_id=moment_id,
        option_id=option_id,
        user_id=actor.user_id,
        guest_session_id=actor.guest_id,
        idempotency_key=idempotency_key,
    )
    session.add(row)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        existing = await my_response(session, moment_id, actor.user_id, actor.guest_id)
        if existing is None:
            raise AppError("conflict", "Could not record response.", 409) from None
        moment = await session.get(Moment, moment_id, options=[selectinload(Moment.options)])
        snap = await session.get(CrowdSnapshot, moment_id)
        coins = await _response_coins(session, actor, existing.id, created=False, local_day=local_day, correct=False)
        return _result_payload(actor, existing, snap, created=False, moment=moment, coins=coins)
    await enqueue(
        session,
        "response.created",
        {
            "momentId": str(moment_id),
            "optionId": str(option_id),
            **({"actorUserId": str(actor.user_id)} if actor.user_id else {}),
        },
    )
    if actor.guest_id:
        guest = await session.get(GuestSession, actor.guest_id)
        if guest:
            guest.moments_responded_count += 1
            actor.engagements = guest.moments_responded_count + guest.games_played_count
    if actor.user_id:
        await _bump_daily(session, actor.user_id, moments=1)
    from app.modules.feed.service import mark_view_answered

    await mark_view_answered(session, moment_id, actor.user_id, actor.guest_id)
    await session.flush()
    snap = await _optimistic_snapshot(session, moment_id, option_id)
    correct = moment.scoring_mode == "correct_option" and bool(option.is_correct)
    coins = await _response_coins(session, actor, row.id, created=True, local_day=local_day, correct=correct)
    return _result_payload(actor, row, snap, created=True, moment=moment, coins=coins)


def _result_payload(
    actor: Actor,
    response: Response,
    snap: CrowdSnapshot | None,
    created: bool,
    *,
    moment: Moment | None = None,
    coins: dict | None = None,
) -> dict:
    settings = get_settings()
    prompt = actor.kind == "guest" and actor.engagements >= settings.account_prompt_after
    correct_id = None
    if moment and moment.scoring_mode == "correct_option":
        for o in moment.options:
            if o.is_correct:
                correct_id = str(o.id)
                break
    return {
        "responseId": str(response.id),
        "optionId": str(response.option_id),
        "created": created,
        "promptAccountCreation": prompt,
        "result": serialize_snapshot(response.moment_id, snap, correct_option_id=correct_id),
        **(coins or {"coinsEarned": 0, "balance": None}),
    }


async def _response_coins(
    session: AsyncSession,
    actor: Actor,
    response_id: UUID,
    *,
    created: bool,
    local_day,
    correct: bool,
) -> dict:
    if not actor.user_id or response_id is None:
        return {"coinsEarned": 0, "balance": None}
    # A repeat answer must not toast the reward again. The balance is still current.
    if not created:
        looked = await lookup_moment_reward(session, actor.user_id, response_id)
        return {"coinsEarned": 0, "balance": looked["balance"]}
    return await grant_moment(session, actor.user_id, response_id, local_day, correct=correct)


async def _lock_snapshot(session: AsyncSession, moment_id: UUID) -> CrowdSnapshot:
    # Concurrent first votes may see no snapshot. Let the primary key resolve insertion
    # and serialize read/modify/write with both other votes and outbox rebuilds.
    await session.execute(
        pg_insert(CrowdSnapshot)
        .values(moment_id=moment_id)
        .on_conflict_do_nothing(index_elements=[CrowdSnapshot.moment_id])
    )
    snap = await session.get(CrowdSnapshot, moment_id, with_for_update=True, populate_existing=True)
    assert snap is not None
    return snap


async def _optimistic_snapshot(session: AsyncSession, moment_id: UUID, option_id: UUID) -> CrowdSnapshot:
    snap = await _lock_snapshot(session, moment_id)
    counts = dict(snap.option_counts or {})
    key = str(option_id)
    counts[key] = int(counts.get(key, 0)) + 1
    snap.option_counts = counts
    snap.total_responses = int(snap.total_responses or 0) + 1
    snap.version = int(snap.version or 0) + 1
    snap.volume_state = volume_state(snap.total_responses)
    snap.generated_at = datetime.now(UTC)
    return snap


async def rebuild_snapshot(session: AsyncSession, moment_id: UUID) -> CrowdSnapshot:
    snap = await _lock_snapshot(session, moment_id)
    total = await session.scalar(select(func.count()).select_from(Response).where(Response.moment_id == moment_id))
    rows = await session.execute(
        select(Response.option_id, func.count()).where(Response.moment_id == moment_id).group_by(Response.option_id)
    )
    counts = {str(oid): int(c) for oid, c in rows.all()}
    minute_ago = datetime.now(UTC) - timedelta(minutes=1)
    last_min = await session.scalar(
        select(func.count())
        .select_from(Response)
        .where(Response.moment_id == moment_id, Response.created_at >= minute_ago)
    )
    snap.total_responses = int(total or 0)
    snap.option_counts = counts
    snap.joined_last_minute = int(last_min or 0)
    snap.version = int(snap.version or 0) + 1
    snap.volume_state = volume_state(snap.total_responses)
    snap.generated_at = datetime.now(UTC)
    return snap


async def _bump_daily(session: AsyncSession, user_id: UUID, moments: int = 0, games: int = 0) -> None:
    """Atomic upsert: column defaults only apply on INSERT, and concurrent first plays of the day must not collide."""
    today = datetime.now(UTC).date()
    stmt = pg_insert(UserDailyStat).values(
        user_id=user_id,
        date=today,
        moments_joined=moments,
        games_played=games,
        majority_matches=0,
        unique_people=0,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[UserDailyStat.user_id, UserDailyStat.date],
        set_={
            "moments_joined": func.coalesce(UserDailyStat.moments_joined, 0) + moments,
            "games_played": func.coalesce(UserDailyStat.games_played, 0) + games,
        },
    )
    await session.execute(stmt)
