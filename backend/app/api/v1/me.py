from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, File, Response as HttpResponse, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import Actor, get_actor, require_user
from app.common.errors import AppError
from app.common.security import hash_token
from app.config import get_settings
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import (
    Category,
    Consent,
    ContentItemExposure,
    DataRequest,
    GameEvent,
    GamePlay,
    GuestInterest,
    GuestSession,
    NotificationPreference,
    Profile,
    PushToken,
    Response,
    User,
    UserInterest,
)
from app.modules.avatars.service import (
    MAX_AVATAR_BYTES,
    owns_avatar_key,
    remove_avatar,
    store_avatar,
)
from app.modules.challenges.service import list_challenges, serialize_challenge
from app.modules.feed.availability import category_available, category_row_available, moment_available, visible_interest_ids
from app.modules.feed.stock import ensure_category_stock
from app.modules.matchmaking import service as matchmaking
from app.modules.privacy.service import export_download_url
from app.modules.recap.service import weekly_recap

router = APIRouter(prefix="/me", tags=["me"])


class ProfileIn(BaseModel):
    displayName: str | None = Field(default=None, max_length=40)
    bio: str | None = Field(default=None, max_length=160)
    avatarKey: str | None = None


class PrivacyIn(BaseModel):
    defaultVisibility: str


class InterestsIn(BaseModel):
    categoryIds: list[UUID] = Field(min_length=1, max_length=20)


class PushTokenIn(BaseModel):
    platform: str
    token: str


class NotifPrefsIn(BaseModel):
    liveNow: bool | None = None
    trending: bool | None = None
    friendActivity: bool | None = None


class DataRequestIn(BaseModel):
    type: str


class ConvertIn(BaseModel):
    guestToken: str
    dateOfBirth: date | None = None


def _age_years(dob: date) -> int:
    today = date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


@router.get("")
async def get_me(session: AsyncSession = Depends(get_session), actor: Actor = Depends(require_user)) -> dict:
    user = await session.get(User, actor.user_id)
    profile = await session.get(Profile, actor.user_id)
    if profile is None:
        profile = Profile(user_id=actor.user_id)
        session.add(profile)
        await session.flush()
    return {
        "id": str(user.id),
        "displayName": profile.display_name,
        "bio": profile.bio,
        "avatarKey": profile.avatar_key,
        "defaultVisibility": profile.default_visibility,
        "ageVerified": user.age_verified,
    }


@router.get("/challenges")
async def get_my_challenges(
    status: str | None = None,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    allowed = {None, "pending", "active", "completed", "declined", "expired"}
    if status not in allowed:
        raise AppError("invalid", "Unknown challenge status filter.", 400)
    rows = await list_challenges(session, actor.user_id, status=status)
    return {
        "challenges": [
            await serialize_challenge(session, row, viewer_id=actor.user_id) for row in rows
        ]
    }


@router.get("/matches")
async def get_my_matches(
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    rows = await matchmaking.list_matches(session, actor.user_id)
    return {
        "matches": [
            await matchmaking.serialize_match(session, row, viewer_id=actor.user_id) for row in rows
        ]
    }


@router.patch("/profile")
async def patch_profile(
    body: ProfileIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    profile = await session.get(Profile, actor.user_id)
    if profile is None:
        profile = Profile(user_id=actor.user_id)
        session.add(profile)
    if body.displayName is not None:
        profile.display_name = body.displayName.strip() or "Player"
    if body.bio is not None:
        profile.bio = body.bio
    if body.avatarKey is not None:
        if body.avatarKey and not owns_avatar_key(actor.user_id, body.avatarKey):
            raise AppError("invalid", "Upload avatars with POST /v1/me/avatar.", 422)
        profile.avatar_key = body.avatarKey or None
    return {"ok": True}


@router.post("/avatar")
async def post_avatar(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    content_type = (file.content_type or "").split(";")[0].strip()
    data = await file.read(MAX_AVATAR_BYTES + 1)
    return await store_avatar(session, actor.user_id, data, content_type)


@router.delete("/avatar")
async def delete_avatar(
    session: AsyncSession = Depends(get_session), actor: Actor = Depends(require_user)
) -> dict:
    await remove_avatar(session, actor.user_id)
    return {"ok": True}


@router.patch("/privacy")
async def patch_privacy(
    body: PrivacyIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    if body.defaultVisibility not in {"public", "friends", "private"}:
        raise AppError("invalid", "Invalid visibility.", 422)
    profile = await session.get(Profile, actor.user_id)
    if profile is None:
        profile = Profile(user_id=actor.user_id)
        session.add(profile)
    profile.default_visibility = body.defaultVisibility
    return {"ok": True}


@router.get("/interests")
async def get_interests(
    response: HttpResponse,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    cats = {c.id: c for c in await session.scalars(select(Category))}
    if actor.user_id:
        ids = list(await session.scalars(select(UserInterest.category_id).where(UserInterest.user_id == actor.user_id)))
    else:
        ids = list(
            await session.scalars(
                select(GuestInterest.category_id).where(GuestInterest.guest_session_id == actor.guest_id)
            )
        )
    return {
        "categories": [
            {"id": str(i), "slug": cats[i].slug, "name": cats[i].name}
            for i in ids
            if i in cats and category_row_available(cats[i])
        ]
    }


@router.put("/interests")
async def put_interests(
    body: InterestsIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    cats = {c.id: c for c in await session.scalars(select(Category))}
    if actor.user_id:
        existing = list(await session.scalars(select(UserInterest.category_id).where(UserInterest.user_id == actor.user_id)))
    else:
        existing = list(
            await session.scalars(
                select(GuestInterest.category_id).where(GuestInterest.guest_session_id == actor.guest_id)
            )
        )
    chosen = visible_interest_ids(list(body.categoryIds), existing, cats)
    if actor.user_id:
        await session.execute(delete(UserInterest).where(UserInterest.user_id == actor.user_id))
        for cid in chosen:
            session.add(UserInterest(user_id=actor.user_id, category_id=cid))
    else:
        await session.execute(delete(GuestInterest).where(GuestInterest.guest_session_id == actor.guest_id))
        for cid in chosen:
            session.add(GuestInterest(guest_session_id=actor.guest_id, category_id=cid))
    stock_ids = [cid for cid in chosen if cid in cats and category_row_available(cats[cid])]
    await ensure_category_stock(session, stock_ids, actor.user_id)
    return {"ok": True}


@router.get("/content-stats")
async def content_stats(
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(get_actor),
) -> dict:
    """Personal trivia and category statistics from recorded answers and plays."""
    from sqlalchemy import func

    from app.infrastructure.postgres.models import Moment, MomentOption, MomentView
    from app.modules.feed.service import load_live_moments

    if actor.user_id:
        response_owner = Response.user_id == actor.user_id
        view_owner = MomentView.user_id == actor.user_id
        play_owner = GamePlay.user_id == actor.user_id
    else:
        response_owner = Response.guest_session_id == actor.guest_id
        view_owner = MomentView.guest_session_id == actor.guest_id
        play_owner = GamePlay.guest_session_id == actor.guest_id

    rows = (
        await session.execute(
            select(
                Category.slug,
                Moment.scoring_mode,
                MomentOption.is_correct,
                func.count(),
            )
            .select_from(Response)
            .join(Moment, Moment.id == Response.moment_id)
            .join(MomentOption, MomentOption.id == Response.option_id)
            .join(Category, Category.id == Moment.category_id)
            .where(response_owner)
            .group_by(Category.slug, Moment.scoring_mode, MomentOption.is_correct)
        )
    ).all()
    categories: dict[str, dict[str, int]] = {}
    trivia_answered = 0
    trivia_correct = 0
    answers = 0
    for slug, scoring, correct, count in rows:
        bucket = categories.setdefault(slug, {"answers": 0, "triviaAnswered": 0, "triviaCorrect": 0})
        bucket["answers"] += int(count)
        answers += int(count)
        if scoring == "correct_option":
            bucket["triviaAnswered"] += int(count)
            trivia_answered += int(count)
            if correct:
                bucket["triviaCorrect"] += int(count)
                trivia_correct += int(count)
    views = await session.scalar(select(func.count()).select_from(MomentView).where(view_owner))
    skips = await session.scalar(
        select(func.count()).select_from(MomentView).where(view_owner, MomentView.interaction_status == "SKIPPED")
    )
    plays = await session.scalar(select(func.count()).select_from(GamePlay).where(play_owner))

    live = [moment for moment in await load_live_moments(session) if moment_available(moment)]
    seen_ids = set(await session.scalars(select(MomentView.moment_id).where(view_owner)))
    answered_ids = set(await session.scalars(select(Response.moment_id).where(response_owner)))
    unseen = [moment for moment in live if moment.id not in seen_ids and moment.id not in answered_ids]
    return {
        "answers": answers,
        "views": int(views or 0),
        "skips": int(skips or 0),
        "gamePlays": int(plays or 0),
        "trivia": {
            "answered": trivia_answered,
            "correct": trivia_correct,
            "accuracy": round(trivia_correct / trivia_answered, 3) if trivia_answered else None,
        },
        "categories": [
            {
                "category": slug,
                **values,
                "accuracy": round(values["triviaCorrect"] / values["triviaAnswered"], 3)
                if values["triviaAnswered"]
                else None,
            }
            for slug, values in sorted(categories.items())
            if category_available(slug)
        ],
        "hasNewContent": bool(unseen),
        "unseenValidCount": len(unseen),
    }


@router.get("/recap/weekly")
async def get_recap(session: AsyncSession = Depends(get_session), actor: Actor = Depends(require_user)) -> dict:
    return await weekly_recap(session, actor.user_id)


@router.post("/push-tokens")
async def post_push(
    body: PushTokenIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    """Register or reassign an FCM device token to the signed-in user."""
    token = body.token.strip()
    if not token:
        raise AppError("invalid", "token is required.", 422)
    platform = body.platform.strip().lower() or "android"
    existing = await session.scalar(select(PushToken).where(PushToken.token == token))
    if existing is None:
        session.add(PushToken(user_id=actor.user_id, platform=platform, token=token))
    else:
        # Device handoff / account switch: always bind the token to the current user.
        existing.user_id = actor.user_id
        existing.platform = platform
    return {"ok": True}


@router.delete("/push-tokens")
async def delete_push(
    body: PushTokenIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    """Unregister a device token for the signed-in user (call on sign-out)."""
    token = body.token.strip()
    if not token:
        return {"ok": True}
    row = await session.scalar(select(PushToken).where(PushToken.token == token))
    if row is not None and row.user_id == actor.user_id:
        await session.delete(row)
    return {"ok": True}


@router.get("/notification-preferences")
async def get_notif(
    session: AsyncSession = Depends(get_session), actor: Actor = Depends(require_user)
) -> dict:
    prefs = await session.get(NotificationPreference, actor.user_id)
    if prefs is None:
        return {"liveNow": True, "trending": True, "friendActivity": True}
    return {
        "liveNow": prefs.live_now,
        "trending": prefs.trending,
        "friendActivity": prefs.friend_activity,
    }


@router.patch("/notification-preferences")
async def patch_notif(
    body: NotifPrefsIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    prefs = await session.get(NotificationPreference, actor.user_id)
    if prefs is None:
        prefs = NotificationPreference(user_id=actor.user_id)
        session.add(prefs)
    if body.liveNow is not None:
        prefs.live_now = body.liveNow
    if body.trending is not None:
        prefs.trending = body.trending
    if body.friendActivity is not None:
        prefs.friend_activity = body.friendActivity
    return {"ok": True}


@router.post("/data-requests")
async def post_data_request(
    body: DataRequestIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    if body.type not in {"export", "deletion"}:
        raise AppError("invalid", "type must be export or deletion.", 422)
    row = DataRequest(user_id=actor.user_id, type=body.type)
    session.add(row)
    await session.flush()
    from app.infrastructure.queue.outbox import enqueue

    await enqueue(session, f"data.{body.type}", {"requestId": str(row.id), "userId": str(actor.user_id)})
    return {"id": str(row.id), "status": row.status}


@router.get("/data-requests/{request_id}")
async def get_data_request(
    request_id: UUID,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    row = await session.get(DataRequest, request_id)
    if row is None or row.user_id != actor.user_id:
        raise AppError("not_found", "Request not found.", 404)
    download_url = None
    if row.type == "export" and row.status == "complete" and row.download_key:
        download_url = await export_download_url(row.download_key)
    return {
        "id": str(row.id),
        "type": row.type,
        "status": row.status,
        "downloadKey": row.download_key,
        "downloadUrl": download_url,
    }


@router.post("/consents")
async def post_consent(
    kind: str,
    granted: bool,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    session.add(Consent(user_id=actor.user_id, kind=kind, granted=granted))
    return {"ok": True}


@router.post("/convert-guest")
async def convert_guest(
    body: ConvertIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_user),
) -> dict:
    if body.dateOfBirth and _age_years(body.dateOfBirth) < 13:
        raise AppError("forbidden", "MAJA is not available under the minimum age.", 403)
    settings = get_settings()
    guest = await session.scalar(
        select(GuestSession).where(GuestSession.token_hash == hash_token(body.guestToken, settings.guest_token_secret))
    )
    if guest is None:
        raise AppError("not_found", "Guest session not found.", 404)
    guest.converted_user_id = actor.user_id
    await session.execute(
        update(Response)
        .where(Response.guest_session_id == guest.id)
        .values(user_id=actor.user_id, guest_session_id=None)
    )
    await session.execute(
        update(GamePlay)
        .where(GamePlay.guest_session_id == guest.id)
        .values(user_id=actor.user_id, guest_session_id=None)
    )
    await session.execute(
        update(GameEvent)
        .where(GameEvent.guest_session_id == guest.id)
        .values(user_id=actor.user_id, guest_session_id=None)
    )
    guest_exposures = list(
        await session.scalars(select(ContentItemExposure).where(ContentItemExposure.guest_session_id == guest.id))
    )
    for exposure in guest_exposures:
        existing = await session.scalar(
            select(ContentItemExposure).where(
                ContentItemExposure.user_id == actor.user_id,
                ContentItemExposure.content_item_id == exposure.content_item_id,
            )
        )
        if existing is None:
            exposure.user_id = actor.user_id
            exposure.guest_session_id = None
        elif exposure.exposure_status == "COMPLETED" and existing.exposure_status != "COMPLETED":
            existing.exposure_status = "COMPLETED"
            existing.completed_at = existing.completed_at or exposure.completed_at
            await session.delete(exposure)
        else:
            await session.delete(exposure)
    guest_interests = list(
        await session.scalars(select(GuestInterest.category_id).where(GuestInterest.guest_session_id == guest.id))
    )
    for cid in guest_interests:
        exists = await session.scalar(
            select(UserInterest.category_id).where(
                UserInterest.user_id == actor.user_id, UserInterest.category_id == cid
            )
        )
        if not exists:
            session.add(UserInterest(user_id=actor.user_id, category_id=cid))
    if guest_interests:
        await ensure_category_stock(session, guest_interests, actor.user_id)
    user = await session.get(User, actor.user_id)
    if body.dateOfBirth:
        user.date_of_birth = body.dateOfBirth
        user.age_verified = _age_years(body.dateOfBirth) >= 13
    if await session.get(Profile, actor.user_id) is None:
        session.add(Profile(user_id=actor.user_id))
    return {"ok": True}


@router.get("/categories")
async def list_categories(response: HttpResponse, session: AsyncSession = Depends(get_session)) -> dict:
    response.headers["Cache-Control"] = "no-store"
    rows = await session.scalars(
        select(Category).where(Category.active.is_(True)).order_by(Category.sort_order)
    )
    return {
        "categories": [
            {"id": str(c.id), "slug": c.slug, "name": c.name}
            for c in rows
            if category_available(c.slug)
        ]
    }
