import base64
import re
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.common.admin import require_admin, require_admin_editor, require_admin_manager
from app.common.auth import Actor
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import (
    AuditLog,
    Category,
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
    label: str | None = Field(default=None, validation_alias=AliasChoices("label", "text"))
    labelHi: str | None = Field(default=None, validation_alias=AliasChoices("labelHi", "label_hi"))
    imageKey: str | None = Field(default=None, validation_alias=AliasChoices("imageKey", "image_key"))
    isCorrect: bool = Field(default=False, validation_alias=AliasChoices("isCorrect", "is_correct"))
    sortOrder: int | None = None
    aliases: list[str] | None = None
    englishAlias: str | None = Field(default=None, validation_alias=AliasChoices("englishAlias", "english_alias", "answerEn"))


class MomentCreateIn(BaseModel):
    type: Literal["predict", "pulse", "reaction"]
    categoryId: UUID
    prompt: str
    promptHi: str | None = None
    contentLang: str = "en"
    options: list[str | OptionIn] = Field(min_length=2, max_length=4)
    restrictedTopic: Literal["none", "health", "tragedy", "election"] = "none"
    contentWindowId: UUID | None = None
    startsAt: datetime | None = None
    endsAt: datetime | None = None
    promptImageKey: str | None = Field(default=None, validation_alias=AliasChoices("promptImageKey", "prompt_image_key"))
    promptVideoUrl: str | None = None
    scoringMode: str = "none"
    tags: list[str] = Field(default_factory=list)
    contentFormat: str | None = None
    contentType: str | None = None
    topicId: UUID | None = None
    topicKey: str | None = None
    topicName: str | None = None
    conceptKey: str | None = None
    contentConceptId: str | None = None
    generationBatchId: UUID | None = None
    sourceReference: str | None = None
    qualityScore: float | None = None
    contentClass: str | None = None
    categorySlug: str | None = None
    briefId: str | None = None
    verificationStatus: str | None = None
    explanation: str | None = None
    qualityReviewApproved: bool = False
    evidence: list[dict] | None = None
    imageMeta: dict | None = None
    pipeline: str | None = Field(default=None, max_length=40)
    subject: str | None = Field(default=None, max_length=160)

    def option_payload(self) -> list[dict | str]:
        return [option.model_dump(exclude_none=True) if isinstance(option, OptionIn) else option for option in self.options]


class TransitionIn(BaseModel):
    status: str


class ApproveIn(BaseModel):
    decision: Literal["approve", "reject"] = "approve"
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
    import httpx

    if key.startswith("feed/"):
        from app.modules.content.media import sniff_image_type

        if sniff_image_type(data) != content_type:
            raise AppError("invalid", "Image bytes do not match the declared content type.", 422)
    try:
        storage = get_object_storage()
        url = await storage.put_bytes("moment-media", key, data, content_type)
    except StorageValidationError as exc:
        raise AppError("invalid", str(exc), 422) from exc
    except (RuntimeError, httpx.HTTPError) as exc:
        raise AppError("storage_unavailable", str(exc), 503) from exc
    return {"key": key, "url": url}


@router.post("/media", dependencies=[Depends(require_admin_editor)])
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


@router.post("/media/upload", dependencies=[Depends(require_admin_editor)])
async def post_media_multipart(
    _: Actor = Depends(require_admin),
    file: UploadFile = File(...),
    key: str | None = Form(default=None),
) -> dict[str, str]:
    content_type = (file.content_type or "").split(";")[0].strip() or "application/octet-stream"
    data = await file.read()
    object_key = _normalize_media_key(key, content_type)
    return await _store_moment_media(key=object_key, data=data, content_type=content_type)


def _moment_filters(
    stmt,
    *,
    status: str | None,
    category: str | None,
    language: str | None,
    q: str | None,
):
    if status:
        stmt = stmt.where(Moment.status == status)
    if language:
        stmt = stmt.where(Moment.content_lang == language)
    if category:
        stmt = stmt.where(Category.slug == category)
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(Moment.prompt.ilike(needle), Moment.prompt_hi.ilike(needle)))
    return stmt


@router.get("/moments/history")
async def moment_history(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
    status: str | None = None,
    category: str | None = None,
    language: str | None = None,
) -> dict:
    """Lightweight publication history for duplicate detection and refresh planning."""
    stmt = (
        select(
            Moment.id,
            Moment.status,
            Moment.prompt,
            Moment.ends_at,
            Moment.content_lang,
            Moment.content_concept_id,
            Moment.topic_id,
            Category.slug,
            Moment.generation_batch_id,
        )
        .outerjoin(Category, Category.id == Moment.category_id)
        .order_by(Moment.created_at.desc())
    )
    stmt = _moment_filters(stmt, status=status, category=category, language=language, q=None)
    found = list(await session.execute(stmt))
    return {
        "moments": [
            {
                "id": str(moment_id),
                "status": row_status,
                "prompt": prompt,
                "endsAt": ends_at.isoformat() if ends_at else None,
                "contentLang": content_lang,
                "contentConceptId": concept_id,
                "topicId": str(topic_id) if topic_id else None,
                "categorySlug": slug,
                "generationBatchId": str(batch_id) if batch_id else None,
            }
            for moment_id, row_status, prompt, ends_at, content_lang, concept_id, topic_id, slug, batch_id in found
        ],
        "count": len(found),
    }


def _serialize_admin_moment(moment: Moment, tags: list[Any]) -> dict[str, Any]:
    return {
        "id": str(moment.id),
        "type": moment.type,
        "status": moment.status,
        "categorySlug": moment.category.slug if moment.category else None,
        "prompt": moment.prompt,
        "promptImageUrl": media_url(moment.prompt_image_key),
        "sourceReference": getattr(moment, "source_reference", None),
        "scoringMode": moment.scoring_mode,
        "tags": tags,
        "restrictedTopic": moment.restricted_topic,
        "startsAt": moment.starts_at.isoformat() if moment.starts_at else None,
        "endsAt": moment.ends_at.isoformat() if moment.ends_at else None,
        "contentLang": moment.content_lang,
        "contentConceptId": moment.content_concept_id,
        "topicId": str(moment.topic_id) if moment.topic_id else None,
        "contentClass": moment.content_class,
        "contentFormat": getattr(moment, "content_format", None),
        "contentType": getattr(moment, "content_type", None),
        "qualityScore": getattr(moment, "quality_score", None),
        "qualityDetails": getattr(moment, "quality_details", None),
        "generationBatchId": str(moment.generation_batch_id) if moment.generation_batch_id else None,
        "createdAt": moment.created_at.isoformat() if moment.created_at else None,
        "options": [
            {
                "label": option.label,
                "imageUrl": media_url(option.image_key),
                "isCorrect": option.is_correct,
            }
            for option in sorted(moment.options, key=lambda item: item.sort_order)
        ],
    }


@router.get("/moments")
async def list_moments(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int | None = Query(default=None, ge=0),
    status: str | None = None,
    category: str | None = None,
    language: str | None = None,
    q: str | None = None,
) -> dict:
    """Legacy clients omit paging and still receive the complete moment list.

    Updated CMS clients pass limit/offset and receive a bounded page.
    """
    filters = dict(status=status, category=category, language=language, q=q)
    paged = any(value is not None for value in (limit, offset, status, category, language, q))
    stmt = _moment_filters(
        select(Moment)
        .outerjoin(Category, Category.id == Moment.category_id)
        .options(selectinload(Moment.options), selectinload(Moment.category))
        .order_by(Moment.created_at.desc()),
        **filters,
    )
    if not paged:
        rows = list(await session.scalars(stmt))
        tag_map = await tags_for_moments(session, [m.id for m in rows])
        return {"moments": [_serialize_admin_moment(moment, tag_map.get(moment.id, [])) for moment in rows]}

    page_limit = 50 if limit is None else limit
    page_offset = 0 if offset is None else offset
    count_stmt = _moment_filters(
        select(func.count(Moment.id)).outerjoin(Category, Category.id == Moment.category_id),
        **filters,
    )
    total = int(await session.scalar(count_stmt) or 0)
    rows = list(await session.scalars(stmt.offset(page_offset).limit(page_limit)))
    tag_map = await tags_for_moments(session, [m.id for m in rows])
    next_offset = page_offset + len(rows)
    return {
        "moments": [_serialize_admin_moment(moment, tag_map.get(moment.id, [])) for moment in rows],
        "total": total,
        "limit": page_limit,
        "offset": page_offset,
        "nextOffset": next_offset if next_offset < total else None,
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


@router.post("/moments", dependencies=[Depends(require_admin_editor)])
async def post_moment(
    body: MomentCreateIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    from app.modules.content.media import normalize_media_key
    from app.modules.content.publication import prepare_publication

    try:
        body.promptImageKey = normalize_media_key(body.promptImageKey)
        for option in body.options:
            if isinstance(option, OptionIn) and option.imageKey is not None:
                option.imageKey = normalize_media_key(option.imageKey)
    except ValueError as exc:
        raise AppError("invalid", str(exc), 422) from exc
    metadata = await prepare_publication(session, body)
    media_problems = metadata.get("media_problems") or []
    if media_problems:
        # An untrusted optional image is dropped; the card itself is kept.
        stored = (metadata.get("quality_details") or {}).get("media") or {}
        if not stored.get("prompt"):
            body.promptImageKey = None
        kept = stored.get("options") or {}
        for index, option in enumerate(body.options):
            if isinstance(option, OptionIn) and str(option.sortOrder if option.sortOrder is not None else index) not in kept:
                option.imageKey = None
    m = await create_moment(
        session,
        actor_id=actor.user_id,
        moment_type=body.type,
        category_id=body.categoryId,
        prompt=body.prompt,
        options=body.option_payload(),
        restricted_topic=body.restrictedTopic,
        content_window_id=body.contentWindowId,
        starts_at=body.startsAt,
        ends_at=body.endsAt,
        prompt_image_key=body.promptImageKey,
        prompt_video_url=body.promptVideoUrl,
        scoring_mode=body.scoringMode,
        tag_slugs=body.tags,
        prompt_hi=body.promptHi,
        content_lang=body.contentLang,
        content_format=body.contentFormat,
        content_type=body.contentType,
    )
    from app.modules.content.topics import attach_moment_metadata

    await attach_moment_metadata(
        session,
        m,
        topic_id=metadata["topic_id"],
        concept=metadata["concept"],
        batch_id=body.generationBatchId,
        source_reference=body.sourceReference,
        quality_score=metadata["quality"],
        content_class=metadata["content_class"],
        quality_details=metadata.get("quality_details"),
    )
    result: dict[str, Any] = {"id": str(m.id), "status": m.status}
    if body.pipeline:
        details = metadata.get("quality_details") or {}
        result["verification"] = details.get("verification")
        result["media"] = details.get("media")
        result["mediaProblems"] = media_problems
        result["qualityScore"] = metadata["quality"]
    return result


@router.post("/moments/{moment_id}/transition", dependencies=[Depends(require_admin_editor)])
async def post_transition(
    moment_id: UUID,
    body: TransitionIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    m = await transition_moment(session, moment_id, body.status, actor.user_id)
    return {"id": str(m.id), "status": m.status}


@router.post("/moments/{moment_id}/approvals", dependencies=[Depends(require_admin_editor)])
async def post_approval(
    moment_id: UUID,
    body: ApproveIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    if actor.user_id is None or (body.approverId is not None and body.approverId != actor.user_id):
        raise AppError("forbidden", "Approvals require the approver's own signed-in admin account.", 403)
    await approve_moment(session, moment_id, actor.user_id, body.decision)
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


@router.post("/windows", dependencies=[Depends(require_admin_editor)])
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
    # Also return the stored status and verification outcome of every item.
    reportOutcomes: bool = False


class ContentPackIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    types: list[str] = Field(min_length=1, max_length=10)
    categories: list[str] = Field(default_factory=list, max_length=50)
    locale: str | None = None
    maxItems: int = Field(default=500, ge=1, le=5000)
    status: str = Field(default="enabled", pattern="^(enabled|disabled)$")


@router.post("/content/items", dependencies=[Depends(require_admin_manager)])
async def upsert_content_items(
    body: ContentItemsIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    """Validated upsert (same pipeline for editorial, imported and generated content)."""
    items, errors = validate_items(body.items)
    from app.modules.content.quality import evaluate_game_item

    accepted = []
    for item in items:
        quality_issues = evaluate_game_item(item)
        if quality_issues and item.get("status", "approved") == "approved":
            errors.append(f"{item['id']}: {', '.join(quality_issues)}")
            continue
        accepted.append(item)
    items = accepted
    if errors and not body.partial:
        raise AppError("invalid_content", f"{len(errors)} invalid item(s): " + "; ".join(errors[:5]), 422)
    outcomes: list[dict] | None = [] if body.reportOutcomes else None
    count = await (upsert_items(session, items, outcomes=outcomes) if outcomes is not None else upsert_items(session, items))
    session.add(AuditLog(actor_id=actor.user_id, action="content.upsert", resource="content_items", resource_id=str(count)))
    return {"upserted": count, "rejected": errors, **({"outcomes": outcomes} if outcomes is not None else {})}


@router.put("/content/packs/{pack_id}", dependencies=[Depends(require_admin_manager)])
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


class TopicIn(BaseModel):
    category: str
    name: str = Field(min_length=1, max_length=300)
    sourceType: str = "rss"
    sourceReference: str | None = None
    sourcePublishedAt: datetime | None = None
    eventEndsAt: datetime | None = None
    contentClass: str | None = None
    topicKey: str | None = None


class TopicBatchIn(BaseModel):
    topics: list[TopicIn] = Field(default_factory=list, max_length=500)


class ReverifyIn(BaseModel):
    sourceStillSupports: bool = True
    eventEndsAt: datetime | None = None


class GenerationRunIn(BaseModel):
    candidates: int = 0
    status: str | None = None
    published: int = 0
    rejected: int = 0
    notes: str | None = None
    modelCalls: int | None = None
    estimatedCostUsd: float | None = Field(default=None, ge=0, le=100)
    metrics: dict | None = None


class RejectionIn(BaseModel):
    generationBatchId: UUID | None = None
    category: str | None = None
    language: str | None = None
    prompt: str | None = None
    stage: str
    reason: str
    qualityScore: float | None = None
    details: dict | None = None
    payload: dict | None = None
    reviewStatus: str | None = None


def _topic_payload(topic: Any) -> dict:
    return {
        "id": str(topic.id),
        "topicKey": topic.topic_key,
        "name": topic.topic_name,
        "category": topic.category,
        "sourceType": topic.source_type,
        "sourceReference": topic.source_reference,
        "sourcePublishedAt": topic.source_published_at.isoformat() if topic.source_published_at else None,
        "discoveredAt": topic.discovered_at.isoformat() if topic.discovered_at else None,
        "status": topic.topic_status,
        "contentClass": topic.content_class,
        "expiresAt": topic.expires_at.isoformat() if topic.expires_at else None,
    }


@router.post("/content/topics", dependencies=[Depends(require_admin_manager)])
async def post_topics(
    body: TopicBatchIn,
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from app.modules.content.topics import acquire_publication_lock, expire_due_topics, upsert_topic

    await acquire_publication_lock(session)
    saved = []
    for item in body.topics:
        topic = await upsert_topic(
            session,
            category=item.category,
            name=item.name,
            source_type=item.sourceType,
            source_reference=item.sourceReference,
            source_published_at=item.sourcePublishedAt,
            event_ends_at=item.eventEndsAt,
            content_class=item.contentClass,
            key=item.topicKey,
        )
        saved.append(_topic_payload(topic))
    expired = await expire_due_topics(session)
    return {"topics": saved, "expired": expired}


@router.get("/content/topics")
async def list_topics(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from app.infrastructure.postgres.models import ContentTopic

    rows = list(await session.scalars(select(ContentTopic).order_by(ContentTopic.updated_at.desc()).limit(1000)))
    return {"topics": [_topic_payload(topic) for topic in rows]}


@router.post("/content/topics/{topic_id}/invalidate", dependencies=[Depends(require_admin_manager)])
async def invalidate_topic_route(
    topic_id: UUID,
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from app.modules.content.topics import invalidate_stored_topic

    topic = await invalidate_stored_topic(session, topic_id)
    if topic is None:
        raise AppError("not_found", "Topic not found.", 404)
    return _topic_payload(topic)


@router.post("/content/topics/{topic_id}/reverify", dependencies=[Depends(require_admin_manager)])
async def reverify_topic_route(
    topic_id: UUID,
    body: ReverifyIn,
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from app.infrastructure.postgres.models import ContentTopic
    from app.modules.content.lifecycle import reverify_expiry
    from app.modules.content.topics import stored_policy

    topic = await session.get(ContentTopic, topic_id)
    if topic is None:
        raise AppError("not_found", "Topic not found.", 404)
    now = datetime.now(UTC)
    status, expiry = reverify_expiry(
        topic.category,
        now=now,
        source_still_supports=body.sourceStillSupports,
        current_expires_at=topic.expires_at,
        status=topic.topic_status,
        event_ends_at=body.eventEndsAt,
        policy=await stored_policy(session, topic.category),
    )
    topic.topic_status = status
    topic.expires_at = expiry
    if body.sourceStillSupports and status == "ACTIVE":
        topic.last_verified_at = now
    topic.updated_at = now
    await session.flush()
    return _topic_payload(topic)


@router.post("/content/generation-runs", dependencies=[Depends(require_admin_manager)])
async def post_generation_run(
    body: GenerationRunIn,
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from app.modules.content.topics import start_generation_run

    run = await start_generation_run(session, candidates=body.candidates)
    return {"id": str(run.id), "status": run.status}


@router.post("/content/generation-runs/{run_id}/finish", dependencies=[Depends(require_admin_manager)])
async def finish_generation_run_route(
    run_id: UUID,
    body: GenerationRunIn,
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from app.infrastructure.postgres.models import GenerationRun
    from app.modules.content.topics import finish_generation_run

    run = await session.get(GenerationRun, run_id)
    if run is None:
        raise AppError("not_found", "Generation run not found.", 404)
    status = body.status or "published"
    if status not in {"running", "published", "failed", "partial"}:
        raise AppError("invalid", "Unknown generation status.", 422)
    notes = body.notes
    if body.metrics is not None:
        from app.modules.content.grounded_plan import encode_notes

        notes = encode_notes(notes or "", body.metrics)[:8000]
    await finish_generation_run(
        session,
        run,
        status=status,
        published=body.published,
        rejected=body.rejected,
        notes=notes,
    )
    if body.estimatedCostUsd is not None:
        run.estimated_cost_usd = body.estimatedCostUsd
    if body.modelCalls is not None:
        run.model_calls = body.modelCalls
    counted = (body.metrics or {}).get("counts")
    # Mini-game runs record the measured count, including a measured zero.
    measured = str(run.category or "").startswith("game:") and isinstance(counted, dict) and "generated" in counted
    if body.candidates or measured:
        run.candidates = body.candidates
    return {"id": str(run.id), "status": run.status}


@router.post("/content/rejections", dependencies=[Depends(require_admin_manager)])
async def post_rejection(
    body: RejectionIn,
    _: Actor = Depends(require_admin),
) -> dict:
    from app.modules.content.topics import record_rejection

    await record_rejection(
        None,
        run_id=body.generationBatchId,
        category=body.category,
        language=body.language,
        prompt=body.prompt,
        stage=body.stage,
        reason=body.reason,
        quality_score=body.qualityScore,
        details=body.details,
        payload=body.payload,
        review_status=body.reviewStatus,
    )
    return {"ok": True}


@router.get("/content/rejections")
async def list_rejections(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
    category: str | None = None,
    language: str | None = None,
    limit: int = Query(default=400, ge=1, le=1000),
) -> dict:
    """Recent generation rejections, including stored candidate payloads when present."""
    from app.infrastructure.postgres.models import GenerationRejection

    stmt = select(GenerationRejection).order_by(GenerationRejection.created_at.desc()).limit(limit)
    if category:
        stmt = stmt.where(GenerationRejection.category == category)
    if language:
        stmt = stmt.where(GenerationRejection.language == language)
    rows = list((await session.scalars(stmt)).all())
    return {
        "rejections": [
            {
                "id": str(row.id),
                "category": row.category,
                "language": row.language,
                "prompt": row.prompt,
                "stage": row.stage,
                "reason": row.reason,
                "qualityScore": row.quality_score,
                "details": row.details,
                "payload": row.payload,
                "reviewStatus": row.review_status,
                "createdAt": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
        "count": len(rows),
    }


class GenerationPoolIn(BaseModel):
    category: str
    language: Literal["en", "hi"]


class GenerationPlanIn(BaseModel):
    maxCalls: int | None = Field(default=None, ge=0, le=60)
    pools: list[GenerationPoolIn] | None = None
    ignoreCooldown: bool = False
    trigger: Literal["manual", "scheduled"] = "manual"
    pipeline: Literal["grounded-v2"] | None = None
    rotate: bool = True


@router.post("/content/generation-plan", dependencies=[Depends(require_admin_manager)])
async def post_generation_plan(
    body: GenerationPlanIn,
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    """Claim the category and language jobs whose shared inventory needs generation."""
    from app.modules.content.inventory import claim_generation_plan

    pools = [pool.model_dump() for pool in body.pools] if body.pools is not None else None
    from app.modules.runtime_config.store import refresh_runtime_config

    active = (await refresh_runtime_config(session))["generationBudget"]["pipeline"]
    requested = body.pipeline or "legacy"
    if requested != active:
        raise AppError("pipeline_mismatch", f"Requested generation pipeline {requested} but {active} is active.", 409)
    if body.pipeline:
        from app.modules.content.grounded_plan import claim_grounded_plan

        return await claim_grounded_plan(
            session, max_calls=body.maxCalls, pools=pools, ignore_cooldown=body.ignoreCooldown, trigger=body.trigger,
            rotate=body.rotate,
        )
    if body.maxCalls is not None and body.maxCalls > 12:
        raise AppError("invalid", "maxCalls cannot exceed 12 for the legacy planner.", 422)
    return await claim_generation_plan(
        session,
        max_calls=body.maxCalls,
        pools=pools,
        ignore_cooldown=body.ignoreCooldown,
        trigger=body.trigger,
    )


@router.get("/content/inventory")
async def get_content_inventory(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from app.modules.content.inventory import inventory_report

    return await inventory_report(session)


@router.get("/content/generation-categories")
async def get_generation_categories(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    """Internal generation catalogue. Public DISABLED_CATEGORIES do not hide these rows."""
    from app.modules.content.demand import CATEGORIES
    from app.modules.feed.availability import disabled_category_slugs

    hidden = disabled_category_slugs()
    rows = await session.scalars(
        select(Category).where(Category.active.is_(True), Category.slug.in_(CATEGORIES)).order_by(Category.sort_order)
    )
    from app.modules.runtime_config.store import (
        current_config,
        current_meta,
        refresh_runtime_config,
    )

    rows = list(rows)
    try:
        await refresh_runtime_config(session)
    except Exception as exc:  # noqa: BLE001 — the catalogue stays available on cached settings
        if not current_meta()["cached"]:
            raise AppError("unavailable", "Runtime configuration could not be loaded.", 503) from exc
    return {
        "categoryCount": len(rows),
        "categories": [
            {
                "id": str(row.id),
                "slug": row.slug,
                "name": row.name,
                "publiclyHidden": row.slug in hidden,
            }
            for row in rows
        ],
        "pipeline": current_config()["generationBudget"]["pipeline"],
    }


@router.get("/content/pipeline-context")
async def get_pipeline_context(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    """Subjects, images and recoverable drafts the grounded pipeline needs before generating."""
    from app.modules.content.feed_health import pipeline_context

    return await pipeline_context(session)


@router.get("/content/feed-health")
async def get_feed_health(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
    checkImages: bool = False,
) -> dict:
    from app.modules.content.feed_health import feed_health_report

    return await feed_health_report(session, check_images=checkImages)


@router.get("/content/game-inventory")
async def get_game_inventory(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from app.modules.content.game_inventory import game_inventory_report

    return await game_inventory_report(session)


@router.post("/content/game-replenishment-plan", dependencies=[Depends(require_admin_manager)])
async def post_game_replenishment_plan(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    """Claim mini-game generation jobs whose approved playable inventory is below minimum."""
    from app.modules.content.game_inventory import game_inventory_report
    from app.modules.content.game_replenish import claim_game_replenishment

    report = await game_inventory_report(session)
    return await claim_game_replenishment(session, report)


@router.get("/content/monitoring")
async def content_monitoring(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from sqlalchemy import func

    from app.infrastructure.postgres.models import (
        ContentItemExposure,
        ContentTopic,
        GenerationRejection,
        GenerationRun,
        MomentView,
    )

    topic_rows = await session.execute(
        select(ContentTopic.topic_status, func.count()).group_by(ContentTopic.topic_status)
    )
    run_rows = await session.execute(
        select(GenerationRun.status, func.count()).group_by(GenerationRun.status)
    )
    rejection_rows = await session.execute(
        select(GenerationRejection.stage, func.count()).group_by(GenerationRejection.stage)
    )
    impressions = await session.scalar(select(func.coalesce(func.sum(MomentView.impression_count), 0)))
    repeated = await session.scalar(
        select(func.count()).select_from(MomentView).where(MomentView.impression_count > 1)
    )
    served = await session.scalar(
        select(func.count()).select_from(Moment).where(Moment.status == "live")
    )
    game_exposures = await session.scalar(select(func.count()).select_from(ContentItemExposure))
    result = {
        "topicsByStatus": {status: count for status, count in topic_rows},
        "generationRunsByStatus": {status: count for status, count in run_rows},
        "rejectionsByStage": {stage: count for stage, count in rejection_rows},
        "liveMoments": int(served or 0),
        "impressions": int(impressions or 0),
        "repeatedImpressions": int(repeated or 0),
        "gameExposures": int(game_exposures or 0),
    }
    try:
        from app.modules.content.inventory import inventory_report

        result["inventory"] = await inventory_report(session)
    except Exception as exc:  # noqa: BLE001 — monitoring remains available if inventory columns are absent
        await session.rollback()
        result["inventory"] = {"unavailable": str(exc)[:200]}
    try:
        from app.modules.content.quality_monitoring import quality_report

        result["quality"] = await quality_report(session)
    except Exception as exc:  # noqa: BLE001 — monitoring remains available if quality columns are absent
        await session.rollback()
        result["quality"] = {"unavailable": str(exc)[:200]}
    return result


@router.get("/content/quality-review")
async def quality_review_queue(
    session: AsyncSession = Depends(get_session),
    _: Actor = Depends(require_admin),
) -> dict:
    from app.modules.content.quality_monitoring import quality_report

    report = await quality_report(session)
    return {"queue": report["humanReviewQueue"], "count": report["humanReviewQueueCount"]}


class QualityReviewDecisionIn(BaseModel):
    decision: str = "approve"


@router.post("/content/quality-review/{rejection_id}", dependencies=[Depends(require_admin_editor)])
async def decide_quality_review(
    rejection_id: UUID,
    body: QualityReviewDecisionIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
) -> dict:
    from app.infrastructure.postgres.models import GenerationRejection

    row = await session.get(GenerationRejection, rejection_id, with_for_update=True)
    if row is None or row.stage != "human-review":
        raise AppError("not_found", "Review item not found.", 404)
    if row.review_status != "pending":
        raise AppError("invalid", "This review item has already been decided.", 409)
    if body.decision == "reject":
        row.review_status = "rejected"
        await session.flush()
        return {"id": str(row.id), "reviewStatus": row.review_status}
    if body.decision != "approve":
        raise AppError("invalid", "Decision must be approve or reject.", 422)
    if not row.payload:
        raise AppError("invalid", "Review item has no stored candidate.", 422)
    payload = dict(row.payload)
    payload["qualityReviewApproved"] = True
    candidate = MomentCreateIn.model_validate(payload)
    created = await post_moment(candidate, session, actor)
    row.review_status = "approved"
    await session.flush()
    return {"id": str(row.id), "reviewStatus": row.review_status, "momentId": created["id"]}


@router.patch("/games/{game_key}", dependencies=[Depends(require_admin_manager)])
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


@router.post("/push/test", dependencies=[Depends(require_admin_manager)])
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
