"""Editorial CMS queries and actions built on the existing content pipeline."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.errors import AppError
from app.modules.content.demand import CATEGORIES, LANGUAGES
from app.modules.content.lifecycle import aware

DIMENSIONS = (
    "factual_accuracy",
    "relevance_freshness",
    "engagement",
    "language_quality",
    "originality",
)

OPEN_REVIEW_STATUSES = ("pending", "factual_investigation", "regeneration_requested")
EXPIRING_WINDOW = timedelta(hours=24)


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(value: datetime | None) -> str | None:
    value = aware(value)
    return value.isoformat() if value else None


def parse_bound(value: str | None, *, end: bool = False) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    try:
        if len(raw) == 10:
            parsed = datetime.fromisoformat(raw).replace(tzinfo=UTC)
            if end:
                parsed += timedelta(days=1)
            return parsed
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AppError("invalid", "Dates must be ISO-8601 values.", 422) from exc
    return aware(parsed)


def period_bounds(
    start: str | None,
    end: str | None,
    *,
    default_days: int = 7,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    now = now or utcnow()
    finish = parse_bound(end, end=True) or now
    begin = parse_bound(start) or (finish - timedelta(days=default_days))
    if begin >= finish:
        raise AppError("invalid", "The start of the date range must be before the end.", 422)
    if finish - begin > timedelta(days=400):
        raise AppError("invalid", "Date ranges are limited to 400 days.", 422)
    return begin, finish


def in_period(value: datetime | None, start: datetime, end: datetime) -> bool:
    value = aware(value)
    return value is not None and start <= value < end


def ratio(numerator: float, denominator: float) -> float | None:
    if not denominator:
        return None
    return round(numerator / denominator, 4)


def average(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)


def check_category(category: str | None) -> str | None:
    if category and category not in CATEGORIES:
        raise AppError("invalid", "Unknown content category.", 422)
    return category or None


def check_language(language: str | None) -> str | None:
    if language and language not in LANGUAGES:
        raise AppError("invalid", "Language must be en or hi.", 422)
    return language or None


def schema_unavailable(exc: Exception) -> AppError:
    return AppError(
        "cms_schema_unavailable",
        "The editorial CMS tables are not available. Apply migration 0022_editorial_cms.sql.",
        503,
    )


async def rows(session: AsyncSession, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    result = await session.execute(text(sql), params or {})
    return [dict(row) for row in result.mappings().all()]


async def optional_rows(
    session: AsyncSession, sql: str, params: dict[str, Any] | None = None
) -> tuple[list[dict[str, Any]], bool]:
    """Read a CMS-only table. Returns available=False when migration 0022 is absent."""
    try:
        async with session.begin_nested():
            return await rows(session, sql, params), True
    except ProgrammingError:
        return [], False


async def execute_cms(session: AsyncSession, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    try:
        async with session.begin_nested():
            return await rows(session, sql, params)
    except ProgrammingError as exc:
        raise schema_unavailable(exc) from exc


def json_param(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, default=str)


async def write_audit(
    session: AsyncSession,
    *,
    actor_id: UUID | None,
    actor_label: str,
    actor_role: str | None,
    action: str,
    resource: str,
    resource_id: str | None,
    previous_value: Any = None,
    new_value: Any = None,
    reason: str | None = None,
) -> None:
    await execute_cms(
        session,
        """
        INSERT INTO editorial_audit_log
          (actor_id, actor_label, actor_role, action, resource, resource_id,
           previous_value, new_value, reason)
        VALUES
          (:actor_id, :actor_label, :actor_role, :action, :resource, :resource_id,
           CAST(:previous_value AS jsonb), CAST(:new_value AS jsonb), :reason)
        RETURNING id
        """,
        {
            "actor_id": actor_id,
            "actor_label": actor_label,
            "actor_role": actor_role,
            "action": action,
            "resource": resource,
            "resource_id": resource_id,
            "previous_value": json_param(previous_value),
            "new_value": json_param(new_value),
            "reason": reason,
        },
    )


def moment_library_status(row: dict[str, Any], now: datetime) -> str:
    topic_status = row.get("topic_status")
    details = row.get("quality_details") if isinstance(row.get("quality_details"), dict) else {}
    if topic_status == "INVALIDATED" or details.get("editorialStatus") == "invalidated":
        return "invalidated"
    if row.get("status") == "retired" or topic_status == "ARCHIVED":
        return "archived"
    ends = aware(row.get("ends_at"))
    topic_ends = aware(row.get("topic_expires_at"))
    if topic_status == "EXPIRED":
        return "expired"
    if row.get("status") == "closed":
        return "expired"
    if row.get("status") == "live" and (
        (ends is not None and ends <= now) or (topic_ends is not None and topic_ends <= now)
    ):
        return "expired"
    if row.get("status") == "live":
        return "published"
    return str(row.get("status") or "draft")


def item_library_status(row: dict[str, Any], now: datetime) -> str:
    status = str(row.get("status") or "draft")
    if status in {"invalidated", "archived", "retired"}:
        return "archived" if status == "retired" else status
    expires = aware(row.get("expires_at"))
    if status == "approved":
        if expires is not None and expires <= now:
            return "expired"
        return "published"
    if status in {"expired", "rejected"}:
        return "expired" if status == "expired" else "rejected"
    return status


def item_language(locale: str | None) -> str:
    return "hi" if (locale or "").lower().startswith("hi") else "en"


def details_dimensions(details: dict[str, Any] | None) -> dict[str, Any]:
    details = details or {}
    dimensions = details.get("dimensions") if isinstance(details.get("dimensions"), dict) else {}
    return {
        name: {
            "score": (dimensions.get(name) or {}).get("score") if isinstance(dimensions.get(name), dict) else None,
            "explanation": (dimensions.get(name) or {}).get("explanation")
            if isinstance(dimensions.get(name), dict)
            else None,
        }
        for name in DIMENSIONS
    }


def duplicate_summary(details: dict[str, Any] | None, reason: str | None = None) -> dict[str, Any]:
    details = details or {}
    reasons = [str(item) for item in details.get("rejectionReasons") or []]
    originality = (details.get("dimensions") or {}).get("originality") or {}
    explanation = originality.get("explanation") if isinstance(originality, dict) else None
    hits = [item for item in reasons if "duplicate" in item]
    if reason and "duplicate" in reason and reason not in hits:
        hits.append(reason)
    detected = bool(hits) or bool(explanation and "Duplicate detected" in explanation)
    return {
        "duplicateDetected": detected,
        "reasons": hits,
        "originalityExplanation": explanation,
    }


MOMENT_SELECT = """
SELECT m.id, m.type, m.status, m.prompt, m.prompt_hi, m.content_lang, m.content_format,
       m.content_type, m.scoring_mode, m.prompt_image_key, m.prompt_video_url,
       m.starts_at, m.ends_at, m.created_at, m.updated_at, m.topic_id,
       m.content_concept_id, m.generation_batch_id, m.source_reference,
       m.quality_score, m.quality_details, m.last_verified_at, m.content_class,
       m.restricted_topic, m.category_id,
       c.slug AS category_slug, c.name AS category_name,
       t.topic_name, t.topic_status, t.expires_at AS topic_expires_at,
       t.source_reference AS topic_source_reference, t.source_type AS topic_source_type
        FROM moments m
LEFT JOIN categories c ON c.id = m.category_id
LEFT JOIN content_topics t ON t.id = m.topic_id
"""


_MOMENT_CACHE: list[dict[str, Any]] | None = None
_MOMENT_FINGERPRINT: tuple[Any, Any] | None = None
MOMENT_HISTORY_LOADS = 0


def reset_moment_cache() -> None:
    global _MOMENT_CACHE, _MOMENT_FINGERPRINT, MOMENT_HISTORY_LOADS
    _MOMENT_CACHE = None
    _MOMENT_FINGERPRINT = None
    MOMENT_HISTORY_LOADS = 0


async def load_moments(session: AsyncSession) -> list[dict[str, Any]]:
    """Projected moment history for CMS analytics and library views."""
    global _MOMENT_CACHE, _MOMENT_FINGERPRINT, MOMENT_HISTORY_LOADS
    fingerprint_rows = await rows(
        session,
        "SELECT COUNT(*) AS n, MAX(updated_at) AS updated_at FROM moments",
    )
    fingerprint = (fingerprint_rows[0]["n"], fingerprint_rows[0]["updated_at"]) if fingerprint_rows else (0, None)
    if _MOMENT_CACHE is not None and _MOMENT_FINGERPRINT == fingerprint:
        return list(_MOMENT_CACHE)
    MOMENT_HISTORY_LOADS += 1
    loaded = await rows(session, MOMENT_SELECT + " ORDER BY m.created_at DESC")
    _MOMENT_CACHE = loaded
    _MOMENT_FINGERPRINT = fingerprint
    return list(loaded)


async def load_options(session: AsyncSession, moment_ids: list[UUID]) -> dict[str, list[dict[str, Any]]]:
    if not moment_ids:
        return {}
    found = await rows(
        session,
        """
        SELECT id, moment_id, label, label_hi, image_key, is_correct, sort_order
        FROM moment_options
        WHERE moment_id = ANY(:ids)
        ORDER BY sort_order
        """,
        {"ids": moment_ids},
    )
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    from app.modules.feed.service import media_url

    for row in found:
        grouped[str(row["moment_id"])].append(
            {
                "id": str(row["id"]),
                "label": row["label"],
                "labelHi": row["label_hi"],
                "imageUrl": media_url(row["image_key"]),
                "imageKey": row["image_key"],
                "isCorrect": bool(row["is_correct"]),
                "sortOrder": row["sort_order"],
            }
        )
    return grouped


async def load_tags(session: AsyncSession, moment_ids: list[UUID]) -> dict[str, list[str]]:
    if not moment_ids:
        return {}
    found = await rows(
        session,
        """
        SELECT mt.moment_id, ct.slug
        FROM moment_tags mt
        JOIN content_tags ct ON ct.id = mt.tag_id
        WHERE mt.moment_id = ANY(:ids)
        """,
        {"ids": moment_ids},
    )
    grouped: dict[str, list[str]] = defaultdict(list)
    for row in found:
        grouped[str(row["moment_id"])].append(row["slug"])
    return grouped


ITEM_SELECT = """
        SELECT id, type, locale, categories, tags, difficulty, answer, aliases, attributes,
               media, facts, hints, source, status, version, created_at, updated_at,
               content_concept_id, expires_at
        FROM content_items
"""
# The library covers the most recently updated game items.
ITEM_LIBRARY_LIMIT = 10000


async def load_items(session: AsyncSession) -> list[dict[str, Any]]:
    return await rows(
        session,
        f"""{ITEM_SELECT}
        ORDER BY updated_at DESC
        LIMIT {ITEM_LIBRARY_LIMIT}
        """,
    )


async def mark_invalidated_items(session: AsyncSession, entries: list[dict[str, Any]]) -> None:
    """Retired items whose latest archive decision was an invalidation show as invalidated."""
    retired_item_ids = [entry["id"] for entry in entries if entry["kind"] == "item" and entry["status"] == "retired"]
    if not retired_item_ids:
        return
    actions, _ = await optional_rows(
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


async def load_rejections(session: AsyncSession) -> list[dict[str, Any]]:
    return await rows(
        session,
        """
        SELECT id, generation_run_id, category, language, prompt, stage, reason,
               quality_score, details, payload, review_status, created_at
        FROM generation_rejections
        ORDER BY created_at DESC
        LIMIT 10000
        """,
    )


async def load_runs(session: AsyncSession) -> list[dict[str, Any]]:
    return await rows(
        session,
        """
        SELECT id, status, started_at, finished_at, candidates, published, rejected, notes,
               category, language, trigger_reason, estimated_cost_usd, model_calls
        FROM generation_runs
        ORDER BY started_at DESC
        LIMIT 5000
        """,
    )


async def load_topics(session: AsyncSession) -> list[dict[str, Any]]:
    return await rows(
        session,
        """
        SELECT id, topic_key, topic_name, category, source_type, source_reference,
               source_published_at, discovered_at, last_verified_at, topic_status,
               content_class, expires_at, updated_at
        FROM content_topics
        ORDER BY updated_at DESC
        LIMIT 5000
        """,
    )


async def engagement_by_moment(
    session: AsyncSession,
    start: datetime | None = None,
    end: datetime | None = None,
    *,
    moment_id: UUID | None = None,
) -> dict[str, dict[str, int]]:
    """Real interaction counts. Seeded display counts from the mobile UI are never read."""
    params: dict[str, Any] = {}
    view_filter = ""
    response_filter = ""
    if start is not None and end is not None:
        params = {"start": start, "end": end}
        view_filter = "WHERE COALESCE(last_seen_at, seen_at) >= :start AND COALESCE(last_seen_at, seen_at) < :end"
        response_filter = "WHERE created_at >= :start AND created_at < :end"
    if moment_id is not None:
        params["moment_id"] = moment_id
        view_filter = f"{view_filter} AND moment_id = :moment_id" if view_filter else "WHERE moment_id = :moment_id"
        response_filter = (
            f"{response_filter} AND moment_id = :moment_id" if response_filter else "WHERE moment_id = :moment_id"
        )
    views = await rows(
        session,
        f"""
        SELECT moment_id,
               count(*) AS viewers,
               coalesce(sum(impression_count), 0) AS impressions,
               count(*) FILTER (WHERE interaction_status = 'SKIPPED') AS skips,
               count(*) FILTER (WHERE interaction_status = 'ANSWERED') AS answered
        FROM moment_views
        {view_filter}
        GROUP BY moment_id
        """,
        params,
    )
    responses = await rows(
        session,
        f"""
        SELECT moment_id, count(*) AS responses
        FROM responses
        {response_filter}
        GROUP BY moment_id
        """,
        params,
    )
    likes = await rows(
        session,
        f"SELECT moment_id, count(*) AS likes FROM moment_likes {response_filter} GROUP BY moment_id",
        params,
    )
    shares = await rows(
        session,
        f"SELECT moment_id, count(*) AS shares FROM moment_shares {response_filter} GROUP BY moment_id",
        params,
    )
    out: dict[str, dict[str, int]] = defaultdict(
        lambda: {"viewers": 0, "impressions": 0, "skips": 0, "answered": 0, "responses": 0, "likes": 0, "shares": 0}
    )
    for row in views:
        bucket = out[str(row["moment_id"])]
        for key in ("viewers", "impressions", "skips", "answered"):
            bucket[key] = int(row[key] or 0)
    for source, key in ((responses, "responses"), (likes, "likes"), (shares, "shares")):
        for row in source:
            out[str(row["moment_id"])][key] = int(row[key] or 0)
    return out


def matches_filters(category: str | None, language: str | None, row_category: str | None, row_language: str | None) -> bool:
    if category and row_category != category:
        return False
    if language and (row_language or "en") != language:
        return False
    return True


def moment_format(row: dict[str, Any], tags: list[str]) -> str:
    if row.get("content_format"):
        return str(row["content_format"])
    if row.get("scoring_mode") == "correct_option" or set(tags) & {"quiz", "trivia"}:
        return "trivia" if "trivia" in tags else "quiz"
    if row.get("type") == "predict" or len(tags) and "this_or_that" in tags:
        return "this_or_that" if "this_or_that" in tags else "poll"
    return "poll"


def serialize_moment(
    row: dict[str, Any],
    *,
    options: list[dict[str, Any]],
    tags: list[str],
    now: datetime,
    engagement: dict[str, int] | None = None,
) -> dict[str, Any]:
    from app.modules.feed.service import media_url

    details = row.get("quality_details") if isinstance(row.get("quality_details"), dict) else {}
    engagement = engagement or {}
    viewers = int(engagement.get("viewers") or 0)
    return {
        "kind": "moment",
        "id": str(row["id"]),
        "type": row["type"],
        "status": row["status"],
        "libraryStatus": moment_library_status(row, now),
        "category": row.get("category_slug"),
        "categoryName": row.get("category_name"),
        "categoryId": str(row["category_id"]) if row.get("category_id") else None,
        "language": row.get("content_lang") or "en",
        "format": moment_format(row, tags),
        "contentType": row.get("content_type"),
        "prompt": row["prompt"],
        "promptHi": row.get("prompt_hi"),
        "promptImageUrl": media_url(row.get("prompt_image_key")),
        "promptImageKey": row.get("prompt_image_key"),
        "media": details.get("media") if isinstance(details.get("media"), dict) else None,
        "promptVideoUrl": row.get("prompt_video_url"),
        "scoringMode": row.get("scoring_mode"),
        "tags": tags,
        "options": options,
        "restrictedTopic": row.get("restricted_topic"),
        "topicId": str(row["topic_id"]) if row.get("topic_id") else None,
        "topicName": row.get("topic_name"),
        "topicStatus": row.get("topic_status"),
        "topicExpiresAt": iso(row.get("topic_expires_at")),
        "conceptId": row.get("content_concept_id"),
        "generationBatchId": str(row["generation_batch_id"]) if row.get("generation_batch_id") else None,
        "sourceReference": row.get("source_reference") or row.get("topic_source_reference"),
        "qualityScore": float(row["quality_score"]) if row.get("quality_score") is not None else None,
        "qualityDetails": details,
        "dimensions": details_dimensions(details),
        "verificationStatus": details.get("verificationStatus"),
        "contentClass": row.get("content_class"),
        "startsAt": iso(row.get("starts_at")),
        "endsAt": iso(row.get("ends_at")),
        "createdAt": iso(row.get("created_at")),
        "updatedAt": iso(row.get("updated_at")),
        "lastVerifiedAt": iso(row.get("last_verified_at")),
        "engagement": {
            **{key: int(engagement.get(key) or 0) for key in ("viewers", "impressions", "skips", "answered", "responses", "likes", "shares")},
            "skipRate": ratio(int(engagement.get("skips") or 0), viewers),
            "source": "recorded interactions",
        },
    }


def item_prompt(row: dict[str, Any]) -> str:
    attributes = row.get("attributes") if isinstance(row.get("attributes"), dict) else {}
    for key in ("prompt", "question", "text", "title"):
        if isinstance(attributes.get(key), str) and attributes[key].strip():
            return attributes[key]
    return str(row.get("answer") or row["id"])


def serialize_item(row: dict[str, Any], now: datetime) -> dict[str, Any]:
    categories = list(row.get("categories") or [])
    source = row.get("source") if isinstance(row.get("source"), dict) else {}
    return {
        "kind": "item",
        "id": str(row["id"]),
        "type": row.get("type"),
        "status": row.get("status"),
        "libraryStatus": item_library_status(row, now),
        "category": next((slug for slug in categories if slug in CATEGORIES), categories[0] if categories else None),
        "categories": categories,
        "language": item_language(row.get("locale")),
        "locale": row.get("locale"),
        "format": row.get("type"),
        "prompt": item_prompt(row),
        "answer": row.get("answer"),
        "tags": list(row.get("tags") or []),
        "attributes": row.get("attributes") or {},
        "media": row.get("media") or [],
        "facts": row.get("facts") or [],
        "hints": list(row.get("hints") or []),
        "sourceReference": source.get("ref") or source.get("url") or source.get("reference"),
        "source": source,
        "conceptId": row.get("content_concept_id"),
        "qualityScore": None,
        "endsAt": iso(row.get("expires_at")),
        "createdAt": iso(row.get("created_at")),
        "updatedAt": iso(row.get("updated_at")),
        "version": row.get("version"),
    }


def serialize_review(row: dict[str, Any], topics: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    details = row.get("details") if isinstance(row.get("details"), dict) else {}
    topic = None
    if topics and payload.get("topicId"):
        topic = topics.get(str(payload.get("topicId")))
    from app.modules.feed.service import media_url

    def _review_url(key: Any) -> str | None:
        try:
            return media_url(key) if isinstance(key, str) and key else None
        except RuntimeError:
            return None

    options = payload.get("options") or []
    normalized_options = []
    for index, option in enumerate(options):
        if isinstance(option, str):
            normalized_options.append({"label": option, "isCorrect": False, "sortOrder": index})
        elif isinstance(option, dict):
            normalized_options.append(
                {
                    "label": option.get("label") or option.get("text"),
                    "labelHi": option.get("labelHi"),
                    "imageKey": option.get("imageKey"),
                    **({"imageUrl": _review_url(option["imageKey"])} if option.get("imageKey") else {}),
                    "isCorrect": bool(option.get("isCorrect")),
                    "sortOrder": option.get("sortOrder", index),
                }
            )
    score = details.get("overallScore")
    if score is None and row.get("quality_score") is not None:
        score = round(float(row["quality_score"]) * 100, 2)
    sources = []
    for value in (
        payload.get("sourceReference"),
        topic.get("source_reference") if topic else None,
    ):
        if value and value not in sources:
            sources.append(value)
    return {
        "id": str(row["id"]),
        "reviewStatus": row.get("review_status") or "pending",
        "category": row.get("category") or payload.get("categorySlug"),
        "language": row.get("language") or payload.get("contentLang") or "en",
        "format": payload.get("contentFormat") or details.get("format"),
        "contentType": payload.get("contentType"),
        "momentType": payload.get("type"),
        "prompt": payload.get("prompt") or row.get("prompt"),
        "promptHi": payload.get("promptHi"),
        "options": normalized_options,
        "tags": payload.get("tags") or [],
        "scoringMode": payload.get("scoringMode"),
        "promptImageKey": payload.get("promptImageKey"),
        "promptImageUrl": _review_url(payload.get("promptImageKey")),
        "promptVideoUrl": payload.get("promptVideoUrl"),
        "topicId": payload.get("topicId"),
        "topicKey": payload.get("topicKey"),
        "topicName": payload.get("topicName") or (topic.get("topic_name") if topic else None),
        "topicStatus": topic.get("topic_status") if topic else None,
        "generationBatchId": str(row["generation_run_id"]) if row.get("generation_run_id") else payload.get("generationBatchId"),
        "conceptKey": payload.get("conceptKey"),
        "conceptId": payload.get("contentConceptId"),
        "overallQualityScore": score,
        "dimensions": details_dimensions(details),
        "verificationStatus": details.get("verificationStatus") or payload.get("verificationStatus"),
        "sourceReferences": sources,
        "explanation": payload.get("explanation"),
        "duplicateDetection": duplicate_summary(details, row.get("reason")),
        "rejectionReasons": list(details.get("rejectionReasons") or []) or [row.get("reason")],
        "suggestedImprovements": list(details.get("suggestedImprovements") or []),
        "outcome": details.get("outcome"),
        "reason": row.get("reason"),
        "payload": payload,
        "details": details,
        "createdAt": iso(row.get("created_at")),
    }


def quality_on_100(value: float | None) -> float | None:
    if value is None:
        return None
    value = float(value)
    return round(value * 100, 2) if value <= 1 else round(value, 2)


def count_by(items: list[str]) -> dict[str, int]:
    return dict(Counter(items))
