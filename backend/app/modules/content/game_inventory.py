"""Shared mini-game inventory: reference counts, database counts, delivery and replenishment."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.postgres.models import (
    ContentItem,
    ContentItemExposure,
    GenerationRejection,
    GenerationRun,
)
from app.modules.content.game_policy import LOCALES, pack_policy_table
from app.modules.content.game_policy import policy_for as locale_policy
from app.modules.content.game_replenish import (
    CHECK_CATEGORY,
    RUN_PREFIX,
    generation_mode,
    inventory_health,
)
from app.modules.content.quality import evaluate_game_item
from app.modules.content.reference_packs import (
    REQUIRED_PACKS,
    RESERVE_PACKS,
    ensure_reference_packs,
    load_reference_catalog,
    reference_status,
)
from app.modules.content.service import item_to_json
from app.modules.content.verification import game_item_deliverable, verify_game_item

# Compatibility snapshot of the configurable per-pack policy.
PACK_POLICY: dict[str, dict[str, int]] = pack_policy_table()


def policy_for(pack_id: str, locale: str = "en-IN") -> dict[str, int]:
    return locale_policy(pack_id, locale)


def reference_inventory() -> dict[str, Any]:
    catalog = load_reference_catalog()
    report: dict[str, Any] = {}
    for pack_id in REQUIRED_PACKS:
        report[pack_id] = {}
        for locale in LOCALES:
            items = catalog["packs"][pack_id][locale]
            report[pack_id][locale] = {
                "reference": len(items),
                "ids": [str(item["id"]) for item in items],
            }
    return report


def _health(deliverable: int, minimum: int, target: int, reference_ok: bool) -> str:
    if not reference_ok:
        return "reference_unavailable"
    if deliverable <= 0:
        return "undeliverable"
    if deliverable < minimum:
        return "below_minimum"
    if deliverable < target:
        return "below_target"
    return "healthy"


async def game_inventory_report(session: AsyncSession | None = None) -> dict[str, Any]:
    refs = reference_status()
    catalog = None
    if refs.get("ok"):
        catalog = ensure_reference_packs()

    stored: dict[tuple[str, str], list[ContentItem]] = {}
    if session is not None:
        rows = list(
            await session.scalars(
                select(ContentItem).where(ContentItem.type.in_(list(REQUIRED_PACKS))).order_by(ContentItem.id)
            )
        )
        for row in rows:
            stored.setdefault((row.type, row.locale), []).append(row)

    packs: dict[str, Any] = {}
    shortages: list[dict[str, Any]] = []
    delivery_gaps: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for pack_id in REQUIRED_PACKS:
        packs[pack_id] = {"policy": policy_for(pack_id), "generationMode": generation_mode(pack_id), "locales": {}}
        for locale in LOCALES:
            reference_items = list((catalog or {}).get("packs", {}).get(pack_id, {}).get(locale, []))
            db_rows = stored.get((pack_id, locale), [])
            approved = [row for row in db_rows if row.status == "approved"]
            peers = [item_to_json(row) for row in approved]
            deliverable = [item for item in peers if game_item_deliverable(item, peers=peers)]
            approved_ids = {row.id for row in approved}
            approved_by_id = {item["id"]: item for item in peers}
            reference_ids = {str(item["id"]) for item in reference_items}
            missing = sorted(reference_ids - approved_ids)
            extra = sorted(approved_ids - reference_ids)
            stale = []
            for item in reference_items:
                stored_item = approved_by_id.get(item["id"])
                if stored_item is None:
                    continue
                if not game_item_deliverable(stored_item, peers=peers):
                    stale.append(item["id"])
                    continue
                if pack_id == "fact":
                    if stored_item.get("facts") != item.get("facts"):
                        stale.append(item["id"])
                elif stored_item.get("answer") != item.get("answer") or list(stored_item.get("aliases") or []) != list(item.get("aliases") or []):
                    stale.append(item["id"])
            reasons: dict[str, int] = {}
            for item in peers:
                if item in deliverable or item["id"] in {entry["id"] for entry in deliverable}:
                    continue
                decision = verify_game_item(item, peers=peers, fetch=lambda url: None)
                quality = evaluate_game_item(item)
                reason = decision.reason or decision.status
                if quality:
                    reason = ",".join(quality)
                reasons[reason] = reasons.get(reason, 0) + 1
                rejected.append(
                    {
                        "id": item["id"],
                        "packId": pack_id,
                        "locale": locale,
                        "status": decision.status,
                        "reason": reason,
                    }
                )
            policy = policy_for(pack_id, locale)
            now = datetime.now(UTC)
            expired = [
                row.id
                for row in db_rows
                if row.expires_at is not None and (row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)) <= now
            ]
            retired = [row.id for row in db_rows if row.status == "retired"]
            drafts = [row.id for row in db_rows if row.status == "draft"]
            available_items = [
                item
                for item in deliverable
                if item["id"] not in set(expired)
            ]
            health = _health(len(available_items), policy["min"], policy["target"], bool(refs.get("ok")))
            locale_report = {
                "reference": len(reference_items),
                "stored": len(db_rows),
                "approved": len(approved),
                "deliverable": len(deliverable),
                "available": len(available_items),
                "rejected": len(drafts) + max(0, len(approved) - len(deliverable)),
                "retired": len(retired),
                "expired": len(expired),
                "consumed": 0,
                "minimum": policy["min"],
                "target": policy["target"],
                "maximum": policy["max"],
                "batchSize": policy["batchSize"],
                "cooldownHours": policy["cooldownHours"],
                "missingReferenceIds": missing,
                "staleReferenceIds": sorted(set(stale)),
                "storedOutsideReference": extra,
                "verificationFailures": reasons,
                "health": health,
                "inventoryHealth": inventory_health(len(available_items), policy["min"]),
                "needsReplenishment": len(available_items) < policy["target"],
                "generationMode": generation_mode(pack_id),
                "answers": [str(item.get("answer") or "") for item in available_items],
                "ids": [str(item["id"]) for item in available_items],
            }
            packs[pack_id]["locales"][locale] = locale_report
            if health != "healthy":
                shortages.append({"packId": pack_id, "locale": locale, "health": health, **policy, "deliverable": len(deliverable)})
            if approved and not deliverable:
                delivery_gaps.append(
                    {
                        "packId": pack_id,
                        "locale": locale,
                        "approved": len(approved),
                        "deliverable": 0,
                        "reason": "database inventory exists but delivery verification returned zero",
                    }
                )

    checked_at = None
    if session is not None:
        checked_at = await _attach_generation_health(session, packs)

    return {
        "reference": refs,
        "packs": packs,
        "shortages": shortages,
        "deliveryGaps": delivery_gaps,
        "rejected": rejected[:200],
        "reservePacks": list(RESERVE_PACKS),
        "checkedAt": checked_at,
        "checkIntervalHours": 2,
    }


async def _attach_generation_health(session: AsyncSession, packs: dict[str, Any]) -> str | None:
    checked_at = None
    try:
        runs = list(
            await session.scalars(
                select(GenerationRun).where(GenerationRun.category.like("game:%")).order_by(GenerationRun.started_at.desc()).limit(2000)
            )
        )
        rejections = list(
            await session.scalars(select(GenerationRejection).order_by(GenerationRejection.created_at.desc()).limit(500))
        )
        exposures = list(
            await session.execute(
                select(ContentItem.type, ContentItem.locale, func.count())
                .join(ContentItemExposure, ContentItemExposure.content_item_id == ContentItem.id)
                .where(ContentItemExposure.exposure_status == "COMPLETED")
                .group_by(ContentItem.type, ContentItem.locale)
            )
        )
    except Exception:  # noqa: BLE001 — inventory counts remain available if generation tables are absent
        await session.rollback()
        return None

    consumed = {(row[0], row[1]): int(row[2]) for row in exposures}
    check_runs = [row for row in runs if row.category == CHECK_CATEGORY]
    if check_runs and check_runs[0].started_at:
        started = check_runs[0].started_at
        checked_at = (started if started.tzinfo else started.replace(tzinfo=UTC)).isoformat()

    reasons_by_pool: dict[tuple[str, str], dict[str, int]] = {}
    for row in rejections:
        category = str(row.category or "")
        if not category.startswith(RUN_PREFIX) or category == CHECK_CATEGORY:
            continue
        key = (category[len(RUN_PREFIX) :], str(row.language or ""))
        bucket = reasons_by_pool.setdefault(key, {})
        bucket[row.reason] = bucket.get(row.reason, 0) + 1

    latest: dict[tuple[str, str], GenerationRun] = {}
    for row in runs:
        category = str(row.category or "")
        if not category.startswith(RUN_PREFIX) or category == CHECK_CATEGORY:
            continue
        key = (category[len(RUN_PREFIX) :], str(row.language or ""))
        latest.setdefault(key, row)

    now = datetime.now(UTC)
    for pack_id, pack in packs.items():
        locales = pack.get("locales") if isinstance(pack, dict) else None
        if not isinstance(locales, dict):
            continue
        for locale, locale_report in locales.items():
            if not isinstance(locale_report, dict):
                continue
            locale_report["consumed"] = consumed.get((pack_id, locale), 0)
            locale_report["lastInventoryCheck"] = checked_at
            run = latest.get((pack_id, locale))
            failed = bool(run and run.status == "failed")
            available = int(locale_report.get("available") or 0)
            minimum = int(locale_report.get("minimum") or 0)
            locale_report["inventoryHealth"] = inventory_health(available, minimum, generation_failed=failed)
            if run is None:
                locale_report["lastGenerationAt"] = None
                locale_report["lastGenerationStatus"] = None
                locale_report["candidatesGenerated"] = 0
                locale_report["approvedGenerated"] = 0
                locale_report["rejectedGenerated"] = 0
                locale_report["generationFailure"] = None
                locale_report["nextEligibleAt"] = now.isoformat()
            else:
                started = run.started_at if run.started_at and run.started_at.tzinfo else (run.started_at.replace(tzinfo=UTC) if run.started_at else None)
                locale_report["lastGenerationAt"] = started.isoformat() if started else None
                locale_report["lastGenerationStatus"] = run.status
                locale_report["candidatesGenerated"] = int(run.candidates or 0)
                locale_report["approvedGenerated"] = int(run.published or 0)
                locale_report["rejectedGenerated"] = int(run.rejected or 0)
                locale_report["generationFailure"] = run.notes if run.status == "failed" else None
                cooldown = int(locale_report.get("cooldownHours") or 4)
                next_at = (started + timedelta(hours=cooldown)) if started else now
                locale_report["nextEligibleAt"] = next_at.isoformat()
            locale_report["rejectionReasons"] = reasons_by_pool.get((pack_id, locale), {})
    return checked_at


def items_to_add(report: dict[str, Any], catalog: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Approved reference items that are missing or stale in stored inventory."""
    catalog = catalog or ensure_reference_packs()
    wanted: list[dict[str, Any]] = []
    packs = report.get("packs") if isinstance(report.get("packs"), dict) else {}
    for pack_id in REQUIRED_PACKS:
        locales = packs.get(pack_id, {}).get("locales", {}) if isinstance(packs.get(pack_id), dict) else {}
        for locale in LOCALES:
            missing = set(locales.get(locale, {}).get("missingReferenceIds") or [])
            stale = set(locales.get(locale, {}).get("staleReferenceIds") or [])
            wanted_ids = missing | stale
            if not wanted_ids:
                continue
            for item in catalog["packs"][pack_id][locale]:
                if item["id"] in wanted_ids and item.get("status", "approved") == "approved":
                    wanted.append(item)
    return wanted


def replenishment_needed(report: dict[str, Any], pack_id: str, locale: str) -> bool:
    locale_report = report.get("packs", {}).get(pack_id, {}).get("locales", {}).get(locale, {})
    return bool(locale_report.get("needsReplenishment"))
