"""Backend reference packs must ship with the API and verify both languages."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from app.modules.content.game_inventory import PACK_POLICY, reference_inventory
from app.modules.content.reference_packs import (
    REFERENCE_ROOT,
    REQUIRED_PACKS,
    ReferencePackError,
    ensure_reference_packs,
    pack_path,
    reset_reference_cache,
)
from app.modules.content.verification import VERIFIED, game_item_deliverable, verify_game_item

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
MOBILE_PACKS = REPO / "apps" / "mobile" / "src" / "game" / "content" / "packs"
FACTUAL = ("flag", "indian_state", "food", "landmark", "cricketer", "footballer", "myth_figure", "word_group", "fact")


def test_reference_packs_live_inside_the_backend_artifact() -> None:
    dockerfile = (BACKEND / "Dockerfile").read_text(encoding="utf-8")
    railway = (BACKEND / "railway.toml").read_text(encoding="utf-8")
    assert "COPY . ." in dockerfile
    assert 'dockerfilePath = "Dockerfile"' in railway
    assert REFERENCE_ROOT == BACKEND / "reference_packs"
    catalog = ensure_reference_packs()
    assert catalog["root"] == str(REFERENCE_ROOT)
    for pack_id in REQUIRED_PACKS:
        assert pack_path(pack_id, "en-IN").is_file()
        assert pack_path(pack_id, "hi-IN").is_file()


def test_verification_does_not_read_mobile_bundled_packs() -> None:
    source = (BACKEND / "app" / "modules" / "content" / "verification.py").read_text(encoding="utf-8")
    assert "apps" not in source or "mobile" not in source
    assert "reference_packs" in source or "reference_item" in source


def test_english_factual_packs_verify_against_backend_references() -> None:
    catalog = ensure_reference_packs()
    for pack_id in FACTUAL:
        items = catalog["packs"][pack_id]["en-IN"]
        assert items
        for item in items:
            result = verify_game_item(item, peers=items)
            assert result.status == VERIFIED, f"{item['id']}: {result.status} {result.reason}"
            assert game_item_deliverable(item, peers=items)


def test_hindi_factual_packs_verify_against_hindi_references() -> None:
    catalog = ensure_reference_packs()
    for pack_id in FACTUAL:
        items = catalog["packs"][pack_id]["hi-IN"]
        english = {item["id"]: item for item in catalog["packs"][pack_id]["en-IN"]}
        assert items
        for item in items:
            assert item["id"].endswith(".hi")
            assert item["id"][: -len(".hi")] in english
            result = verify_game_item(item, peers=items)
            assert result.status == VERIFIED, f"{item['id']}: {result.status} {result.reason}"
            assert game_item_deliverable(item, peers=items)


def test_missing_reference_pack_fails_visibly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reset_reference_cache()
    monkeypatch.setattr("app.modules.content.reference_packs.REFERENCE_ROOT", tmp_path)
    with pytest.raises(ReferencePackError, match="unavailable"):
        ensure_reference_packs()
    flag = json.loads((BACKEND / "reference_packs" / "flag.json").read_text(encoding="utf-8"))["items"][0]
    result = verify_game_item(flag)
    assert result.status != VERIFIED
    assert "reference-pack-unavailable" in result.reason
    monkeypatch.undo()
    reset_reference_cache()
    ensure_reference_packs()


def test_mobile_fallback_matches_backend_reference_packs() -> None:
    for pack_id in REQUIRED_PACKS:
        for relative in (f"{pack_id}.json", f"hi/{pack_id}.json"):
            backend = (BACKEND / "reference_packs" / relative).read_bytes()
            mobile = (MOBILE_PACKS / relative).read_bytes()
            assert hashlib.sha256(backend).hexdigest() == hashlib.sha256(mobile).hexdigest(), relative
    for pack_id in ("emoji_cricket", "emoji_football", "emoji_mythology"):
        for relative in (f"reserve/{pack_id}.json", f"reserve/hi/{pack_id}.json"):
            backend = (BACKEND / "reference_packs" / relative).read_bytes()
            mobile = (MOBILE_PACKS / relative).read_bytes()
            assert hashlib.sha256(backend).hexdigest() == hashlib.sha256(mobile).hexdigest(), relative


def test_inventory_policy_covers_every_required_pack() -> None:
    inventory = reference_inventory()
    assert set(PACK_POLICY) == set(REQUIRED_PACKS)
    for pack_id, locales in inventory.items():
        assert locales["en-IN"]["reference"] >= PACK_POLICY[pack_id]["min"] or pack_id.startswith("emoji_")
        assert locales["hi-IN"]["reference"] == locales["en-IN"]["reference"] or pack_id in {
            "emoji_cricket",
            "emoji_football",
            "emoji_mythology",
        }
