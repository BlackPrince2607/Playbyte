"""Load, cache, persist, audit and roll back runtime configuration."""

from __future__ import annotations

import json
import time
from copy import deepcopy
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.modules.runtime_config.defaults import default_config
from app.modules.runtime_config.validate import RuntimeConfigError, validate_config

CACHE_TTL_SECONDS = 15.0

_cache: dict[str, Any] | None = None
_cache_revision = 0
_cache_source = "defaults"
_cache_loaded_at = 0.0
_tables_available: bool | None = None


def reset_runtime_config_cache() -> None:
    global _cache, _cache_revision, _cache_source, _cache_loaded_at, _tables_available
    _cache = None
    _cache_revision = 0
    _cache_source = "defaults"
    _cache_loaded_at = 0.0
    _tables_available = None


def _quality_env_overlay(cfg: dict[str, Any]) -> None:
    import json
    import os

    raw_weights = os.environ.get("CONTENT_QUALITY_WEIGHTS", "").strip()
    if raw_weights:
        try:
            parsed = json.loads(raw_weights)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            for key in cfg["quality"]["weights"]:
                if key in parsed:
                    try:
                        cfg["quality"]["weights"][key] = max(0.0, float(parsed[key]))
                    except (TypeError, ValueError):
                        pass
    for env_name, field in (
        ("CONTENT_QUALITY_APPROVE_THRESHOLD", "approveThreshold"),
        ("CONTENT_QUALITY_REVIEW_THRESHOLD", "reviewThreshold"),
    ):
        raw = os.environ.get(env_name)
        if raw is None or not str(raw).strip():
            continue
        try:
            cfg["quality"][field] = float(raw)
        except (TypeError, ValueError):
            pass
    if cfg["quality"]["reviewThreshold"] > cfg["quality"]["approveThreshold"]:
        cfg["quality"]["reviewThreshold"] = cfg["quality"]["approveThreshold"]


def _env_overlay(cfg: dict[str, Any], *, include_document_fields: bool = True) -> dict[str, Any]:
    settings = get_settings()
    overlay = deepcopy(cfg)
    if include_document_fields:
        raw_disabled = getattr(settings, "disabled_categories", None)
        if isinstance(raw_disabled, str):
            overlay["visibility"]["disabledCategories"] = [part.strip() for part in raw_disabled.split(",") if part.strip()]
        _quality_env_overlay(overlay)
    if not bool(getattr(settings, "online_matchmaking_enabled", True)):
        overlay["flags"]["matchmakingEnabled"] = False
    return overlay


def current_config() -> dict[str, Any]:
    if _cache is None:
        return validate_config(_env_overlay(default_config()))
    cfg = deepcopy(_cache)
    if _cache_source != "database":
        return validate_config(_env_overlay(cfg))
    return validate_config(_env_overlay(cfg, include_document_fields=False))


def current_meta() -> dict[str, Any]:
    return {
        "revision": _cache_revision,
        "source": _cache_source,
        "cached": _cache is not None,
        "tablesAvailable": bool(_tables_available),
    }


def public_config() -> dict[str, Any]:
    cfg = current_config()
    return {
        "configRevision": _cache_revision,
        "disabledCategories": list(cfg["visibility"]["disabledCategories"]),
        "disabledGames": list(cfg["visibility"]["disabledGames"]),
        "flags": {
            "feedEnabled": cfg["flags"]["feedEnabled"] and not cfg["flags"]["maintenanceMode"],
            "gamesEnabled": cfg["flags"]["gamesEnabled"] and not cfg["flags"]["maintenanceMode"],
            "dailyFeaturedEnabled": cfg["flags"]["dailyFeaturedEnabled"],
            "maintenanceMode": cfg["flags"]["maintenanceMode"],
            "matchmakingEnabled": cfg["flags"]["matchmakingEnabled"],
        },
        "feed": dict(cfg["feed"]),
        "languages": dict(cfg["languages"]),
        "games": {
            "defaultDifficulty": cfg["games"]["defaultDifficulty"],
            "difficultyByGame": dict(cfg["games"]["difficultyByGame"]),
        },
    }


async def _table_exists(session: AsyncSession) -> bool:
    global _tables_available
    if _tables_available is not None:
        return _tables_available
    try:
        found = await session.scalar(text("SELECT to_regclass('public.runtime_config')"))
        _tables_available = bool(found)
    except Exception:
        _tables_available = False
    return bool(_tables_available)


async def refresh_runtime_config(session: AsyncSession | None = None, *, force: bool = False) -> dict[str, Any]:
    global _cache, _cache_revision, _cache_source, _cache_loaded_at
    now = time.monotonic()
    if not force and _cache is not None and now - _cache_loaded_at < CACHE_TTL_SECONDS:
        return current_config()

    payload = _env_overlay(default_config())
    revision = 0
    source = "defaults"
    if session is not None and await _table_exists(session):
        row = (
            await session.execute(text("SELECT revision, payload FROM runtime_config WHERE id = 1"))
        ).mappings().first()
        if row and row["payload"] is not None:
            raw = row["payload"]
            if isinstance(raw, str):
                raw = json.loads(raw)
            if isinstance(raw, dict):
                payload = _env_overlay(validate_config(raw), include_document_fields=False)
                revision = int(row["revision"] or 0)
                source = "database"
    try:
        validated = validate_config(payload)
    except RuntimeConfigError:
        validated = validate_config(_env_overlay(default_config()))
        source = "defaults"
        revision = 0
    _cache = validated
    _cache_revision = revision
    _cache_source = source
    _cache_loaded_at = now
    return current_config()


async def save_runtime_config(
    session: AsyncSession,
    payload: dict[str, Any],
    *,
    actor_id: UUID | None,
    reason: str,
) -> dict[str, Any]:
    if not await _table_exists(session):
        raise RuntimeConfigError("runtime_config tables are not installed")
    validated = validate_config(payload)
    current = (
        await session.execute(text("SELECT revision, payload FROM runtime_config WHERE id = 1"))
    ).mappings().first()
    next_revision = int(current["revision"] or 0) + 1 if current else 1
    stored = dict(validated)
    if stored.get("generationBudget") == default_config()["generationBudget"]:
        # Earlier releases reject unknown sections, so keep a code rollback safe.
        stored.pop("generationBudget")
    encoded = json.dumps(stored)
    if current:
        await session.execute(
            text(
                """
                UPDATE runtime_config
                SET revision = :revision, payload = CAST(:payload AS jsonb), updated_at = now(), updated_by = :actor
                WHERE id = 1
                """
            ),
            {"revision": next_revision, "payload": encoded, "actor": str(actor_id) if actor_id else None},
        )
    else:
        await session.execute(
            text(
                """
                INSERT INTO runtime_config (id, revision, payload, updated_by)
                VALUES (1, :revision, CAST(:payload AS jsonb), :actor)
                """
            ),
            {"revision": next_revision, "payload": encoded, "actor": str(actor_id) if actor_id else None},
        )
    await session.execute(
        text(
            """
            INSERT INTO runtime_config_revisions (revision, payload, actor_id, reason)
            VALUES (:revision, CAST(:payload AS jsonb), :actor, :reason)
            """
        ),
        {
            "revision": next_revision,
            "payload": encoded,
            "actor": str(actor_id) if actor_id else None,
            "reason": reason[:200],
        },
    )
    await session.commit()
    reset_runtime_config_cache()
    await refresh_runtime_config(session, force=True)
    return {"revision": next_revision, "config": current_config(), "source": "database"}


async def list_runtime_config_history(session: AsyncSession, *, limit: int = 20) -> list[dict[str, Any]]:
    if not await _table_exists(session):
        return []
    rows = (
        await session.execute(
            text(
                """
                SELECT revision, payload, actor_id, reason, created_at
                FROM runtime_config_revisions
                ORDER BY revision DESC
                LIMIT :limit
                """
            ),
            {"limit": max(1, min(limit, 100))},
        )
    ).mappings().all()
    history = []
    for row in rows:
        payload = row["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        history.append(
            {
                "revision": int(row["revision"]),
                "payload": payload,
                "actorId": row["actor_id"],
                "reason": row["reason"],
                "createdAt": row["created_at"].isoformat() if row["created_at"] else None,
            }
        )
    return history


async def rollback_runtime_config(
    session: AsyncSession,
    *,
    revision: int,
    actor_id: UUID | None,
) -> dict[str, Any]:
    if not await _table_exists(session):
        raise RuntimeConfigError("runtime_config tables are not installed")
    row = (
        await session.execute(
            text("SELECT payload FROM runtime_config_revisions WHERE revision = :revision"),
            {"revision": revision},
        )
    ).mappings().first()
    if row is None:
        raise RuntimeConfigError(f"Revision {revision} was not found")
    payload = row["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict):
        raise RuntimeConfigError("Stored revision is invalid")
    return await save_runtime_config(
        session,
        payload,
        actor_id=actor_id,
        reason=f"rollback:{revision}",
    )
