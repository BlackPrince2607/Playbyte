"""Backend-owned reviewed reference packs used for factual verification.

Railway builds only the backend directory, so these files live inside the
deployment artifact. Mobile bundled packs remain an offline fallback and must
match this canonical copy; they are not read by the API.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from app.modules.content.validation import validate_items

log = logging.getLogger("maja.content.reference_packs")

REFERENCE_ROOT = Path(__file__).resolve().parents[3] / "reference_packs"

REQUIRED_PACKS = (
    "flag",
    "indian_state",
    "food",
    "landmark",
    "emoji_movie",
    "emoji_phrase",
    "emoji_word",
    "emoji_song",
    "emoji_cricket",
    "emoji_football",
    "emoji_mythology",
    "cricketer",
    "footballer",
    "myth_figure",
    "word_group",
    "fact",
    "choice_pair",
    "spot_pair",
)

RESERVE_PACKS = ("emoji_cricket", "emoji_football", "emoji_mythology")

FACTUAL_REFERENCE_TYPES = frozenset(
    {"flag", "food", "landmark", "indian_state", "cricketer", "footballer", "myth_figure", "word_group", "fact"}
)


class ReferencePackError(RuntimeError):
    """A required reviewed pack is missing or invalid."""


_CACHE: dict[str, Any] | None = None


def reset_reference_cache() -> None:
    global _CACHE
    _CACHE = None


def pack_path(pack_id: str, locale: str, *, reserve: bool = False) -> Path:
    hindi = locale.lower().startswith("hi")
    if reserve:
        folder = REFERENCE_ROOT / "reserve" / "hi" if hindi else REFERENCE_ROOT / "reserve"
    else:
        folder = REFERENCE_ROOT / "hi" if hindi else REFERENCE_ROOT
    return folder / f"{pack_id}.json"


def _read_pack(path: Path, pack_id: str, locale: str) -> list[dict[str, Any]]:
    if not path.is_file():
        raise ReferencePackError(f"Required reference pack is unavailable: {path.as_posix()}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReferencePackError(f"Reference pack could not be read: {path.as_posix()}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ReferencePackError(f"{path.as_posix()}: expected an object with an items array")
    if data.get("packId") != pack_id:
        raise ReferencePackError(f"{path.as_posix()}: packId must equal {pack_id}")
    raw_items = [item for item in data["items"] if isinstance(item, dict)]
    _valid, errors = validate_items(raw_items)
    if errors:
        raise ReferencePackError(f"{path.as_posix()}: {errors[0]}")
    hindi = locale.lower().startswith("hi")
    seen: set[str] = set()
    for item in raw_items:
        item_id = str(item.get("id") or "")
        item_locale = str(item.get("locale") or "")
        if not item_id:
            raise ReferencePackError(f"{path.as_posix()}: item is missing an id")
        if item_id in seen:
            raise ReferencePackError(f"{path.as_posix()}: duplicate id {item_id}")
        seen.add(item_id)
        if hindi and not item_locale.lower().startswith("hi"):
            raise ReferencePackError(f"{path.as_posix()}: {item_id} is not a Hindi item")
        if not hindi and item_locale.lower().startswith("hi"):
            raise ReferencePackError(f"{path.as_posix()}: {item_id} is not an English item")
        if hindi and not item_id.endswith(".hi"):
            raise ReferencePackError(f"{path.as_posix()}: Hindi item ids must end with .hi")
        if item.get("type") != pack_id:
            raise ReferencePackError(f"{path.as_posix()}: {item_id} type does not match {pack_id}")
    return raw_items


def load_reference_catalog(*, force: bool = False) -> dict[str, Any]:
    """Load and validate every required English and Hindi reference pack."""
    global _CACHE
    if _CACHE is not None and not force:
        return _CACHE
    packs: dict[str, dict[str, list[dict[str, Any]]]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    counts: dict[str, dict[str, int]] = {}
    for pack_id in REQUIRED_PACKS:
        packs[pack_id] = {}
        counts[pack_id] = {}
        for locale in ("en-IN", "hi-IN"):
            items = _read_pack(pack_path(pack_id, locale), pack_id, locale)
            packs[pack_id][locale] = items
            counts[pack_id][locale] = len(items)
            for item in items:
                item_id = str(item["id"])
                if item_id in by_id:
                    raise ReferencePackError(f"Duplicate reference item id: {item_id}")
                by_id[item_id] = item
        if pack_id in RESERVE_PACKS:
            for locale in ("en-IN", "hi-IN"):
                reserve = _read_pack(pack_path(pack_id, locale, reserve=True), pack_id, locale)
                packs[pack_id][locale] = [*packs[pack_id][locale], *reserve]
                counts[pack_id][f"{locale}+reserve"] = len(reserve)
                for item in reserve:
                    item_id = str(item["id"])
                    if item_id in by_id:
                        raise ReferencePackError(f"Duplicate reference item id: {item_id}")
                    by_id[item_id] = item
    catalog = {"root": str(REFERENCE_ROOT), "packs": packs, "byId": by_id, "counts": counts}
    _CACHE = catalog
    return catalog


def ensure_reference_packs() -> dict[str, Any]:
    """Fail visibly when the deployment artifact is missing reviewed packs."""
    try:
        catalog = load_reference_catalog()
    except ReferencePackError:
        log.exception("Reviewed reference packs are unavailable")
        raise
    missing = [
        f"{pack_id}:{locale}"
        for pack_id, locales in catalog["counts"].items()
        for locale, count in locales.items()
        if not str(locale).endswith("+reserve") and count < 1
    ]
    if missing:
        raise ReferencePackError("Required reference packs are empty: " + ", ".join(missing))
    return catalog


def reference_item(item_id: str) -> dict[str, Any] | None:
    catalog = ensure_reference_packs()
    item = catalog["byId"].get(item_id)
    return dict(item) if isinstance(item, dict) else None


def reference_fact_pairs(item_id: str, locale: str) -> list[tuple[str, bool]]:
    """Statements from the language-specific reviewed fact pack."""
    ensure_reference_packs()
    item = reference_item(item_id)
    if item is None or item.get("type") != "fact":
        return []
    item_locale = str(item.get("locale") or "")
    wants_hindi = locale.lower().startswith("hi")
    if wants_hindi != item_locale.lower().startswith("hi"):
        return []
    return [
        (str(fact.get("text") or ""), bool(fact.get("isTrue")))
        for fact in item.get("facts") or []
        if isinstance(fact, dict) and isinstance(fact.get("isTrue"), bool)
    ]


def english_fact_pairs_for_hindi(item_id: str) -> list[tuple[str, bool]]:
    """English reviewed statements paired with a Hindi fact item."""
    if not item_id.endswith(".hi"):
        return []
    return reference_fact_pairs(item_id[: -len(".hi")], "en-IN")


def reference_status() -> dict[str, Any]:
    try:
        catalog = ensure_reference_packs()
    except ReferencePackError as exc:
        return {"ok": False, "root": str(REFERENCE_ROOT), "error": str(exc)}
    return {
        "ok": True,
        "root": catalog["root"],
        "packs": catalog["counts"],
        "items": len(catalog["byId"]),
    }
