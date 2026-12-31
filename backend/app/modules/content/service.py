import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgres.models import ContentItem, ContentPack
from app.modules.content.crowd import merge_crowd

PACK_ID_MAX = 80
LIVE_CONTENT_HOURS = 36


def item_to_json(i: ContentItem) -> dict:
    return {
        "id": i.id,
        "type": i.type,
        "schemaVersion": i.schema_version,
        "locale": i.locale,
        "categories": list(i.categories or []),
        "tags": list(i.tags or []),
        "difficulty": i.difficulty,
        "popularity": i.popularity,
        "answer": i.answer,
        "aliases": list(i.aliases or []),
        "attributes": i.attributes or {},
        "media": i.media or [],
        "facts": i.facts or [],
        "hints": list(i.hints or []),
        "distractorGroup": i.distractor_group,
        "source": i.source,
        "status": i.status,
        "version": i.version,
    }


def _pack_filter(pack_id: str, pack: ContentPack | None, locale: str | None = None, *, now: datetime | None = None):
    """WHERE clause for a pack; a pack id with no row means 'approved items of that type'.

    Locale is always applied so EN and HI packages never mix in one response.
    Explicit `locale` wins; otherwise the pack's locale; otherwise en-IN.
    """
    now = now or datetime.now(UTC)
    clauses = [
        ContentItem.status == "approved",
        or_(ContentItem.expires_at.is_(None), ContentItem.expires_at > now),
        or_(~ContentItem.tags.contains(["live"]), ContentItem.updated_at >= now - timedelta(hours=LIVE_CONTENT_HOURS)),
    ]
    if pack is None:
        clauses.append(ContentItem.type == pack_id)
    else:
        clauses.append(ContentItem.type.in_(list(pack.types)))
        if pack.categories:
            clauses.append(ContentItem.categories.overlap(list(pack.categories)))
    chosen = locale or (pack.locale if pack else None) or "en-IN"
    clauses.append(ContentItem.locale == chosen)
    return clauses


def compute_etag(
    pack_id: str,
    count: int,
    max_updated: datetime | None,
    version_sum: int,
    pack_updated: datetime | None,
    locale: str | None = None,
) -> str:
    from app.modules.content.verification import RULE_VERSION

    raw = f"{pack_id}|{locale or '-'}|{count}|{max_updated.isoformat() if max_updated else '-'}|{version_sum}|{pack_updated.isoformat() if pack_updated else '-'}|{RULE_VERSION}"
    return '"' + hashlib.sha256(raw.encode()).hexdigest()[:32] + '"'


async def pack_etag(
    session: AsyncSession, pack_id: str, locale: str | None = None, *, now: datetime | None = None
) -> tuple[str, ContentPack | None] | None:
    """Cheap aggregate ETag so revalidation (If-None-Match) never loads the items."""
    pack = await session.get(ContentPack, pack_id)
    if pack is not None and pack.status != "enabled":
        return None
    where = _pack_filter(pack_id, pack, locale, now=now)
    row = (
        await session.execute(
            select(func.count(), func.max(ContentItem.updated_at), func.coalesce(func.sum(ContentItem.version), 0)).where(*where)
        )
    ).one()
    count, max_updated, version_sum = int(row[0] or 0), row[1], int(row[2] or 0)
    if count == 0:
        return None
    return compute_etag(pack_id, count, max_updated, version_sum, pack.updated_at if pack else None, locale), pack


def prefer_live_items(rows: list[ContentItem], *, now: datetime | None = None, minimum: int = 8) -> list[ContentItem]:
    """When a fresh live set can fill a game, serve that set instead of the old pack."""
    now = now or datetime.now(UTC)
    live: list[ContentItem] = []
    kept: list[ContentItem] = []
    for row in rows:
        tags = list(row.tags or [])
        updated = row.updated_at
        if updated is not None and updated.tzinfo is None:
            updated = updated.replace(tzinfo=UTC)
        fresh_live = "live" in tags and updated is not None and (now - updated).total_seconds() <= LIVE_CONTENT_HOURS * 3600
        if "live" in tags and not fresh_live:
            continue
        kept.append(row)
        if fresh_live:
            live.append(row)
    if len(live) >= minimum:
        return live
    return kept


async def load_pack(
    session: AsyncSession, pack_id: str, pack: ContentPack | None, locale: str | None = None, *, now: datetime | None = None
) -> list[dict]:
    import logging

    from app.common.errors import AppError
    from app.modules.content.reference_packs import (
        FACTUAL_REFERENCE_TYPES,
        ReferencePackError,
        ensure_reference_packs,
    )
    from app.modules.content.verification import game_item_deliverable

    now = now or datetime.now(UTC)
    chosen = locale or (pack.locale if pack else None) or "en-IN"
    needs_reference = pack_id in FACTUAL_REFERENCE_TYPES or (
        pack is not None and any(item_type in FACTUAL_REFERENCE_TYPES for item_type in pack.types)
    )
    if needs_reference:
        try:
            ensure_reference_packs()
        except ReferencePackError as exc:
            raise AppError("reference_unavailable", str(exc), 503) from exc
    limit = pack.max_items if pack else 2000
    rows = list(
        await session.scalars(
            select(ContentItem).where(*_pack_filter(pack_id, pack, locale, now=now)).order_by(ContentItem.id).limit(limit)
        )
    )
    payload = [item_to_json(i) for i in prefer_live_items(rows, now=now)]
    peers = [item_to_json(i) for i in rows]
    delivered = [item for item in payload if game_item_deliverable(item, peers=peers)]
    if rows and not delivered:
        logging.getLogger("maja.content").error(
            "pack_delivery_empty pack=%s locale=%s approved=%s",
            pack_id,
            chosen,
            len(rows),
        )
    return delivered


async def upsert_items(session: AsyncSession, items: list[dict], *, outcomes: list[dict] | None = None) -> int:
    """Upserts validated items (camelCase dicts from validate_item). Bumps version on change.

    `outcomes`, when given, receives the status each item was stored with.
    """
    if not items:
        return 0
    from app.modules.content.verification import prefetch_evidence

    await prefetch_evidence(*((it.get("source") or {}).get("evidence") if isinstance(it.get("source"), dict) else None
                              for it in items))
    now = datetime.now(UTC)
    choice_ids = [it["id"] for it in items if it["type"] == "choice_pair"]
    existing: dict[str, dict] = {}
    if choice_ids:
        # Same lock order as analytics vote ingestion, so a live tally is never overwritten by a stale read.
        rows = await session.execute(
            select(ContentItem.id, ContentItem.attributes)
            .where(ContentItem.id.in_(choice_ids))
            .order_by(ContentItem.id)
            .with_for_update()
        )
        existing = {row[0]: row[1] or {} for row in rows}
    from app.modules.content.verification import publication_block, verify_game_item

    peers = [dict(it) for it in items]
    stored_peers = list(
        await session.scalars(
            select(ContentItem).where(ContentItem.type.in_({str(it.get("type")) for it in items if str(it.get("type", "")).startswith("emoji")}))
        )
    ) if any(str(it.get("type", "")).startswith("emoji") for it in items) else []
    peer_rows = peers + [
        {"id": row.id, "type": row.type, "locale": row.locale, "answer": row.answer, "aliases": list(row.aliases or [])}
        for row in stored_peers
        if row.id not in {it["id"] for it in items}
    ]
    existing_rows = {
        row.id: row
        for row in await session.scalars(select(ContentItem).where(ContentItem.id.in_([it["id"] for it in items])))
    }
    for it in items:
        attributes = merge_crowd(it["attributes"], existing.get(it["id"]))
        verification = verify_game_item({**it, "attributes": attributes}, peers=peer_rows)
        source = dict(it["source"]) if isinstance(it.get("source"), dict) else {}
        source["verification"] = verification.to_dict()
        status = it["status"]
        if status == "approved" and publication_block(verification):
            previous = existing_rows.get(it["id"])
            unchanged = (
                previous is not None
                and previous.status == "approved"
                and previous.answer == it["answer"]
                and list(previous.aliases or []) == list(it["aliases"] or [])
                and (previous.facts or []) == (it["facts"] or [])
                and (previous.attributes or {}) == attributes
            )
            # Content that was already approved and is unchanged stays available for
            # the existing inventory audit. New or changed content waits as a draft.
            if not unchanged:
                status = "draft"
        values = {
            "id": it["id"],
            "type": it["type"],
            "schema_version": it["schemaVersion"],
            "locale": it["locale"],
            "categories": it["categories"],
            "tags": it["tags"],
            "difficulty": it["difficulty"],
            "popularity": it["popularity"],
            "answer": it["answer"],
            "aliases": it["aliases"],
            "attributes": attributes,
            "media": it["media"],
            "facts": it["facts"],
            "hints": it["hints"],
            "distractor_group": it["distractorGroup"],
            "source": source,
            "status": status,
            "version": it["version"],
            "updated_at": now,
        }
        if isinstance(it.get("contentConceptId"), str) and it["contentConceptId"]:
            values["content_concept_id"] = it["contentConceptId"]
        stmt = insert(ContentItem).values(**values)
        update = {k: stmt.excluded[k] for k in values if k != "id"}
        update["version"] = func.greatest(ContentItem.version + 1, stmt.excluded.version)
        await session.execute(stmt.on_conflict_do_update(index_elements=[ContentItem.id], set_=update))
        if outcomes is not None:
            outcomes.append({"id": it["id"], "status": status, "reason": publication_block(verification)})
    return len(items)


async def upsert_pack(
    session: AsyncSession,
    pack_id: str,
    title: str,
    types: list[str],
    categories: list[str],
    locale: str | None,
    max_items: int,
    status: str,
) -> None:
    values = {
        "id": pack_id,
        "title": title,
        "types": types,
        "categories": categories,
        "locale": locale,
        "max_items": max_items,
        "status": status,
        "updated_at": datetime.now(UTC),
    }
    stmt = insert(ContentPack).values(**values)
    await session.execute(
        stmt.on_conflict_do_update(index_elements=[ContentPack.id], set_={k: stmt.excluded[k] for k in values if k != "id"})
    )
