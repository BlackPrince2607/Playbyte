"""Product push fan-out: prefs + daily cap + FCM + delivery dedupe."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.postgres.models import (
    Friendship,
    Moment,
    NotificationDelivery,
    NotificationPreference,
    Profile,
    PushToken,
    Response,
    ResponseVisibility,
    UserInterest,
)
from app.modules.notifications.fcm import fcm_configured, send_fcm_notification
from app.modules.notifications.policy import eligible_to_send

# Joins in the last minute that trigger a one-shot trending alert.
TRENDING_JOINS_PER_MINUTE = 10
# Hard ceiling per fan-out job so a broad live_now blast cannot stall the worker.
MAX_FANOUT_RECIPIENTS = 500

_INVALID_TOKEN_MARKERS = (
    "UNREGISTERED",
    "NOT_FOUND",
    "INVALID_ARGUMENT",
    "SENDER_ID_MISMATCH",
)


async def count_sent_today(session: AsyncSession, user_id: UUID, *, now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    start = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return int(
        await session.scalar(
            select(func.count())
            .select_from(NotificationDelivery)
            .where(
                NotificationDelivery.user_id == user_id,
                NotificationDelivery.status == "sent",
                NotificationDelivery.sent_at >= start,
            )
        )
        or 0
    )


async def try_claim_delivery(session: AsyncSession, user_id: UUID, event_key: str) -> bool:
    """Insert a pending delivery row. Returns False if this event was already claimed."""
    stmt = (
        pg_insert(NotificationDelivery)
        .values(user_id=user_id, event_key=event_key, status="pending", sent_at=None)
        .on_conflict_do_nothing(index_elements=["user_id", "event_key"])
        .returning(NotificationDelivery.id)
    )
    row = (await session.execute(stmt)).first()
    return row is not None


async def _mark_delivery(
    session: AsyncSession,
    user_id: UUID,
    event_key: str,
    *,
    ok: bool,
) -> None:
    row = await session.scalar(
        select(NotificationDelivery).where(
            NotificationDelivery.user_id == user_id,
            NotificationDelivery.event_key == event_key,
        )
    )
    if row is None:
        return
    row.status = "sent" if ok else "failed"
    row.sent_at = datetime.now(UTC) if ok else None


async def _pref_enabled(session: AsyncSession, user_id: UUID, field: str) -> bool:
    prefs = await session.get(NotificationPreference, user_id)
    if prefs is None:
        return True
    return bool(getattr(prefs, field, True))


def _moment_open(moment: Moment, *, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    if moment.status != "live":
        return False
    if moment.starts_at and moment.starts_at > now:
        return False
    if moment.ends_at and moment.ends_at <= now:
        return False
    return True


async def _prune_token_if_invalid(session: AsyncSession, token: str, error: str | None) -> None:
    if not error:
        return
    upper = error.upper()
    if not any(m in upper for m in _INVALID_TOKEN_MARKERS):
        return
    await session.execute(delete(PushToken).where(PushToken.token == token))


async def send_to_user(
    session: AsyncSession,
    user_id: UUID,
    *,
    title: str,
    body: str,
    event_key: str,
    data: dict[str, str] | None = None,
    pref_field: str | None = None,
    moment: Moment | None = None,
) -> int:
    """Send one logical notification to all of a user's device tokens. Returns devices sent."""
    if not fcm_configured():
        return 0

    if pref_field and not await _pref_enabled(session, user_id, pref_field):
        return 0

    moment_open = True if moment is None else _moment_open(moment)
    if moment is not None and not moment_open:
        return 0

    sent_today = await count_sent_today(session, user_id)
    if not eligible_to_send(pref_enabled=True, moment_open=moment_open, sent_today=sent_today):
        return 0

    if not await try_claim_delivery(session, user_id, event_key):
        return 0

    tokens = list(await session.scalars(select(PushToken).where(PushToken.user_id == user_id)))
    if not tokens:
        await _mark_delivery(session, user_id, event_key, ok=False)
        return 0

    ok_any = False
    sent = 0
    for row in tokens:
        result = await send_fcm_notification(
            token=row.token,
            title=title,
            body=body,
            data=data,
        )
        if result.ok:
            ok_any = True
            sent += 1
        else:
            await _prune_token_if_invalid(session, row.token, result.error)

    await _mark_delivery(session, user_id, event_key, ok=ok_any)
    return sent


async def dispatch_live_now(session: AsyncSession, moment_id: UUID) -> int:
    moment = await session.get(Moment, moment_id, options=[selectinload(Moment.options)])
    if moment is None or not _moment_open(moment):
        return 0

    interested = list(
        await session.scalars(
            select(UserInterest.user_id).where(UserInterest.category_id == moment.category_id).limit(
                MAX_FANOUT_RECIPIENTS
            )
        )
    )
    title = "MAJA"
    body = (moment.prompt or "A new moment is live").strip()
    if len(body) > 120:
        body = body[:117] + "…"
    total = 0
    for uid in interested:
        total += await send_to_user(
            session,
            uid,
            title=title,
            body=body,
            event_key=f"live_now:{moment_id}",
            data={"type": "live_now", "momentId": str(moment_id)},
            pref_field="live_now",
            moment=moment,
        )
    return total


async def dispatch_trending(session: AsyncSession, moment_id: UUID, joined_last_minute: int) -> int:
    if joined_last_minute < TRENDING_JOINS_PER_MINUTE:
        return 0
    moment = await session.get(Moment, moment_id)
    if moment is None or not _moment_open(moment):
        return 0

    interested = list(
        await session.scalars(
            select(UserInterest.user_id).where(UserInterest.category_id == moment.category_id).limit(
                MAX_FANOUT_RECIPIENTS
            )
        )
    )
    body = "This moment is heating up — jump in before it closes."
    total = 0
    for uid in interested:
        total += await send_to_user(
            session,
            uid,
            title="Trending on MAJA",
            body=body,
            event_key=f"trending:{moment_id}",
            data={"type": "trending", "momentId": str(moment_id)},
            pref_field="trending",
            moment=moment,
        )
    return total


async def _response_visible_to_friends(session: AsyncSession, user_id: UUID, moment_id: UUID) -> bool:
    profile = await session.get(Profile, user_id)
    default_vis = profile.default_visibility if profile else "public"
    vis_row = await session.scalar(
        select(ResponseVisibility).where(
            ResponseVisibility.user_id == user_id,
            ResponseVisibility.moment_id == moment_id,
        )
    )
    vis = vis_row.visibility if vis_row else default_vis
    return vis != "private"


async def dispatch_friend_activity(
    session: AsyncSession,
    moment_id: UUID,
    actor_user_id: UUID,
) -> int:
    moment = await session.get(Moment, moment_id)
    if moment is None or not _moment_open(moment):
        return 0
    if not await _response_visible_to_friends(session, actor_user_id, moment_id):
        return 0

    pairs = list(
        await session.scalars(
            select(Friendship).where(
                Friendship.status == "accepted",
                or_(Friendship.user_a == actor_user_id, Friendship.user_b == actor_user_id),
            )
        )
    )
    friend_ids: list[UUID] = []
    for f in pairs:
        friend_ids.append(f.user_b if f.user_a == actor_user_id else f.user_a)
    if not friend_ids:
        return 0

    already = set(
        await session.scalars(
            select(Response.user_id).where(
                Response.moment_id == moment_id,
                Response.user_id.in_(friend_ids),
            )
        )
    )
    actor_profile = await session.get(Profile, actor_user_id)
    name = (actor_profile.display_name if actor_profile else None) or "A friend"
    body = f"{name} just played a moment — see what they picked."
    total = 0
    for uid in friend_ids:
        if uid in already:
            continue
        total += await send_to_user(
            session,
            uid,
            title="Friend activity",
            body=body,
            event_key=f"friend_activity:{actor_user_id}:{moment_id}",
            data={
                "type": "friend_activity",
                "momentId": str(moment_id),
                "friendUserId": str(actor_user_id),
            },
            pref_field="friend_activity",
            moment=moment,
        )
    return total


async def dispatch_friend_request(
    session: AsyncSession,
    *,
    to_user_id: UUID,
    from_user_id: UUID,
    request_id: UUID,
) -> int:
    from_profile = await session.get(Profile, from_user_id)
    name = (from_profile.display_name if from_profile else None) or "Someone"
    return await send_to_user(
        session,
        to_user_id,
        title="New friend request",
        body=f"{name} wants to be friends on MAJA.",
        event_key=f"friend_request:{request_id}",
        data={
            "type": "friend_request",
            "requestId": str(request_id),
            "fromUserId": str(from_user_id),
        },
        pref_field="friend_activity",
        moment=None,
    )
