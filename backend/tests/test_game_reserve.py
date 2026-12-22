import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.content_gen.game_reserve import MIN_PACK_ITEMS, RESERVE_PACKS, prepared_reserve_items


def test_prepared_reserve_is_valid_and_fills_small_emoji_packs():
    items, rejected = prepared_reserve_items()
    assert rejected == []
    assert len(items) == len(RESERVE_PACKS) * 2 * 12
    ids = [item["id"] for item in items]
    assert len(ids) == len(set(ids))
    for pack in RESERVE_PACKS:
        for locale in ("en-IN", "hi-IN"):
            count = sum(1 for item in items if item["type"] == pack and item["locale"] == locale)
            assert count + 12 >= MIN_PACK_ITEMS
    for item in items:
        assert item["status"] == "approved"
        assert any(media.get("kind") == "emoji" and media.get("value") for media in item["media"])
        assert item["source"]["ref"] == "game-reserve"
