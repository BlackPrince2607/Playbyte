from datetime import UTC, datetime

from app.modules.leaderboard.daily import (
    daily_day_end,
    daily_day_start,
    daily_game_keys,
    share_tier,
)
from app.modules.leaderboard.daily_categories import BLOCKED_DAILY_PREFIXES, DAILY_CATEGORY_POOLS


def test_daily_day_bounds_midnight_ist() -> None:
    # 15:30 UTC is 21:00 IST on 4 May, still the same Daily Arena day.
    now = datetime(2026, 5, 4, 15, 30, tzinfo=UTC)
    start = daily_day_start(now)
    end = daily_day_end(now)
    assert start == datetime(2026, 5, 3, 18, 30, tzinfo=UTC)
    assert end == datetime(2026, 5, 4, 18, 30, tzinfo=UTC)


def test_daily_day_rolls_at_midnight_ist() -> None:
    before = datetime(2026, 5, 4, 18, 29, 59, tzinfo=UTC)
    at_midnight = datetime(2026, 5, 4, 18, 30, tzinfo=UTC)
    assert daily_day_start(before) == datetime(2026, 5, 3, 18, 30, tzinfo=UTC)
    assert daily_day_end(before) == at_midnight
    assert daily_day_start(at_midnight) == at_midnight
    assert daily_day_end(at_midnight) == datetime(2026, 5, 5, 18, 30, tzinfo=UTC)


def test_daily_categories_are_quiz_only() -> None:
    assert set(DAILY_CATEGORY_POOLS) == {
        "trivia",
        "emoji",
        "movies",
        "music",
        "cricket",
        "football",
        "sports",
        "india",
        "science",
        "mythology",
        "food",
        "world",
    }
    keys = daily_game_keys()
    assert "fact_fake" in keys
    assert "guess_cricket" in keys
    assert "emoji_song" in keys
    for key in keys:
        assert not any(key.startswith(prefix) or key == prefix for prefix in BLOCKED_DAILY_PREFIXES)


def test_share_tier_generous() -> None:
    assert share_tier(1, 24) == "top1"
    assert share_tier(2, 24) == "top5"
    assert share_tier(3, 24) in {"top5", "top10"}
    assert share_tier(20, 24) is None
    assert share_tier(None, 24) is None
    assert share_tier(1, 0) is None
