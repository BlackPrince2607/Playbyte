"""Configurable mini-game inventory policy, per pack and language."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

POLICY_PATH = Path(__file__).with_name("game_inventory_policy.json")
LOCALES = ("en-IN", "hi-IN")
POLICY_KEYS = ("min", "target", "max", "batchSize", "cooldownHours")


class GamePolicyError(RuntimeError):
    """Inventory policy is missing or invalid."""


def _policy_path() -> Path:
    override = os.environ.get("MAJA_GAME_INVENTORY_POLICY", "").strip()
    return Path(override) if override else POLICY_PATH


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise GamePolicyError(f"{label} must be a positive integer")
    return value


def _normalize(raw: dict[str, Any], label: str) -> dict[str, int]:
    policy = {key: _positive_int(raw.get(key), f"{label}.{key}") for key in POLICY_KEYS}
    if not policy["min"] <= policy["target"] <= policy["max"]:
        raise GamePolicyError(f"{label}: require min <= target <= max")
    if policy["batchSize"] > policy["max"]:
        raise GamePolicyError(f"{label}: batchSize cannot exceed max")
    return policy


@lru_cache(maxsize=4)
def load_game_policy(path: str | None = None) -> dict[str, Any]:
    policy_path = Path(path) if path else _policy_path()
    try:
        data = json.loads(policy_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GamePolicyError(f"Game inventory policy could not be read: {policy_path}") from exc
    if not isinstance(data, dict):
        raise GamePolicyError("Game inventory policy must be an object")
    defaults = _normalize(data.get("defaults") if isinstance(data.get("defaults"), dict) else {}, "defaults")
    packs_raw = data.get("packs") if isinstance(data.get("packs"), dict) else {}
    locales_raw = data.get("locales") if isinstance(data.get("locales"), dict) else {}
    packs: dict[str, dict[str, dict[str, int]]] = {}
    for pack_id, pack_policy in packs_raw.items():
        if not isinstance(pack_policy, dict):
            raise GamePolicyError(f"{pack_id}: pack policy must be an object")
        merged = {**defaults, **{key: pack_policy[key] for key in POLICY_KEYS if key in pack_policy}}
        packs[str(pack_id)] = {}
        locale_overrides = locales_raw.get(pack_id) if isinstance(locales_raw.get(pack_id), dict) else {}
        for locale in LOCALES:
            override = locale_overrides.get(locale) if isinstance(locale_overrides.get(locale), dict) else {}
            packs[str(pack_id)][locale] = _normalize({**merged, **override}, f"{pack_id}.{locale}")
    interval = data.get("checkIntervalHours", 2)
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or interval <= 0:
        raise GamePolicyError("checkIntervalHours must be positive")
    return {"defaults": defaults, "packs": packs, "checkIntervalHours": float(interval), "path": str(policy_path)}


def reset_game_policy_cache() -> None:
    load_game_policy.cache_clear()


def policy_for(pack_id: str, locale: str = "en-IN") -> dict[str, int]:
    catalog = load_game_policy()
    pack = catalog["packs"].get(pack_id)
    if pack and locale in pack:
        return dict(pack[locale])
    return dict(catalog["defaults"])


def pack_policy_table() -> dict[str, dict[str, int]]:
    """English policy snapshot used by older inventory callers."""
    catalog = load_game_policy()
    return {pack_id: dict(locales["en-IN"]) for pack_id, locales in catalog["packs"].items()}
