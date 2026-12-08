from datetime import UTC, datetime

from app.modules.leaderboard.daily import share_tier, utc_day_end, utc_day_start


def test_utc_day_bounds() -> None:
    now = datetime(2026, 5, 4, 15, 30, tzinfo=UTC)
    start = utc_day_start(now)
    end = utc_day_end(now)
    assert start == datetime(2026, 5, 4, 0, 0, tzinfo=UTC)
    assert end == datetime(2026, 5, 5, 0, 0, tzinfo=UTC)


def test_share_tier_generous() -> None:
    assert share_tier(1, 24) == "top1"
    assert share_tier(2, 24) == "top5"
    assert share_tier(3, 24) in {"top5", "top10"}
    assert share_tier(20, 24) is None
    assert share_tier(None, 24) is None
    assert share_tier(1, 0) is None
