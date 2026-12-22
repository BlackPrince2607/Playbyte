"""Prepared mini-game questions published by the scheduled content refresh.

The reserve is written and validated ahead of time. Each refresh upserts it so the
server packs for small emoji games already contain extra questions before a player
has seen the original set.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.modules.content.quality import evaluate_game_item
from app.modules.content.validation import validate_items

ROOT = Path(__file__).resolve().parents[3]
RESERVE_DIR = ROOT / "apps" / "mobile" / "src" / "game" / "content" / "packs" / "reserve"
PACK_DIR = ROOT / "apps" / "mobile" / "src" / "game" / "content" / "packs"

RESERVE_PACKS = ("emoji_cricket", "emoji_football", "emoji_mythology")
MIN_PACK_ITEMS = 24


def _load(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError(f"{path}: expected an items array")
    return items


def reserve_paths() -> list[Path]:
    paths: list[Path] = []
    for pack in RESERVE_PACKS:
        paths.append(RESERVE_DIR / f"{pack}.json")
        paths.append(RESERVE_DIR / "hi" / f"{pack}.json")
    return paths


def _emoji(item: dict[str, Any]) -> str:
    for media in item.get("media") or []:
        if isinstance(media, dict) and media.get("kind") == "emoji":
            return str(media.get("value") or "").strip()
    return ""


def prepared_reserve_items() -> tuple[list[dict[str, Any]], list[str]]:
    """Return reserve items that pass validation, plus rejection reasons."""
    accepted: list[dict[str, Any]] = []
    rejected: list[str] = []
    seen_ids: set[str] = set()

    for path in reserve_paths():
        raw = _load(path)
        items, errors = validate_items(raw)
        rejected.extend(f"{path.name}: {error}" for error in errors)
        hindi = path.parent.name == "hi"
        pack = path.stem
        base_path = (PACK_DIR / "hi" / f"{pack}.json") if hindi else (PACK_DIR / f"{pack}.json")
        base = _load(base_path)
        base_answers = {str(item.get("answer") or "").strip().casefold() for item in base}
        base_emoji = {_emoji(item) for item in base}
        reserve_answers: set[str] = set()
        reserve_emoji: set[str] = set()

        for item in items:
            item_id = str(item.get("id") or "")
            answer = str(item.get("answer") or "").strip()
            emoji = _emoji(item)
            problems = list(evaluate_game_item(item))
            if item.get("type") != pack:
                problems.append("type does not match pack")
            if item.get("status", "approved") != "approved":
                problems.append("not approved")
            if not emoji:
                problems.append("missing emoji clue")
            if not answer:
                problems.append("missing answer")
            if item_id in seen_ids:
                problems.append("duplicate id")
            if answer.casefold() in base_answers or answer.casefold() in reserve_answers:
                problems.append("duplicate answer")
            if emoji and (emoji in base_emoji or emoji in reserve_emoji):
                problems.append("duplicate emoji clue")
            locale = str(item.get("locale") or "")
            if hindi and not locale.startswith("hi"):
                problems.append("Hindi reserve item needs locale hi-IN")
            if not hindi and locale.startswith("hi"):
                problems.append("English reserve item has Hindi locale")
            if problems:
                rejected.append(f"{item_id}: {', '.join(dict.fromkeys(problems))}")
                continue
            seen_ids.add(item_id)
            reserve_answers.add(answer.casefold())
            reserve_emoji.add(emoji)
            accepted.append(item)

        combined = len(base) + sum(1 for item in accepted if item.get("type") == pack and str(item.get("locale") or "").startswith("hi") == hindi)
        if combined < MIN_PACK_ITEMS:
            rejected.append(f"{pack} {'hi' if hindi else 'en'}: only {combined} prepared items, need {MIN_PACK_ITEMS}")

    return accepted, rejected
