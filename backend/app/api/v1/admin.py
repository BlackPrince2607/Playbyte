import base64
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.common.admin import require_admin
from app.common.auth import Actor
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import (
    AuditLog,
    ContentTag,
    ContentWindow,
    MiniGame,
    Moment,
    NotificationDelivery,
    PushToken,
    Report,
)
from app.infrastructure.storage.objects import get_object_storage
from app.infrastructure.storage.validation import StorageValidationError
from app.modules.cms.service import approve_moment, create_moment, transition_moment
from app.modules.content.service import upsert_items, upsert_pack
from app.modules.content.validation import validate_items
from app.modules.feed.insights import moment_performance, summarize_for_agent
from app.modules.feed.service import media_url, tags_for_moments
from app.modules.notifications.fcm import fcm_configured, send_fcm_notification

router = APIRouter(prefix="/admin", tags=["admin"])

_EXT_BY_TYPE = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
}
_SAFE_KEY_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9/_\-.]{0,512}$")


class OptionIn(BaseModel):
    label: str | None = None
    labelHi: str | None = None
    imageKey: str | None = None
    isCorrect: bool = False


class MomentCreateIn(BaseModel):
    type: str
    categoryId: UUID
    prompt: str
    promptHi: str | None = None
    contentLang: str = "en"
    options: list[Any]
    restrictedTopic: str = "none"
    contentWindowId: UUID | None = None
    startsAt: datetime | None = None
    endsAt: datetime | None = None
    promptImageKey: str | None = None
    scoringMode: str = "none"
    tags: list[str] = Field(default_factory=list)
    contentFormat: str | None = None
    contentType: str | None = None


class TransitionIn(BaseModel):
    status: str


class ApproveIn(BaseModel):
    decision: str = "approve"
    approverId: UUID | None = None


class WindowIn(BaseModel):
    slug: str
    title: str
    categoryId: UUID | None = None
    startsAt: datetime
    endsAt: datetime
    priority: int = 0
    status: str = "draft"


class GameToggleIn(BaseModel):
    status: str


class MediaUploadIn(BaseModel):
    """JSON upload alternative to multipart (useful for scripts / CI)."""

    contentType: str
    base64: str
    key: str | None = None


def _normalize_media_key(key: str | None, content_type: str) -> str:
    if key:
        cleaned = key.lstrip("/")
        if not _SAFE_KEY_RE.match(cleaned) or ".." in cleaned:
            raise AppError("invalid", "Invalid object key.", 422)
        return cleaned
    ext = _EXT_BY_TYPE.get(content_type, "bin")
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    return f"prompts/{stamp}/{uuid4().hex}.{ext}"


async def _store_moment_media(*, key: str, data: bytes, content_type: str) -> dict[str, str]:
    storage = get_object_storage()
    try:
        url = await storage.put_bytes("moment-media", key, data, content_type)
    except StorageValidationError as exc:
        raise AppError("invalid", str(exc), 422) from exc
    except RuntimeError as exc:
        raise AppError("storage_unavailable", str(exc), 503) from exc
    return {"key": key, "url": url}


@router.post("/media")
async def post_media_json(
    body: MediaUploadIn,
    _: Actor = Depends(require_admin),
) -> dict[str, str]:
    try:
        data = base64.b64decode(body.base64, validate=True)
    except Exception as exc:
        raise AppError("invalid", "Invalid base64 payload.", 422) from exc
    key = _normalize_media_key(body.key, body.contentType)
    return await _store_moment_media(key=key, data=data, content_type=body.contentType)


@router.post("/media/upload")
async def post_media_multipart(
    _: Actor = Depends(require_admin),
    file: UploadFile = File(...),
    key: str | None = Form(default=None),
) -> dict[str, str]:
    content_type = (file.content_type or "").split(";")[0].strip() or "application/octet-stream"
    data = await file.read()
    object_key = _normalize_media_key(key, content_type)
    return await _store_moment_media(key=object_key, data=data, content_type=content_type)


@router.get("/moments")
async def list_moments(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    rows = list(
        await session.scalars(
            select(Moment)
            .options(selectinload(Moment.options), selectinload(Moment.category))
            .order_by(Moment.created_at.desc())
        )
    )
    tag_map = await tags_for_moments(session, [m.id for m in rows])
    return {
        "moments": [
            {
                "id": str(m.id),
                "type": m.type,
                "status": m.status,
                "categorySlug": m.category.slug if m.category else None,
                "prompt": m.prompt,
                "promptImageUrl": media_url(m.prompt_image_key),
                "scoringMode": m.scoring_mode,
                "tags": tag_map.get(m.id, []),
                "restrictedTopic": m.restricted_topic,
                "startsAt": m.starts_at.isoformat() if m.starts_at else None,
                "endsAt": m.ends_at.isoformat() if m.ends_at else None,
                "options": [
                    {
                        "label": o.label,
                        "imageUrl": media_url(o.image_key),
                        "isCorrect": o.is_correct,
                    }
                    for o in sorted(m.options, key=lambda x: x.sort_order)
                ],
            }
            for m in rows
        ]
    }


@router.get("/moments/insights")
async def get_moment_insights(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
    limit: int = 200,
) -> dict:
    """Engagement rollup for the refresh agent: what Indian viewers answered, liked, and shared."""
    capped = max(1, min(limit, 500))
    rows = await moment_performance(session, limit=capped)
    by_category = {
        slug: summarize_for_agent(rows, slug)
        for slug in sorted({r["categorySlug"] for r in rows if r.get("categorySlug")})
    }
    return {"moments": rows, "byCategory": by_category, "count": len(rows)}


@router.post("/moments")
async def post_moment(
    body: MomentCreateIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    m = await create_moment(
        session,
        actor_id=actor.user_id,
        moment_type=body.type,
        category_id=body.categoryId,
        prompt=body.prompt,
        options=body.options,
        restricted_topic=body.restrictedTopic,
        content_window_id=body.contentWindowId,
        starts_at=body.startsAt,
        ends_at=body.endsAt,
        prompt_image_key=body.promptImageKey,
        scoring_mode=body.scoringMode,
        tag_slugs=body.tags,
        prompt_hi=body.promptHi,
        content_lang=body.contentLang,
        content_format=body.contentFormat,
        content_type=body.contentType,
    )
    return {"id": str(m.id), "status": m.status}


@router.post("/moments/{moment_id}/transition")
async def post_transition(
    moment_id: UUID,
    body: TransitionIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    m = await transition_moment(session, moment_id, body.status, actor.user_id)
    return {"id": str(m.id), "status": m.status}


@router.post("/moments/{moment_id}/approvals")
async def post_approval(
    moment_id: UUID,
    body: ApproveIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    approver = body.approverId or actor.user_id
    await approve_moment(session, moment_id, approver, body.decision)
    return {"ok": True}


@router.get("/windows")
async def list_windows(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    rows = await session.scalars(select(ContentWindow).order_by(ContentWindow.starts_at.desc()))
    return {
        "windows": [
            {
                "id": str(w.id),
                "slug": w.slug,
                "title": w.title,
                "startsAt": w.starts_at.isoformat(),
                "endsAt": w.ends_at.isoformat(),
                "status": w.status,
                "priority": w.priority,
            }
            for w in rows
        ]
    }


@router.post("/windows")
async def post_window(
    body: WindowIn,
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    w = ContentWindow(
        slug=body.slug,
        title=body.title,
        category_id=body.categoryId,
        starts_at=body.startsAt,
        ends_at=body.endsAt,
        priority=body.priority,
        status=body.status,
    )
    session.add(w)
    await session.flush()
    return {"id": str(w.id)}


@router.get("/reports")
async def list_reports(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    rows = await session.scalars(select(Report).order_by(Report.created_at.desc()).limit(100))
    return {
        "reports": [
            {
                "id": str(r.id),
                "targetType": r.target_type,
                "targetId": r.target_id,
                "reason": r.reason,
                "status": r.status,
            }
            for r in rows
        ]
    }


@router.get("/tags")
async def list_tags(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    rows = await session.scalars(select(ContentTag).order_by(ContentTag.sort_order))
    return {"tags": [{"id": str(t.id), "slug": t.slug, "name": t.name} for t in rows]}


class ContentItemsIn(BaseModel):
    items: list[Any] = Field(min_length=1, max_length=1000)
    # Reject the whole batch on any invalid item (default) or skip bad items.
    partial: bool = False


class ContentPackIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    types: list[str] = Field(min_length=1, max_length=10)
    categories: list[str] = Field(default_factory=list, max_length=50)
    locale: str | None = None
    maxItems: int = Field(default=500, ge=1, le=5000)
    status: str = Field(default="enabled", pattern="^(enabled|disabled)$")


@router.post("/content/items")
async def upsert_content_items(
    body: ContentItemsIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    """Validated upsert (same pipeline for editorial, imported and generated content)."""
    items, errors = validate_items(body.items)
    if errors and not body.partial:
        raise AppError("invalid_content", f"{len(errors)} invalid item(s): " + "; ".join(errors[:5]), 422)
    count = await upsert_items(session, items)
    session.add(AuditLog(actor_id=actor.user_id, action="content.upsert", resource="content_items", resource_id=str(count)))
    return {"upserted": count, "rejected": errors}


@router.put("/content/packs/{pack_id}")
async def put_content_pack(
    pack_id: str,
    body: ContentPackIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    if not re.match(r"^[a-z0-9][a-z0-9_.-]{0,79}$", pack_id):
        raise AppError("invalid_pack", "Invalid pack id.", 422)
    await upsert_pack(session, pack_id, body.title, body.types, body.categories, body.locale, body.maxItems, body.status)
    session.add(AuditLog(actor_id=actor.user_id, action="content.pack", resource="content_packs", resource_id=pack_id))
    return {"ok": True}


@router.patch("/games/{game_key}")
async def patch_game(
    game_key: str,
    body: GameToggleIn,
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    g = await session.get(MiniGame, game_key)
    if g:
        g.status = body.status
    return {"ok": True}


class PushTestIn(BaseModel):
    title: str = "MAJA"
    body: str = "Test notification"
    userId: UUID | None = None
    token: str | None = None
    data: dict[str, str] | None = None


@router.post("/push/test")
async def push_test(
    body: PushTestIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    """Smoke-test native FCM delivery to a device token or a user's stored tokens."""
    if not fcm_configured():
        raise AppError("fcm_not_configured", "FCM_PROJECT_ID / FCM_SERVICE_ACCOUNT_JSON not set.", 503)

    tokens: list[str] = []
    if body.token:
        tokens = [body.token.strip()]
    elif body.userId:
        rows = (
            await session.scalars(select(PushToken).where(PushToken.user_id == body.userId))
        ).all()
        tokens = [r.token for r in rows]
    else:
        raise AppError("invalid_request", "Provide token or userId.", 422)

    if not tokens:
        raise AppError("not_found", "No push tokens found.", 404)

    from uuid import uuid4

    results = []
    for token in tokens:
        result = await send_fcm_notification(
            token=token,
            title=body.title,
            body=body.body,
            data=body.data,
        )
        if (
            not result.ok
            and result.error
            and any(m in result.error.upper() for m in ("UNREGISTERED", "NOT_FOUND", "INVALID_ARGUMENT"))
        ):
            stale = await session.scalar(select(PushToken).where(PushToken.token == token))
            if stale is not None:
                await session.delete(stale)
        results.append(
            {
                "ok": result.ok,
                "messageName": result.message_name,
                "error": result.error,
                "statusCode": result.status_code,
            }
        )

    sent = sum(1 for r in results if r["ok"])
    if body.userId is not None:
        session.add(
            NotificationDelivery(
                user_id=body.userId,
                event_key=f"admin.push_test:{uuid4()}",
                status="sent" if sent else "failed",
                sent_at=datetime.now(UTC) if sent else None,
            )
        )

    session.add(
        AuditLog(
            actor_id=actor.user_id,
            action="push.test",
            resource="push_tokens",
            resource_id=str(body.userId or "token"),
        )
    )
    return {"sent": sent, "results": results}
