"""Admin endpoints for the internal editorial CMS.

Every route requires an admin identity checked on the server. Mutations also check
the role stored in admin_users. Reads use the existing content tables.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.admin import OptionIn
from app.common.admin import ADMIN_ROLES, EDIT_ROLES, admin_role, require_admin
from app.common.auth import Actor
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import (
    Category,
    ContentItem,
    ContentTopic,
    GenerationRejection,
    Moment,
    MomentOption,
    Profile,
    Response,
)
from app.modules.cms import analytics
from app.modules.cms import editorial as ed
from app.modules.content.demand import CATEGORIES, LANGUAGES

router = APIRouter(prefix="/admin/cms", tags=["admin-cms"])

@dataclass
class CmsAdmin:
    user_id: UUID | None
    label: str
    role: str

    @property
    def can_edit(self) -> bool:
        return self.role in EDIT_ROLES

    @property
    def can_administer(self) -> bool:
        return self.role in ADMIN_ROLES


async def cms_admin(
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
    role: str = Depends(admin_role),
) -> CmsAdmin:
    if actor.user_id is None:
        # Automation credential accepted by require_admin.
        return CmsAdmin(user_id=None, label="automation-key", role="admin")
    profile = await session.get(Profile, actor.user_id)
    label = profile.display_name if profile and profile.display_name else str(actor.user_id)
    return CmsAdmin(user_id=actor.user_id, label=label, role=role)


def require_editor(admin: CmsAdmin) -> None:
    if not admin.can_edit:
        raise AppError("forbidden", "Your admin role can view the CMS but cannot change content.", 403)


def require_manager(admin: CmsAdmin) -> None:
    if not admin.can_administer:
        raise AppError("forbidden", "This action requires the admin role.", 403)


async def audit(
    session: AsyncSession,
    admin: CmsAdmin,
    *,
    action: str,
    resource: str,
    resource_id: str | None,
    previous: Any = None,
    new: Any = None,
    reason: str | None = None,
) -> None:
    await ed.write_audit(
        session,
        actor_id=admin.user_id,
        actor_label=admin.label,
        actor_role=admin.role,
        action=action,
        resource=resource,
        resource_id=resource_id,
        previous_value=previous,
        new_value=new,
        reason=reason,
    )


def _filters(
    start: str | None, end: str | None, category: str | None, language: str | None, days: int
) -> tuple[datetime, datetime, str | None, str | None]:
    begin, finish = ed.period_bounds(start, end, default_days=days)
    return begin, finish, ed.check_category(category), ed.check_language(language)


@router.get("/session")
async def cms_session(admin: CmsAdmin = Depends(cms_admin)) -> dict:
    return {
        "userId": str(admin.user_id) if admin.user_id else None,
        "label": admin.label,
        "role": admin.role,
        "permissions": {
            "view": True,
            "edit": admin.can_edit,
            "administer": admin.can_administer,
        },
        "categories": list(CATEGORIES),
        "languages": list(LANGUAGES),
    }


@router.get("/overview")
async def cms_overview(
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
    start: str | None = Query(default=None, alias="from"),
    end: str | None = Query(default=None, alias="to"),
    category: str | None = None,
    language: str | None = None,
) -> dict:
    begin, finish, category, language = _filters(start, end, category, language, 7)
    return await analytics.overview(session, start=begin, end=finish, category=category, language=language)


@router.get("/quality")
async def cms_quality(
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
    start: str | None = Query(default=None, alias="from"),
    end: str | None = Query(default=None, alias="to"),
    category: str | None = None,
    language: str | None = None,
) -> dict:
    begin, finish, category, language = _filters(start, end, category, language, 30)
    return await analytics.quality_analytics(session, start=begin, end=finish, category=category, language=language)


# ---------------------------------------------------------------------------
# Review workspace
# ---------------------------------------------------------------------------


async def _review_rows(session: AsyncSession) -> list[dict[str, Any]]:
    return [
        row
        for row in await ed.load_rejections(session)
        if row.get("stage") == "human-review"
    ]


async def _close_duplicate_reviews(session: AsyncSession, row: GenerationRejection, status: str) -> int:
    """Close other open holds of the same prompt so a decision is not left half-applied."""
    closed = 0
    prompt = str(row.prompt or "").strip().lower()
    language = row.language or "en"
    for item in await _review_rows(session):
        if str(item.get("id")) == str(row.id):
            continue
        if (item.get("review_status") or "pending") not in ed.OPEN_REVIEW_STATUSES:
            continue
        if item.get("category") != row.category or (item.get("language") or "en") != language:
            continue
        if str(item.get("prompt") or "").strip().lower() != prompt:
            continue
        sibling_id = item.get("id")
        sibling = await session.get(GenerationRejection, sibling_id if isinstance(sibling_id, UUID) else UUID(str(sibling_id)))
        if sibling is None:
            continue
        sibling.review_status = status
        closed += 1
    return closed


async def _topic_map(session: AsyncSession) -> dict[str, dict[str, Any]]:
    return {str(row["id"]): row for row in await ed.load_topics(session)}


@router.get("/review")
async def review_queue(
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
    q: str | None = None,
    category: str | None = None,
    language: str | None = None,
    status: str = "open",
    content_format: str | None = Query(default=None, alias="format"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    category = ed.check_category(category)
    language = ed.check_language(language)
    topics = await _topic_map(session)
    items = [ed.serialize_review(row, topics) for row in await _review_rows(session)]
    counts = ed.count_by([item["reviewStatus"] for item in items])
    if status == "open":
        items = [item for item in items if item["reviewStatus"] in ed.OPEN_REVIEW_STATUSES]
    elif status != "all":
        items = [item for item in items if item["reviewStatus"] == status]
    items = [item for item in items if ed.matches_filters(category, language, item["category"], item["language"])]
    if content_format:
        items = [item for item in items if (item["format"] or "") == content_format]
    if q:
        needle = q.strip().lower()
        items = [
            item
            for item in items
            if needle in (item["prompt"] or "").lower()
            or needle in (item["topicName"] or "").lower()
            or needle in " ".join(str(option.get("label") or "") for option in item["options"]).lower()
            or needle == item["id"].lower()
        ]
    collapsed: list[dict] = []
    seen: dict[tuple[str | None, str, str], dict] = {}
    for item in items:
        key = (item.get("category"), str(item.get("language") or "en"), str(item.get("prompt") or "").strip().lower())
        existing = seen.get(key)
        if existing is not None:
            existing["duplicateCount"] = int(existing.get("duplicateCount") or 1) + 1
            existing.setdefault("duplicateIds", [existing["id"]]).append(item["id"])
            continue
        item = {**item, "duplicateCount": 1, "duplicateIds": [item["id"]]}
        seen[key] = item
        collapsed.append(item)
    return {"items": collapsed[offset : offset + limit], "total": len(collapsed), "countsByStatus": counts}


@router.get("/review/{rejection_id}")
async def review_detail(
    rejection_id: UUID,
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
) -> dict:
    row = await session.get(GenerationRejection, rejection_id)
    if row is None or row.stage != "human-review":
        raise AppError("not_found", "Review item not found.", 404)
    raw = {column.name: getattr(row, column.name) for column in GenerationRejection.__table__.columns}
    item = ed.serialize_review(raw, await _topic_map(session))
    if item["topicId"] is None and item["payload"].get("sourceReference"):
        topic = await session.scalar(
            select(ContentTopic)
            .where(ContentTopic.source_reference == item["payload"]["sourceReference"])
            .order_by(ContentTopic.updated_at.desc())
            .limit(1)
        )
        if topic is not None:
            item["topicName"] = topic.topic_name
            item["topicStatus"] = topic.topic_status
            item["topicId"] = str(topic.id)
            if topic.source_reference and topic.source_reference not in item["sourceReferences"]:
                item["sourceReferences"].append(topic.source_reference)
    history, available = await ed.optional_rows(
        session,
        """
        SELECT id, actor_label, actor_role, action, previous_value, new_value, reason, created_at
        FROM editorial_audit_log
        WHERE resource = 'review' AND resource_id = :id
        ORDER BY created_at DESC
        """,
        {"id": str(rejection_id)},
    )
    item["history"] = [{**entry, "id": str(entry["id"]), "created_at": ed.iso(entry["created_at"])} for entry in history]
    item["auditAvailable"] = available
    requests, _ = await ed.optional_rows(
        session,
        """
        SELECT id, kind, status, reason, created_at, finished_at
        FROM generation_requests
        WHERE review_id = :id
        ORDER BY created_at DESC
        """,
        {"id": rejection_id},
    )
    item["regenerationRequests"] = [
        {**entry, "id": str(entry["id"]), "created_at": ed.iso(entry["created_at"]), "finished_at": ed.iso(entry["finished_at"])}
        for entry in requests
    ]
    return item


class ReviewActionIn(BaseModel):
    action: str = Field(pattern="^(approve|reject|edit_resubmit|request_regeneration|flag_factual)$")
    reason: str | None = Field(default=None, max_length=1000)
    payload: dict[str, Any] | None = None


EDITABLE_PAYLOAD_FIELDS = {
    "prompt",
    "promptHi",
    "options",
    "contentFormat",
    "contentType",
    "contentLang",
    "sourceReference",
    "explanation",
    "verificationStatus",
    "tags",
    "scoringMode",
    "promptImageKey",
    "promptVideoUrl",
    "topicName",
    "contentClass",
    "type",
}


async def _publish_candidate(session: AsyncSession, payload: dict[str, Any], actor: Actor, *, human_approved: bool) -> dict:
    from app.api.v1.admin import MomentCreateIn, post_moment

    body = dict(payload)
    body["qualityReviewApproved"] = human_approved
    try:
        candidate = MomentCreateIn.model_validate(body)
    except ValidationError as exc:
        fields = ", ".join(sorted({".".join(map(str, error["loc"])) for error in exc.errors()}))
        raise AppError("invalid", f"Candidate has invalid fields: {fields}.", 422) from exc
    return await post_moment(candidate, session, actor)


@router.post("/review/{rejection_id}/actions")
async def review_action(
    rejection_id: UUID,
    body: ReviewActionIn,
    session: AsyncSession = Depends(get_session),
    actor: Actor = Depends(require_admin),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    require_editor(admin)
    row = await session.get(GenerationRejection, rejection_id, with_for_update=True)
    if row is None or row.stage != "human-review":
        raise AppError("not_found", "Review item not found.", 404)
    current = row.review_status or "pending"
    if current not in ed.OPEN_REVIEW_STATUSES:
        raise AppError("invalid", "This review item has already been decided.", 409)
    reason = (body.reason or "").strip() or None
    previous = {"reviewStatus": current, "payload": row.payload}
    result: dict[str, Any] = {"id": str(row.id), "action": body.action}

    if body.action == "approve":
        if not row.payload:
            raise AppError("invalid", "Review item has no stored candidate.", 422)
        # Existing publication validation. Mandatory quality failures still reject the candidate.
        created = await _publish_candidate(session, dict(row.payload), actor, human_approved=True)
        row.review_status = "approved"
        result["momentId"] = created["id"]
        result["momentStatus"] = created["status"]
        new = {"reviewStatus": "approved", "momentId": created["id"], "momentStatus": created["status"]}
        result["closedDuplicates"] = await _close_duplicate_reviews(session, row, "rejected")

    elif body.action == "reject":
        if not reason:
            raise AppError("invalid", "A rejection reason is required.", 422)
        row.review_status = "rejected"
        new = {"reviewStatus": "rejected"}
        result["closedDuplicates"] = await _close_duplicate_reviews(session, row, "rejected")

    elif body.action == "flag_factual":
        if not reason:
            raise AppError("invalid", "Describe the factual concern.", 422)
        row.review_status = "factual_investigation"
        new = {"reviewStatus": "factual_investigation"}

    elif body.action == "request_regeneration":
        if not reason:
            raise AppError("invalid", "Explain what the regenerated candidate should fix.", 422)
        try:
          async with session.begin_nested():
            created_request = await ed.execute_cms(
                session,
                """
                INSERT INTO generation_requests
                  (kind, status, category, language, review_id, requested_by, requested_by_label, reason, details)
                VALUES
                  ('regeneration', 'queued', :category, :language, :review_id, :requested_by, :label, :reason,
                   CAST(:details AS jsonb))
                RETURNING id
                """,
                {
                    "category": row.category,
                    "language": row.language,
                    "review_id": row.id,
                    "requested_by": admin.user_id,
                    "label": admin.label,
                    "reason": reason,
                    "details": ed.json_param({"prompt": row.prompt, "generationBatchId": str(row.generation_run_id) if row.generation_run_id else None}),
                },
            )
        except IntegrityError as exc:
            raise AppError("duplicate_job", "A regeneration request for this candidate is already queued.", 409) from exc
        row.review_status = "regeneration_requested"
        result["requestId"] = str(created_request[0]["id"])
        new = {"reviewStatus": "regeneration_requested", "requestId": result["requestId"]}

    else:
        if not row.payload:
            raise AppError("invalid", "Review item has no stored candidate.", 422)
        if not body.payload:
            raise AppError("invalid", "Provide the edited candidate.", 422)
        unknown = set(body.payload) - EDITABLE_PAYLOAD_FIELDS
        if unknown:
            raise AppError("invalid", f"These fields cannot be edited: {', '.join(sorted(unknown))}.", 422)
        edited = {**dict(row.payload), **body.payload}
        edited.pop("qualityReviewApproved", None)
        try:
            created = await _publish_candidate(session, edited, actor, human_approved=False)
        except AppError as exc:
            if exc.code == "quality_review":
                row.review_status = "resubmitted"
                row.payload = edited
                await session.flush()
                await audit(
                    session,
                    admin,
                    action="review.edit_resubmit",
                    resource="review",
                    resource_id=str(row.id),
                    previous=previous,
                    new={"reviewStatus": "resubmitted", "payload": edited, "outcome": "held-for-review"},
                    reason=reason,
                )
                return {
                    **result,
                    "reviewStatus": "resubmitted",
                    "outcome": "held-for-review",
                    "message": "The edited candidate was sent back to human review as a new queue item.",
                }
            if exc.code in {"rejected_candidate", "topic_inactive", "quiz_only"}:
                await audit(
                    session,
                    admin,
                    action="review.edit_resubmit_rejected",
                    resource="review",
                    resource_id=str(row.id),
                    previous=previous,
                    new={"payload": edited, "outcome": "rejected", "message": exc.message},
                    reason=reason,
                )
                await session.commit()
            raise
        row.review_status = "approved"
        result["momentId"] = created["id"]
        result["momentStatus"] = created["status"]
        result["outcome"] = "published"
        new = {"reviewStatus": "approved", "payload": edited, "momentId": created["id"], "outcome": "published"}

    await session.flush()
    await audit(
        session,
        admin,
        action=f"review.{body.action}",
        resource="review",
        resource_id=str(row.id),
        previous=previous,
        new=new,
        reason=reason,
    )
    result["reviewStatus"] = row.review_status
    return result


# ---------------------------------------------------------------------------
# Content library
# ---------------------------------------------------------------------------


async def _library_entries(session: AsyncSession) -> list[dict[str, Any]]:
    now = ed.utcnow()
    moments = await ed.load_moments(session)
    ids = [row["id"] for row in moments]
    options = await ed.load_options(session, ids)
    tags = await ed.load_tags(session, ids)
    engagement = await ed.engagement_by_moment(session)
    entries = [
        ed.serialize_moment(
            row,
            options=options.get(str(row["id"]), []),
            tags=tags.get(str(row["id"]), []),
            now=now,
            engagement=engagement.get(str(row["id"])),
        )
        for row in moments
    ]
    for row in await ed.load_items(session):
        entries.append(ed.serialize_item(row, now))
    retired_item_ids = [entry["id"] for entry in entries if entry["kind"] == "item" and entry["status"] == "retired"]
    if retired_item_ids:
        actions, _ = await ed.optional_rows(
            session,
            """
            SELECT DISTINCT ON (resource_id) resource_id, action
            FROM editorial_audit_log
            WHERE resource = 'item' AND resource_id = ANY(:ids)
              AND action IN ('item.archive', 'item.invalidate')
            ORDER BY resource_id, created_at DESC, id DESC
            """,
            {"ids": retired_item_ids},
        )
        invalidated = {row["resource_id"] for row in actions if row["action"] == "item.invalidate"}
        for entry in entries:
            if entry["kind"] == "item" and entry["status"] == "retired" and entry["id"] in invalidated:
                entry["libraryStatus"] = "invalidated"
                entry["editorialStatus"] = "invalidated"
    from app.modules.content.freshness import annotate_library

    return annotate_library(entries, now=now)


@router.get("/library")
async def library(
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
    q: str | None = None,
    category: str | None = None,
    language: str | None = None,
    status: str | None = None,
    kind: str | None = Query(default=None, pattern="^(moment|item)$"),
    start: str | None = Query(default=None, alias="from"),
    end: str | None = Query(default=None, alias="to"),
    min_quality: float | None = Query(default=None, alias="minQuality", ge=0, le=100),
    max_quality: float | None = Query(default=None, alias="maxQuality", ge=0, le=100),
    lifecycle: str | None = Query(
        default=None,
        pattern="^(new-concept|reused-concept|evergreen|stale|expired|needs-verification|high-repetition|low-engagement)(,(new-concept|reused-concept|evergreen|stale|expired|needs-verification|high-repetition|low-engagement))*$",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    category = ed.check_category(category)
    language = ed.check_language(language)
    begin = ed.parse_bound(start)
    finish = ed.parse_bound(end, end=True)
    entries = await _library_entries(session)
    counts = ed.count_by([entry["libraryStatus"] for entry in entries])
    lifecycle_counts = ed.count_by(
        [flag for entry in entries for flag in (entry.get("lifecycle") or {}).get("flags", [])]
    )
    if lifecycle:
        wanted = [flag for flag in lifecycle.split(",") if flag]
        entries = [
            entry
            for entry in entries
            if all(flag in (entry.get("lifecycle") or {}).get("flags", []) for flag in wanted)
        ]
    if kind:
        entries = [entry for entry in entries if entry["kind"] == kind]
    if status and status != "all":
        entries = [entry for entry in entries if entry["libraryStatus"] == status]
    entries = [entry for entry in entries if ed.matches_filters(category, language, entry["category"], entry["language"])]
    if begin:
        entries = [entry for entry in entries if entry["createdAt"] and ed.aware(datetime.fromisoformat(entry["createdAt"])) >= begin]
    if finish:
        entries = [entry for entry in entries if entry["createdAt"] and ed.aware(datetime.fromisoformat(entry["createdAt"])) < finish]
    if min_quality is not None or max_quality is not None:
        def quality_ok(entry: dict[str, Any]) -> bool:
            score = ed.quality_on_100(entry.get("qualityScore"))
            if score is None:
                return False
            if min_quality is not None and score < min_quality:
                return False
            return not (max_quality is not None and score > max_quality)

        entries = [entry for entry in entries if quality_ok(entry)]
    if q:
        needle = q.strip().lower()
        entries = [
            entry
            for entry in entries
            if needle in (entry.get("prompt") or "").lower()
            or needle == str(entry["id"]).lower()
            or needle in (entry.get("topicName") or "").lower()
            or needle in " ".join(str(option.get("label") or "") for option in entry.get("options") or []).lower()
        ]
    entries.sort(key=lambda entry: entry.get("createdAt") or "", reverse=True)
    page = []
    for entry in entries[offset : offset + limit]:
        summary = {key: value for key, value in entry.items() if key not in {"qualityDetails", "attributes", "facts"}}
        summary["qualityScore100"] = ed.quality_on_100(entry.get("qualityScore"))
        page.append(summary)
    return {
        "items": page,
        "total": len(entries),
        "countsByStatus": counts,
        "countsByLifecycle": lifecycle_counts,
    }


@router.get("/lifecycle/repeated-concepts")
async def repeated_concepts(
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
    scope: str = Query(default="live", pattern="^(live|all)$"),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict:
    """Repeated concepts and older content reintroduced as new records. Read-only."""
    entries = await _library_entries(session)
    moments = [entry for entry in entries if entry["kind"] == "moment"]
    items = [entry for entry in entries if entry["kind"] == "item"]
    live = [entry for entry in moments if entry.get("status") == "live"]
    selected = live if scope == "live" else moments

    def lifecycle(entry: dict[str, Any]) -> dict[str, Any]:
        return entry.get("lifecycle") or {}

    repeated = [entry for entry in selected if lifecycle(entry).get("concept") == "reused"]
    recommendations = ed.count_by([lifecycle(entry).get("recommendation") or "manual-review" for entry in live])
    item_recommendations = ed.count_by([lifecycle(entry).get("recommendation") or "manual-review" for entry in items])

    def summary(entry: dict[str, Any]) -> dict[str, Any]:
        info = lifecycle(entry)
        return {
            "kind": entry["kind"],
            "id": entry["id"],
            "prompt": entry.get("prompt"),
            "category": entry.get("category"),
            "language": entry.get("language"),
            "contentType": entry.get("contentType") or entry.get("format"),
            "status": entry.get("libraryStatus"),
            "createdAt": entry.get("createdAt"),
            "conceptFirstSeenAt": info.get("conceptFirstSeenAt"),
            "earlierRecordId": info.get("earlierRecordId"),
            "conceptCopies": info.get("conceptCopies"),
            "contentClass": info.get("contentClass"),
            "reuseEligible": info.get("reuseEligible"),
            "reuseRejectionReason": info.get("reuseRejectionReason"),
            "missingTopicMetadata": info.get("missingTopicMetadata"),
            "recommendation": info.get("recommendation"),
        }

    return {
        "scope": scope,
        "liveCards": len(live),
        "liveCardsReusingEarlierConcept": sum(1 for entry in live if lifecycle(entry).get("concept") == "reused"),
        "liveCardsMissingTopic": sum(1 for entry in live if not entry.get("topicId")),
        "liveCardsMissingConceptId": sum(1 for entry in live if not entry.get("conceptId")),
        "liveCardsMissingQuality": sum(1 for entry in live if entry.get("qualityScore") is None),
        "liveRecommendations": recommendations,
        "approvedGameItems": len(items),
        "gameItemsReusingEarlierConcept": sum(1 for entry in items if lifecycle(entry).get("concept") == "reused"),
        "gameItemRecommendations": item_recommendations,
        "repeated": [summary(entry) for entry in repeated[:limit]],
        "repeatedTotal": len(repeated),
        "note": "Recommendations are for editorial review. This report does not archive, invalidate or delete content.",
    }


async def _library_entry(session: AsyncSession, kind: str, content_id: str) -> dict[str, Any]:
    entries = await _library_entries(session)
    for entry in entries:
        if entry["kind"] == kind and entry["id"] == content_id:
            return entry
    raise AppError("not_found", "Content not found.", 404)


@router.get("/library/{kind}/{content_id}")
async def library_detail(
    kind: str,
    content_id: str,
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
) -> dict:
    if kind not in {"moment", "item"}:
        raise AppError("not_found", "Content not found.", 404)
    entry = await _library_entry(session, kind, content_id)
    entry["qualityScore100"] = ed.quality_on_100(entry.get("qualityScore"))
    history, available = await ed.optional_rows(
        session,
        """
        SELECT id, actor_id, actor_label, actor_role, action, previous_value, new_value, reason, created_at
        FROM editorial_audit_log
        WHERE resource = :resource AND resource_id = :id
        ORDER BY created_at DESC
        """,
        {"resource": kind, "id": content_id},
    )
    legacy = []
    if kind == "moment":
        legacy = await ed.rows(
            session,
            """
            SELECT id, actor_id, action, resource, resource_id, created_at
            FROM audit_logs
            WHERE resource = 'moment' AND resource_id = :id
            ORDER BY created_at DESC
            LIMIT 100
            """,
            {"id": content_id},
        )
    entry["history"] = [
        {
            "id": str(row["id"]),
            "actor": row["actor_label"],
            "actorRole": row["actor_role"],
            "action": row["action"],
            "previousValue": row["previous_value"],
            "newValue": row["new_value"],
            "reason": row["reason"],
            "createdAt": ed.iso(row["created_at"]),
            "source": "editorial",
        }
        for row in history
    ] + [
        {
            "id": str(row["id"]),
            "actor": str(row["actor_id"]) if row["actor_id"] else "system",
            "action": row["action"],
            "createdAt": ed.iso(row["created_at"]),
            "source": "audit_logs",
        }
        for row in legacy
    ]
    entry["history"].sort(key=lambda row: row["createdAt"] or "", reverse=True)
    entry["auditAvailable"] = available
    return entry


class LibraryEditIn(BaseModel):
    prompt: str | None = Field(default=None, min_length=1, max_length=1000)
    promptHi: str | None = Field(default=None, max_length=1000)
    options: list[OptionIn] | None = Field(default=None, min_length=2, max_length=4)
    sourceReference: str | None = Field(default=None, max_length=1000)
    promptImageKey: str | None = Field(default=None, max_length=600)
    endsAt: datetime | None = None
    attributes: dict[str, Any] | None = None
    answer: str | None = Field(default=None, max_length=500)
    reason: str = Field(min_length=3, max_length=1000)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)
    confirm: bool = False


def _moment_snapshot(moment: Moment, options: list[MomentOption]) -> dict[str, Any]:
    return {
        "prompt": moment.prompt,
        "promptHi": moment.prompt_hi,
        "status": moment.status,
        "sourceReference": moment.source_reference,
        "promptImageKey": getattr(moment, "prompt_image_key", None),
        "endsAt": ed.iso(moment.ends_at),
        "qualityScore": moment.quality_score,
        "options": [
            {"label": option.label, "labelHi": option.label_hi, "isCorrect": option.is_correct, "imageKey": option.image_key}
            for option in sorted(options, key=lambda item: item.sort_order)
        ],
    }


async def _moment_with_options(session: AsyncSession, content_id: str) -> tuple[Moment, list[MomentOption]]:
    try:
        moment_id = UUID(content_id)
    except ValueError as exc:
        raise AppError("not_found", "Content not found.", 404) from exc
    moment = await session.get(Moment, moment_id, with_for_update=True)
    if moment is None:
        raise AppError("not_found", "Content not found.", 404)
    options = list(await session.scalars(
        select(MomentOption).where(MomentOption.moment_id == moment.id).order_by(MomentOption.sort_order, MomentOption.id)
    ))
    return moment, options


async def _evaluate_moment_edit(session: AsyncSession, moment: Moment, prompt: str, options: list[dict[str, Any]], tags: list[str], source: str | None) -> dict[str, Any]:
    from app.modules.content.duplicates import (
        PublishedPrompt,
        duplicate_reason,
        factual_source_issue,
        shared_concept,
    )
    from app.modules.content.quality import Candidate, evaluate_candidate

    category = await session.get(Category, moment.category_id)
    slug = category.slug if category else ""
    history_rows = list(
        await session.scalars(
            select(Moment).where(Moment.id != moment.id).order_by(Moment.created_at.desc()).limit(3000)
        )
    )
    history = [
        PublishedPrompt(
            prompt=row.prompt,
            language=row.content_lang or "en",
            concept_id=row.content_concept_id,
            topic_id=str(row.topic_id) if row.topic_id else None,
            status=row.status,
        )
        for row in history_rows
    ]
    topic_expired = False
    if moment.topic_id:
        topic = await session.get(ContentTopic, moment.topic_id)
        if topic is not None:
            from app.modules.content.lifecycle import topic_can_produce_cards

            topic_expired = not topic_can_produce_cards(topic.topic_status, topic.expires_at)
    evaluation = evaluate_candidate(
        Candidate(
            prompt=prompt,
            options=[{"label": str(option.get("label") or ""), "isCorrect": bool(option.get("isCorrect"))} for option in options],
            category=slug,
            language=moment.content_lang or "en",
            content_format=moment.content_format,
            scoring_mode=moment.scoring_mode,
            tags=tags,
            content_class=moment.content_class,
            source_reference=source,
            concept_id=moment.content_concept_id or shared_concept(None, prompt),
            verification_status=(moment.quality_details or {}).get("verificationStatus") if isinstance(moment.quality_details, dict) else None,
            topic_expired=topic_expired,
            history=history,
        )
    )
    details = evaluation.to_dict()
    if evaluation.outcome == "rejected":
        reason = evaluation.rejection_reasons[0] if evaluation.rejection_reasons else "quality-below-threshold"
        raise AppError("rejected_candidate", f"Edit rejected by quality checks: {reason}.", 422)
    factual = moment.scoring_mode == "correct_option" or bool(set(tags) & {"quiz", "trivia"})
    source_issue = factual_source_issue(is_factual=factual, content_class=moment.content_class, source_reference=source)
    if source_issue:
        raise AppError("rejected_candidate", f"Edit rejected by quality checks: {source_issue}.", 422)
    duplicate = duplicate_reason(
        prompt=prompt,
        language=moment.content_lang or "en",
        concept=moment.content_concept_id,
        topic_id=str(moment.topic_id) if moment.topic_id else None,
        history=[row for row in history if row.status == "live"],
    )
    if duplicate:
        raise AppError("rejected_candidate", f"Edit rejected by quality checks: {duplicate}.", 422)
    return details


@router.patch("/library/{kind}/{content_id}")
async def edit_library_content(
    kind: str,
    content_id: str,
    body: LibraryEditIn,
    session: AsyncSession = Depends(get_session),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    require_editor(admin)
    if kind == "moment":
        from app.modules.content.topics import acquire_publication_lock

        await acquire_publication_lock(session)
        moment, options = await _moment_with_options(session, content_id)
        previous = _moment_snapshot(moment, options)
        tags = (await ed.load_tags(session, [moment.id])).get(str(moment.id), [])
        prompt = body.prompt if body.prompt is not None else moment.prompt
        source = body.sourceReference if "sourceReference" in body.model_fields_set else moment.source_reference
        option_payload = (
            [option.model_dump() for option in body.options]
            if body.options is not None
            else [{"label": option.label, "labelHi": option.label_hi, "isCorrect": option.is_correct, "imageKey": option.image_key} for option in sorted(options, key=lambda item: item.sort_order)]
        )
        from app.modules.content.media import normalize_media_key

        try:
            if body.options is not None:
                for index, (given, data) in enumerate(zip(body.options, option_payload)):
                    if "imageKey" not in given.model_fields_set and index < len(options):
                        data["imageKey"] = options[index].image_key
                    else:
                        data["imageKey"] = normalize_media_key(data.get("imageKey"))
            if "promptImageKey" in body.model_fields_set:
                moment.prompt_image_key = normalize_media_key(body.promptImageKey)
        except ValueError as exc:
            raise AppError("invalid", str(exc), 422) from exc
        if not option_payload or any(not str(option.get("label") or "").strip() and not option.get("imageKey") for option in option_payload):
            raise AppError("invalid", "Each option needs text or an image.", 422)
        is_quiz = moment.scoring_mode == "correct_option" or bool(set(tags) & {"quiz", "trivia"})
        if is_quiz and (len(option_payload) != 4 or sum(bool(option.get("isCorrect")) for option in option_payload) != 1):
            raise AppError("invalid", "Quiz content needs four options and exactly one correct answer.", 422)
        if not is_quiz and (
            (moment.type in {"predict", "reaction"} and len(option_payload) != 2)
            or (moment.type == "pulse" and not 2 <= len(option_payload) <= 4)
        ):
            raise AppError("invalid", "Option count does not match the card type.", 422)
        if body.options is not None:
            changed_structure = len(options) != len(option_payload) or (
                is_quiz and any(option.is_correct != bool(data.get("isCorrect"))
                                for option, data in zip(options, option_payload))
            )
            if changed_structure and (
                moment.status in {"live", "closed", "retired"}
                or await session.scalar(select(Response.id).where(Response.moment_id == moment.id).limit(1)) is not None
            ):
                raise AppError("invalid", "Option count and correct answers cannot change after publication.", 409)
        details = await _evaluate_moment_edit(session, moment, prompt, option_payload, tags, source)
        from app.modules.content.verification import (
            publication_block,
            stored_retrieved_evidence,
            verify_moment,
        )

        previous_details = moment.quality_details if isinstance(moment.quality_details, dict) else {}
        stored_evidence = stored_retrieved_evidence(previous_details)
        content_changed = prompt != moment.prompt or [str(o.label or "") for o in options] != [
            str(o.get("label") or "").strip() for o in option_payload
        ]
        if stored_evidence and content_changed:
            # The stored English gloss describes the old wording only.
            stored_evidence = [
                {k: v for k, v in e.items() if k not in {"question", "distractors"}} if isinstance(e, dict) and e.get("grounding") else e
                for e in stored_evidence
            ]
        verification = verify_moment(
            prompt,
            option_payload,
            scoring_mode=moment.scoring_mode,
            content_format=moment.content_format,
            tags=list(tags),
            evidence=stored_evidence,
        )
        if moment.status in {"live", "scheduled", "ready"} and publication_block(verification):
            raise AppError(
                "rejected_candidate",
                f"Edit rejected: published content must pass verification ({publication_block(verification)}).",
                422,
            )
        details = {**details, "verification": verification.to_dict(), "verificationStatus": verification.status}
        moment.prompt = prompt
        if body.promptHi is not None:
            moment.prompt_hi = body.promptHi.strip() or None
        moment.source_reference = source
        if "endsAt" in body.model_fields_set:
            from app.modules.content.lifecycle import aware, cap_card_expiry

            topic = await session.get(ContentTopic, moment.topic_id) if moment.topic_id else None
            moment.ends_at = cap_card_expiry(body.endsAt, topic.expires_at if topic else None)
            if moment.starts_at and moment.ends_at and moment.ends_at <= aware(moment.starts_at):
                raise AppError("invalid", "The end time must be after the start time.", 422)
        if body.options is not None:
            for option in options[len(option_payload):]:
                await session.delete(option)
            next_sort = max((option.sort_order for option in options), default=-1) + 1
            for index, data in enumerate(option_payload):
                option = options[index] if index < len(options) else MomentOption(moment_id=moment.id, sort_order=next_sort)
                option.label = str(data.get("label") or "").strip() or None
                option.label_hi = str(data.get("labelHi")).strip() if data.get("labelHi") else None
                option.image_key = data.get("imageKey")
                option.is_correct = is_quiz and bool(data.get("isCorrect"))
                if index >= len(options):
                    session.add(option)
                    next_sort += 1
        old_details = moment.quality_details if isinstance(moment.quality_details, dict) else {}
        moment.quality_details = {**old_details, **details}
        moment.quality_score = round(float(details["overallScore"]) / 100, 3)
        moment.updated_at = datetime.now(UTC)
        await session.flush()
        refreshed = list(await session.scalars(select(MomentOption).where(MomentOption.moment_id == moment.id)))
        new = _moment_snapshot(moment, refreshed)
    elif kind == "item":
        item = await session.get(ContentItem, content_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Content not found.", 404)
        previous = {"attributes": item.attributes, "answer": item.answer, "status": item.status, "expiresAt": ed.iso(item.expires_at)}
        attributes = dict(item.attributes or {})
        if body.attributes is not None:
            attributes.update(body.attributes)
        if body.prompt is not None:
            attributes["prompt"] = body.prompt
        candidate = {
            "id": item.id,
            "type": item.type,
            "locale": item.locale,
            "categories": list(item.categories or []),
            "attributes": attributes,
            "answer": body.answer if body.answer is not None else item.answer,
            "source": item.source,
            "status": item.status,
        }
        from app.modules.content.quality import evaluate_game_item

        issues = evaluate_game_item(candidate)
        if issues:
            raise AppError("rejected_candidate", f"Edit rejected by quality checks: {', '.join(issues)}.", 422)
        from app.modules.content.verification import publication_block, verify_game_item

        candidate.update(
            facts=list(item.facts or []),
            aliases=list(item.aliases or []),
            media=list(item.media or []),
            hints=list(item.hints or []),
        )
        peers = [
            {"id": row.id, "type": row.type, "locale": row.locale, "answer": row.answer, "aliases": list(row.aliases or [])}
            for row in await session.scalars(select(ContentItem).where(ContentItem.type == item.type))
        ]
        item_verification = verify_game_item(candidate, peers=peers)
        if item.status == "approved" and publication_block(item_verification):
            raise AppError(
                "rejected_candidate",
                f"Edit rejected: approved game content must pass verification ({publication_block(item_verification)}).",
                422,
            )
        item.attributes = attributes
        if body.answer is not None:
            item.answer = body.answer
        if body.endsAt is not None:
            item.expires_at = body.endsAt
        item.version = int(item.version or 1) + 1
        item.updated_at = datetime.now(UTC)
        await session.flush()
        new = {"attributes": item.attributes, "answer": item.answer, "status": item.status, "expiresAt": ed.iso(item.expires_at), "version": item.version}
    else:
        raise AppError("not_found", "Content not found.", 404)
    await audit(
        session,
        admin,
        action=f"{kind}.edit",
        resource=kind,
        resource_id=content_id,
        previous=previous,
        new=new,
        reason=body.reason,
    )
    return {"ok": True, "kind": kind, "id": content_id}


async def _retire_moment(session: AsyncSession, moment: Moment, actor_id: UUID | None) -> None:
    from app.modules.cms.service import transition_moment

    path = {
        "draft": ["ready", "live", "closed", "retired"],
        "scheduled": ["ready", "live", "closed", "retired"],
        "ready": ["live", "closed", "retired"],
        "live": ["closed", "retired"],
        "closed": ["retired"],
        "retired": [],
    }[moment.status]
    # Archiving must not publish a draft. Move unpublished cards straight to retired.
    if moment.status in {"draft", "scheduled", "ready"}:
        moment.status = "retired"
        moment.updated_at = datetime.now(UTC)
        await session.flush()
        return
    for target in path:
        await transition_moment(session, moment.id, target, actor_id)


@router.post("/library/{kind}/{content_id}/archive")
async def archive_library_content(
    kind: str,
    content_id: str,
    body: ReasonIn,
    session: AsyncSession = Depends(get_session),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    require_editor(admin)
    if not body.confirm:
        raise AppError("confirmation_required", "Confirm this archive action.", 422)
    if kind == "moment":
        from app.modules.content.topics import acquire_publication_lock

        await acquire_publication_lock(session)
        moment, options = await _moment_with_options(session, content_id)
        previous = _moment_snapshot(moment, options)
        if moment.status == "retired":
            raise AppError("invalid", "This content is already archived.", 409)
        await _retire_moment(session, moment, admin.user_id)
        new = {"status": moment.status}
    elif kind == "item":
        item = await session.get(ContentItem, content_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Content not found.", 404)
        previous = {"status": item.status}
        if item.status in {"retired", "archived", "invalidated"}:
            raise AppError("invalid", "This content is already archived.", 409)
        item.status = "retired"
        item.updated_at = datetime.now(UTC)
        await session.flush()
        new = {"status": item.status, "libraryStatus": "archived"}
    else:
        raise AppError("not_found", "Content not found.", 404)
    await audit(session, admin, action=f"{kind}.archive", resource=kind, resource_id=content_id, previous=previous, new=new, reason=body.reason)
    return {"ok": True, "kind": kind, "id": content_id, **new}


@router.post("/library/{kind}/{content_id}/invalidate")
async def invalidate_library_content(
    kind: str,
    content_id: str,
    body: ReasonIn,
    session: AsyncSession = Depends(get_session),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    require_manager(admin)
    if not body.confirm:
        raise AppError("confirmation_required", "Confirm this invalidation.", 422)
    if kind == "moment":
        from app.modules.content.topics import acquire_publication_lock

        await acquire_publication_lock(session)
        moment, options = await _moment_with_options(session, content_id)
        previous = _moment_snapshot(moment, options)
        topic_previous = None
        if moment.topic_id:
            from app.modules.content.topics import invalidate_stored_topic

            topic = await session.get(ContentTopic, moment.topic_id)
            topic_previous = topic.topic_status if topic else None
            await invalidate_stored_topic(session, moment.topic_id)
        if moment.status != "retired":
            await _retire_moment(session, moment, admin.user_id)
        details = dict(moment.quality_details or {}) if isinstance(moment.quality_details, dict) else {}
        details["editorialStatus"] = "invalidated"
        moment.quality_details = details
        await session.flush()
        new = {"status": moment.status, "editorialStatus": "invalidated", "topicStatus": "INVALIDATED" if moment.topic_id else None}
        previous["topicStatus"] = topic_previous
    elif kind == "item":
        item = await session.get(ContentItem, content_id, with_for_update=True)
        if item is None:
            raise AppError("not_found", "Content not found.", 404)
        previous = {"status": item.status}
        item.status = "retired"
        item.updated_at = datetime.now(UTC)
        await session.flush()
        new = {"status": item.status, "libraryStatus": "invalidated"}
    else:
        raise AppError("not_found", "Content not found.", 404)
    await audit(session, admin, action=f"{kind}.invalidate", resource=kind, resource_id=content_id, previous=previous, new=new, reason=body.reason)
    return {"ok": True, "kind": kind, "id": content_id, **new}


# ---------------------------------------------------------------------------
# Generation centre
# ---------------------------------------------------------------------------


def _request_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "kind": row["kind"],
        "status": row["status"],
        "category": row.get("category"),
        "language": row.get("language"),
        "reviewId": str(row["review_id"]) if row.get("review_id") else None,
        "requestedBy": row.get("requested_by_label"),
        "reason": row.get("reason"),
        "details": row.get("details"),
        "result": row.get("result"),
        "createdAt": ed.iso(row.get("created_at")),
        "startedAt": ed.iso(row.get("started_at")),
        "finishedAt": ed.iso(row.get("finished_at")),
    }


@router.get("/generation")
async def generation_centre(
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
    start: str | None = Query(default=None, alias="from"),
    end: str | None = Query(default=None, alias="to"),
    category: str | None = None,
    language: str | None = None,
    status: str | None = None,
) -> dict:
    begin, finish, category, language = _filters(start, end, category, language, 30)
    runs = await ed.load_runs(session)
    rejections = await ed.load_rejections(session)
    rejection_by_run: dict[str, list[dict[str, Any]]] = {}
    for row in rejections:
        if row.get("generation_run_id"):
            rejection_by_run.setdefault(str(row["generation_run_id"]), []).append(row)
    selected = [
        row
        for row in runs
        if ed.in_period(row.get("started_at"), begin, finish)
        and (not category or row.get("category") in {None, category})
        and (not language or row.get("language") in {None, language})
        and (not status or row.get("status") == status)
    ]
    run_rows = []
    for row in selected:
        linked = rejection_by_run.get(str(row["id"]), [])
        run_rows.append(
            {
                "id": str(row["id"]),
                "status": row["status"],
                "category": row.get("category"),
                "language": row.get("language"),
                "triggerReason": row.get("trigger_reason"),
                "candidates": row.get("candidates"),
                "approved": row.get("published"),
                "rejected": row.get("rejected"),
                "loggedRejections": len(linked),
                "modelCalls": row.get("model_calls"),
                "estimatedCostUsd": row.get("estimated_cost_usd"),
                "startedAt": ed.iso(row.get("started_at")),
                "finishedAt": ed.iso(row.get("finished_at")),
                "notes": row.get("notes"),
                "errors": [row.get("notes")] if row.get("status") == "failed" and row.get("notes") else [],
                "rejectionDetails": [
                    {
                        "id": str(item["id"]),
                        "stage": item["stage"],
                        "reason": item["reason"],
                        "prompt": item.get("prompt"),
                        "reviewStatus": item.get("review_status"),
                    }
                    for item in linked[:20]
                ],
            }
        )
    inventory: dict[str, Any]
    try:
        from app.modules.content.inventory import inventory_report

        async with session.begin_nested():
            inventory = await inventory_report(session)
    except Exception as exc:  # noqa: BLE001
        inventory = {"unavailable": str(exc)[:200], "categories": []}
    demand = [
        row
        for row in inventory.get("categories", [])
        if ed.matches_filters(category, language, row.get("category"), row.get("language"))
    ]
    requests, requests_available = await ed.optional_rows(
        session,
        """
        SELECT * FROM generation_requests ORDER BY created_at DESC LIMIT 100
        """,
    )
    now = ed.utcnow()
    running = [
        row
        for row in runs
        if row.get("status") == "running"
        and row.get("started_at")
        and now - ed.aware(row["started_at"]) < timedelta(hours=1)
    ]
    game_inventory: dict[str, Any]
    try:
        from app.modules.content.game_inventory import game_inventory_report

        async with session.begin_nested():
            game_inventory = await game_inventory_report(session)
    except Exception as exc:  # noqa: BLE001
        game_inventory = {"unavailable": str(exc)[:200], "packs": {}}
    return {
        "period": {"from": begin.isoformat(), "to": end_iso(finish)},
        "runs": run_rows,
        "totals": {
            "runs": len(run_rows),
            "candidates": sum(int(row["candidates"] or 0) for row in run_rows),
            "approved": sum(int(row["approved"] or 0) for row in run_rows),
            "rejected": sum(int(row["rejected"] or 0) for row in run_rows),
            "modelCalls": sum(int(row["modelCalls"] or 0) for row in run_rows),
            "estimatedCostUsd": round(sum(float(row["estimatedCostUsd"] or 0) for row in run_rows), 4),
            "failed": sum(1 for row in run_rows if row["status"] == "failed"),
            "byStatus": ed.count_by([str(row["status"]) for row in run_rows]),
        },
        "demand": demand,
        "inventoryUnavailable": inventory.get("unavailable"),
        "requests": [_request_payload(row) for row in requests],
        "requestsAvailable": requests_available,
        "runningJobs": len(running),
        "workflowDispatchConfigured": bool(os.environ.get("GITHUB_DISPATCH_TOKEN") and os.environ.get("GITHUB_REPOSITORY")),
        "gameInventory": game_inventory,
    }


def end_iso(value: datetime) -> str:
    return value.isoformat()


class GenerationRequestIn(BaseModel):
    kind: str = Field(pattern="^(plan|refresh)$")
    reason: str = Field(min_length=3, max_length=1000)
    confirm: bool = False
    maxCalls: int | None = Field(default=None, ge=0, le=52)


async def _dispatch_workflow(request_id: str, kind: str) -> dict[str, Any]:
    token = os.environ.get("GITHUB_DISPATCH_TOKEN")
    repository = os.environ.get("GITHUB_REPOSITORY")
    workflow = os.environ.get("GITHUB_REFRESH_WORKFLOW", "refresh-feed-content.yml")
    ref = os.environ.get("GITHUB_REFRESH_REF", "main")
    if not token or not repository:
        return {"dispatched": False, "detail": "Queued for the next scheduled refresh run."}
    url = f"https://api.github.com/repos/{repository}/actions/workflows/{workflow}/dispatches"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                json={"ref": ref},
            )
    except httpx.HTTPError as exc:
        return {"dispatched": False, "detail": f"Workflow dispatch failed: {type(exc).__name__}. Request remains queued."}
    if response.status_code == 204:
        return {"dispatched": True, "detail": f"Workflow dispatched for {kind} request {request_id}."}
    return {"dispatched": False, "detail": f"Workflow dispatch returned HTTP {response.status_code}. Request remains queued."}


@router.post("/generation/requests")
async def request_generation(
    body: GenerationRequestIn,
    session: AsyncSession = Depends(get_session),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    require_manager(admin)
    if not body.confirm:
        raise AppError("confirmation_required", "Confirm the manual generation request.", 422)
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": 190022})
    active, available = await ed.optional_rows(
        session,
        """
        SELECT id, kind, status FROM generation_requests
        WHERE kind IN ('plan', 'refresh') AND status IN ('queued', 'processing')
        """,
    )
    if not available:
        raise ed.schema_unavailable(RuntimeError("missing"))
    if active:
        raise AppError("duplicate_job", "A manual generation request is already queued or running.", 409)
    running = await ed.rows(
        session,
        """
        SELECT count(*) AS count FROM generation_runs
        WHERE status = 'running' AND started_at > now() - interval '1 hour'
        """,
    )
    if int(running[0]["count"] or 0) > 0:
        raise AppError("duplicate_job", "Generation jobs are already running. Wait for them to finish.", 409)
    try:
      async with session.begin_nested():
        created = await ed.execute_cms(
            session,
            """
            INSERT INTO generation_requests
              (kind, status, requested_by, requested_by_label, reason, details)
            VALUES
              (:kind, 'queued', :requested_by, :label, :reason, CAST(:details AS jsonb))
            RETURNING *
            """,
            {
                "kind": body.kind,
                "requested_by": admin.user_id,
                "label": admin.label,
                "reason": body.reason,
                "details": ed.json_param({"maxCalls": body.maxCalls}),
            },
        )
    except IntegrityError as exc:
        raise AppError("duplicate_job", "A manual generation request is already queued or running.", 409) from exc
    request = created[0]
    dispatch = await _dispatch_workflow(str(request["id"]), body.kind)
    await ed.execute_cms(
        session,
        "UPDATE generation_requests SET details = details || CAST(:dispatch AS jsonb), updated_at = now() WHERE id = :id RETURNING id",
        {"dispatch": json.dumps({"dispatch": dispatch}), "id": request["id"]},
    )
    await audit(
        session,
        admin,
        action=f"generation.request_{body.kind}",
        resource="generation_request",
        resource_id=str(request["id"]),
        new={"kind": body.kind, "status": "queued", "dispatch": dispatch, "maxCalls": body.maxCalls},
        reason=body.reason,
    )
    return {**_request_payload(request), "dispatch": dispatch}


@router.post("/generation/requests/{request_id}/cancel")
async def cancel_generation_request(
    request_id: UUID,
    body: ReasonIn,
    session: AsyncSession = Depends(get_session),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    require_manager(admin)
    updated = await ed.execute_cms(
        session,
        """
        UPDATE generation_requests
        SET status = 'cancelled', finished_at = now(), updated_at = now()
        WHERE id = :id AND status = 'queued'
        RETURNING *
        """,
        {"id": request_id},
    )
    if not updated:
        raise AppError("invalid", "Only queued requests can be cancelled.", 409)
    await audit(
        session,
        admin,
        action="generation.request_cancel",
        resource="generation_request",
        resource_id=str(request_id),
        previous={"status": "queued"},
        new={"status": "cancelled"},
        reason=body.reason,
    )
    return _request_payload(updated[0])


@router.post("/generation/requests/claim")
async def claim_generation_requests(
    session: AsyncSession = Depends(get_session),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    """Used by the content refresh job to pick up queued manual and regeneration requests."""
    require_manager(admin)
    claimed, available = await ed.optional_rows(
        session,
        """
        UPDATE generation_requests
        SET status = 'processing', started_at = now(), updated_at = now()
        WHERE status = 'queued'
        RETURNING *
        """,
    )
    return {"requests": [_request_payload(row) for row in claimed], "available": available}


class RequestFinishIn(BaseModel):
    status: str = Field(pattern="^(completed|failed)$")
    result: dict[str, Any] | None = None


@router.post("/generation/requests/{request_id}/finish")
async def finish_generation_request(
    request_id: UUID,
    body: RequestFinishIn,
    session: AsyncSession = Depends(get_session),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    require_manager(admin)
    updated = await ed.execute_cms(
        session,
        """
        UPDATE generation_requests
        SET status = :status, result = CAST(:result AS jsonb), finished_at = now(), updated_at = now()
        WHERE id = :id AND status = 'processing'
        RETURNING *
        """,
        {"id": request_id, "status": body.status, "result": ed.json_param(body.result or {})},
    )
    if not updated:
        raise AppError("invalid", "Request is not processing.", 409)
    row = updated[0]
    if row.get("kind") == "regeneration" and row.get("review_id") and body.status == "completed":
        review = await session.get(GenerationRejection, row["review_id"])
        if review is not None and review.review_status == "regeneration_requested":
            review.review_status = "regenerated"
    return _request_payload(row)


# ---------------------------------------------------------------------------
# Periodic audits
# ---------------------------------------------------------------------------


def _audit_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "cadence": row["cadence"],
        "periodStart": ed.iso(row["period_start"]),
        "periodEnd": ed.iso(row["period_end"]),
        "findings": row.get("findings") or [],
        "metrics": row.get("metrics") or {},
        "examples": row.get("examples") or [],
        "adminNotes": row.get("admin_notes"),
        "actionItems": row.get("action_items") or [],
        "owner": row.get("owner"),
        "status": row["status"],
        "createdAt": ed.iso(row.get("created_at")),
        "updatedAt": ed.iso(row.get("updated_at")),
        "completedAt": ed.iso(row.get("completed_at")),
    }


@router.get("/audits")
async def list_audits(
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
    cadence: str | None = Query(default=None, pattern="^(daily|weekly|monthly)$"),
) -> dict:
    found, available = await ed.optional_rows(
        session,
        """
        SELECT * FROM editorial_audits
        WHERE (CAST(:cadence AS text) IS NULL OR cadence = :cadence)
        ORDER BY period_start DESC, cadence
        LIMIT 300
        """,
        {"cadence": cadence},
    )
    return {"audits": [_audit_payload(row) for row in found], "available": available}


class AuditGenerateIn(BaseModel):
    cadence: str = Field(pattern="^(daily|weekly|monthly)$")
    periodStart: datetime | None = None
    periodEnd: datetime | None = None
    refresh: bool = False


@router.post("/audits")
async def generate_audit(
    body: AuditGenerateIn,
    session: AsyncSession = Depends(get_session),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    require_editor(admin)
    if body.periodStart and body.periodEnd:
        start, end = ed.aware(body.periodStart), ed.aware(body.periodEnd)
        if start is None or end is None or start >= end:
            raise AppError("invalid", "The audit period start must be before its end.", 422)
    elif body.periodStart or body.periodEnd:
        raise AppError("invalid", "Provide both the start and end of the audit period.", 422)
    else:
        start, end = analytics.audit_period(body.cadence)
    existing = await ed.execute_cms(
        session,
        "SELECT * FROM editorial_audits WHERE cadence = :cadence AND period_start = :start AND period_end = :end",
        {"cadence": body.cadence, "start": start, "end": end},
    )
    if existing and not body.refresh:
        return {**_audit_payload(existing[0]), "created": False}
    if existing and existing[0]["status"] == "completed":
        raise AppError("invalid", "Completed audits are kept as history and cannot be regenerated.", 409)
    built = await analytics.build_audit(session, body.cadence, start, end)
    params = {
        "cadence": body.cadence,
        "start": start,
        "end": end,
        "findings": ed.json_param(built["findings"]),
        "metrics": ed.json_param(built["metrics"]),
        "examples": ed.json_param(built["examples"]),
        "created_by": admin.user_id,
    }
    if existing:
        saved = await ed.execute_cms(
            session,
            """
            UPDATE editorial_audits
            SET findings = CAST(:findings AS jsonb), metrics = CAST(:metrics AS jsonb),
                examples = CAST(:examples AS jsonb), updated_at = now()
            WHERE id = :id
            RETURNING *
            """,
            {**params, "id": existing[0]["id"]},
        )
    else:
        saved = await ed.execute_cms(
            session,
            """
            INSERT INTO editorial_audits
              (cadence, period_start, period_end, findings, metrics, examples, created_by, owner)
            VALUES
              (:cadence, :start, :end, CAST(:findings AS jsonb), CAST(:metrics AS jsonb),
               CAST(:examples AS jsonb), :created_by, :owner)
            RETURNING *
            """,
            {**params, "owner": admin.label},
        )
    await audit(
        session,
        admin,
        action="audit.regenerate" if existing else "audit.generate",
        resource="editorial_audit",
        resource_id=str(saved[0]["id"]),
        previous={"findings": existing[0]["findings"]} if existing else None,
        new={"cadence": body.cadence, "periodStart": start.isoformat(), "periodEnd": end.isoformat(), "findings": built["findings"]},
    )
    return {**_audit_payload(saved[0]), "created": not existing}


@router.get("/audits/{audit_id}")
async def audit_detail(
    audit_id: UUID,
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
) -> dict:
    found = await ed.execute_cms(session, "SELECT * FROM editorial_audits WHERE id = :id", {"id": audit_id})
    if not found:
        raise AppError("not_found", "Audit not found.", 404)
    current = found[0]
    previous = await ed.execute_cms(
        session,
        """
        SELECT * FROM editorial_audits
        WHERE cadence = :cadence AND period_start < :start
        ORDER BY period_start DESC
        LIMIT 1
        """,
        {"cadence": current["cadence"], "start": current["period_start"]},
    )
    history, _available = await ed.optional_rows(
        session,
        """
        SELECT id, actor_label, action, previous_value, new_value, reason, created_at
        FROM editorial_audit_log
        WHERE resource = 'editorial_audit' AND resource_id = :id
        ORDER BY created_at DESC
        """,
        {"id": str(audit_id)},
    )
    comparison = None
    if previous:
        before = previous[0].get("metrics") or {}
        after = current.get("metrics") or {}
        keys = sorted(set(before) | set(after))
        comparison = {
            "previousAuditId": str(previous[0]["id"]),
            "previousPeriodStart": ed.iso(previous[0]["period_start"]),
            "previousPeriodEnd": ed.iso(previous[0]["period_end"]),
            "metrics": [
                {
                    "key": key,
                    "previous": before.get(key),
                    "current": after.get(key),
                    "change": round(after[key] - before[key], 4)
                    if isinstance(before.get(key), (int, float))
                    and isinstance(after.get(key), (int, float))
                    and not isinstance(before.get(key), bool)
                    else None,
                }
                for key in keys
                if isinstance(before.get(key), (int, float, type(None))) and isinstance(after.get(key), (int, float, type(None)))
            ],
        }
    return {
        **_audit_payload(current),
        "comparison": comparison,
        "history": [
            {
                "id": str(row["id"]),
                "actor": row["actor_label"],
                "action": row["action"],
                "previousValue": row["previous_value"],
                "newValue": row["new_value"],
                "reason": row["reason"],
                "createdAt": ed.iso(row["created_at"]),
            }
            for row in history
        ],
    }


class ActionItem(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    owner: str | None = Field(default=None, max_length=120)
    done: bool = False


class AuditUpdateIn(BaseModel):
    adminNotes: str | None = Field(default=None, max_length=5000)
    actionItems: list[ActionItem] | None = Field(default=None, max_length=50)
    owner: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, pattern="^(open|in_progress|completed)$")


@router.patch("/audits/{audit_id}")
async def update_audit(
    audit_id: UUID,
    body: AuditUpdateIn,
    session: AsyncSession = Depends(get_session),
    admin: CmsAdmin = Depends(cms_admin),
) -> dict:
    require_editor(admin)
    found = await ed.execute_cms(session, "SELECT * FROM editorial_audits WHERE id = :id FOR UPDATE", {"id": audit_id})
    if not found:
        raise AppError("not_found", "Audit not found.", 404)
    current = found[0]
    status = body.status or current["status"]
    completed_at = current.get("completed_at")
    if status == "completed" and current["status"] != "completed":
        completed_at = datetime.now(UTC)
    elif status != "completed":
        completed_at = None
    notes = current.get("admin_notes") if body.adminNotes is None else body.adminNotes
    owner = current.get("owner") if body.owner is None else body.owner
    items = current.get("action_items") if body.actionItems is None else [item.model_dump() for item in body.actionItems]
    saved = await ed.execute_cms(
        session,
        """
        UPDATE editorial_audits
        SET admin_notes = :notes, owner = :owner, status = :status,
            action_items = CAST(:items AS jsonb), completed_at = :completed_at, updated_at = now()
        WHERE id = :id
        RETURNING *
        """,
        {
            "id": audit_id,
            "notes": notes,
            "owner": owner,
            "status": status,
            "items": ed.json_param(items or []),
            "completed_at": completed_at,
        },
    )
    previous = {
        "adminNotes": current.get("admin_notes"),
        "owner": current.get("owner"),
        "status": current["status"],
        "actionItems": current.get("action_items"),
    }
    new = {"adminNotes": notes, "owner": owner, "status": status, "actionItems": items}
    await audit(
        session,
        admin,
        action="audit.update",
        resource="editorial_audit",
        resource_id=str(audit_id),
        previous=previous,
        new=new,
    )
    return _audit_payload(saved[0])


@router.get("/audit-log")
async def audit_log(
    session: AsyncSession = Depends(get_session),
    _: CmsAdmin = Depends(cms_admin),
    resource: str | None = None,
    resource_id: str | None = Query(default=None, alias="resourceId"),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict:
    found, available = await ed.optional_rows(
        session,
        """
        SELECT * FROM editorial_audit_log
        WHERE (CAST(:resource AS text) IS NULL OR resource = :resource)
          AND (CAST(:resource_id AS text) IS NULL OR resource_id = :resource_id)
        ORDER BY created_at DESC
        LIMIT :limit
        """,
        {"resource": resource, "resource_id": resource_id, "limit": limit},
    )
    return {
        "available": available,
        "entries": [
            {
                "id": str(row["id"]),
                "actorId": str(row["actor_id"]) if row.get("actor_id") else None,
                "actor": row["actor_label"],
                "actorRole": row.get("actor_role"),
                "action": row["action"],
                "resource": row["resource"],
                "resourceId": row.get("resource_id"),
                "previousValue": row.get("previous_value"),
                "newValue": row.get("new_value"),
                "reason": row.get("reason"),
                "createdAt": ed.iso(row.get("created_at")),
            }
            for row in found
        ],
    }
