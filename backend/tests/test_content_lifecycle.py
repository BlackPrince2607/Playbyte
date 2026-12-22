from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.modules.content.lifecycle import (
    cap_card_expiry,
    card_is_valid,
    classify_content,
    concept_id,
    invalidate_topic,
    reverify_expiry,
    topic_can_produce_cards,
    topic_expiry,
    topic_status_at,
)

NOW = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]


def test_migration_0019_follows_0018_and_is_additive() -> None:
    first = (ROOT / "supabase" / "migrations" / "0018_feed_views_video.sql").read_text(encoding="utf-8")
    second = (ROOT / "supabase" / "migrations" / "0019_content_intelligence.sql").read_text(encoding="utf-8")
    assert "moment_views" in first
    assert "Requires 0018_feed_views_video.sql" in second
    assert "CREATE TABLE IF NOT EXISTS content_topics" in second
    assert "CREATE TABLE IF NOT EXISTS content_category_policies" in second
    assert "CREATE TABLE IF NOT EXISTS generation_runs" in second
    assert "CREATE TABLE IF NOT EXISTS generation_rejections" in second
    assert "DROP TABLE" not in second.upper()
    assert "ADD COLUMN IF NOT EXISTS topic_id" in second


def test_category_windows_differ() -> None:
    news = topic_expiry("news", discovered_at=NOW)
    cricket = topic_expiry("cricket", discovered_at=NOW)
    food = topic_expiry("indian-foods", discovered_at=NOW)
    myth = topic_expiry("mythology", discovered_at=NOW)
    assert news == NOW + timedelta(hours=12)
    assert cricket == NOW + timedelta(hours=24)
    assert food == NOW + timedelta(hours=168)
    assert myth is None


def test_event_end_shortens_match_topic() -> None:
    event_end = NOW + timedelta(hours=3)
    assert topic_expiry("cricket", discovered_at=NOW, event_ends_at=event_end) == event_end


def test_active_topic_can_produce_cards_and_expired_topic_cannot() -> None:
    assert topic_can_produce_cards("ACTIVE", NOW + timedelta(hours=2), now=NOW)
    assert not topic_can_produce_cards("ACTIVE", NOW - timedelta(minutes=1), now=NOW)
    assert not topic_can_produce_cards("EXPIRED", None, now=NOW)


def test_manual_invalidation_blocks_cards() -> None:
    assert invalidate_topic() == "INVALIDATED"
    assert not card_is_valid(
        card_status="live",
        card_ends_at=NOW + timedelta(days=2),
        topic_status="INVALIDATED",
        topic_expires_at=NOW + timedelta(days=2),
        now=NOW,
    )


def test_card_expiration_cannot_exceed_topic_expiration() -> None:
    topic_end = NOW + timedelta(hours=4)
    card_end = NOW + timedelta(hours=30)
    assert cap_card_expiry(card_end, topic_end) == topic_end
    assert not card_is_valid(
        card_status="live",
        card_ends_at=card_end,
        topic_status="ACTIVE",
        topic_expires_at=NOW - timedelta(minutes=1),
        now=NOW,
    )
    assert card_is_valid(
        card_status="live",
        card_ends_at=None,
        topic_status="ACTIVE",
        topic_expires_at=topic_end,
        now=NOW,
    )


def test_reverification_extends_only_when_source_supports_topic() -> None:
    status, expiry = reverify_expiry(
        "bollywood",
        now=NOW,
        source_still_supports=True,
        current_expires_at=NOW - timedelta(hours=1),
        status="EXPIRED",
    )
    assert status == "ACTIVE"
    assert expiry == NOW + timedelta(hours=72)
    kept_status, kept_expiry = reverify_expiry(
        "bollywood",
        now=NOW,
        source_still_supports=False,
        current_expires_at=NOW - timedelta(hours=1),
        status="EXPIRED",
    )
    assert kept_status == "EXPIRED"
    assert kept_expiry == NOW - timedelta(hours=1)
    invalid, _ = reverify_expiry(
        "bollywood",
        now=NOW,
        source_still_supports=True,
        current_expires_at=None,
        status="INVALIDATED",
    )
    assert invalid == "INVALIDATED"


def test_expiring_status_near_expiry() -> None:
    assert topic_status_at("ACTIVE", NOW + timedelta(hours=2), now=NOW) == "EXPIRING"
    assert topic_status_at("ACTIVE", NOW - timedelta(seconds=1), now=NOW) == "EXPIRED"


def test_classification_does_not_call_missing_trends_trending() -> None:
    assert classify_content(category="cricket", has_live_trend=True, source_type="rss", is_knowledge=False) == "trending"
    assert classify_content(category="mythology", has_live_trend=False, source_type="agent", is_knowledge=True) == "educational"
    assert classify_content(category="cricket", has_live_trend=False, source_type="agent", is_knowledge=False) == "opinion"


def test_english_and_hindi_share_concept_when_key_matches() -> None:
    en = concept_id("pink city jaipur", "Which city is known as the Pink City?")
    hi = concept_id("pink city jaipur", "गुलाबी शहर के नाम से कौन-सा शहर जाना जाता है?")
    assert en == hi
