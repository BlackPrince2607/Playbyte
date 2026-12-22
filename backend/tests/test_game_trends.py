from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from app.modules.content.service import prefer_live_items
from app.modules.content.validation import validate_items
from scripts.content_gen.game_trends import live_choice_items


def _write_trends(folder: Path, slug: str, topics: list[str]) -> None:
    rows = ",\n".join(
        f'{{"trendId":"rss-{slug}-{i}","topic":"{topic}","expiresAt":"2026-12-21T00:00:00Z","source":"rss"}}'
        for i, topic in enumerate(topics)
    )
    (folder / f"{slug}.json").write_text(
        f'{{"category":"{slug}","trends":[{rows}]}}',
        encoding="utf-8",
    )


def test_live_choice_items_are_valid_and_current(tmp_path: Path) -> None:
    now = datetime(2026, 12, 19, tzinfo=UTC)
    topics = [f"India story number {i} stays in the news tonight" for i in range(16)]
    _write_trends(tmp_path, "cricket", topics[:8])
    _write_trends(tmp_path, "bollywood", topics[8:])
    items = live_choice_items(folder=tmp_path, now=now)
    valid, errors = validate_items(items)
    assert errors == []
    assert len(valid) >= 16
    assert all("live" in item["tags"] for item in valid)
    assert any(item["locale"] == "hi-IN" for item in valid)


def test_prefer_live_items_replaces_the_old_pack_when_the_live_set_is_full() -> None:
    now = datetime(2026, 12, 19, tzinfo=UTC)
    old = [SimpleNamespace(tags=[], updated_at=now) for _ in range(4)]
    live = [SimpleNamespace(tags=["live"], updated_at=now) for _ in range(8)]
    assert prefer_live_items([*old, *live], now=now) == live
    short = live[:3]
    kept = prefer_live_items([*old, *short], now=now)
    assert short[0] in kept
    assert len(kept) == 7
