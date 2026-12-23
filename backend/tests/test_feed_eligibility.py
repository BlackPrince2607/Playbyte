from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.modules.feed.eligibility import game_identity, game_is_eligible, select_eligible_games
from app.modules.feed.service import serialize_game


def game(key: str, genre: str = "trivia") -> SimpleNamespace:
    return SimpleNamespace(
        key=key,
        title=key,
        blurb="",
        config={"genre": genre, "tag": "TRIVIA"},
        engine="guess",
        variation="mythology",
        sort_order=1,
        status="enabled",
    )


def test_guess_the_legend_keeps_mini_game_delivery_and_trivia_genre() -> None:
    identity = game_identity(game("guess_mythology"))
    assert identity.delivery_format == "mini_game"
    assert identity.genre == "trivia"
    assert identity.content_id == "game:guess_mythology"
    payload = serialize_game(game("guess_mythology"))
    assert payload["type"] == "mini_game"
    assert payload["genre"] == "trivia"
    assert payload["deliveryFormat"] == "mini_game"
    assert payload["contentId"] == "game:guess_mythology"
    assert payload["eligible"] is True
    assert serialize_game(game("guess_mythology"), eligible=False)["eligible"] is False


def test_recently_played_trivia_mini_game_is_filtered_during_cooldown() -> None:
    now = datetime(2026, 12, 22, 17, 0, tzinfo=UTC)
    played = game("guess_mythology")
    fresh = game("fact_fake_mythology")
    history = {"guess_mythology": now - timedelta(minutes=5)}
    selected = select_eligible_games([played, fresh], history, now, other_content_available=True)
    assert [item.key for item in selected] == ["fact_fake_mythology"]


def test_game_returns_after_cooldown_so_it_is_not_hidden_forever() -> None:
    now = datetime(2026, 12, 22, 17, 0, tzinfo=UTC)
    assert game_is_eligible(now - timedelta(minutes=31), now)
    assert not game_is_eligible(now - timedelta(minutes=5), now)
    selected = select_eligible_games(
        [game("guess_mythology")],
        {"guess_mythology": now - timedelta(hours=2)},
        now,
        other_content_available=True,
    )
    assert [item.key for item in selected] == ["guess_mythology"]


def test_duplicate_mini_game_keys_are_removed() -> None:
    now = datetime(2026, 12, 22, 17, 0, tzinfo=UTC)
    selected = select_eligible_games(
        [game("guess_mythology"), game("guess_mythology"), game("emoji_mythology")],
        {},
        now,
        other_content_available=True,
    )
    assert [item.key for item in selected] == ["guess_mythology", "emoji_mythology"]


def test_exhausted_content_game_stays_out_after_the_cooldown() -> None:
    now = datetime(2026, 12, 22, 17, 0, tzinfo=UTC)
    selected = select_eligible_games(
        [game("guess_mythology"), game("fact_fake_mythology")],
        {"guess_mythology": now - timedelta(days=3)},
        now,
        other_content_available=True,
        exhausted_keys={"guess_mythology"},
    )
    assert [item.key for item in selected] == ["fact_fake_mythology"]
    only_exhausted = select_eligible_games(
        [game("guess_mythology")],
        {"guess_mythology": now - timedelta(days=3)},
        now,
        other_content_available=False,
        exhausted_keys={"guess_mythology"},
    )
    assert only_exhausted == []


def test_repeatable_arcade_game_can_return_after_cooldown() -> None:
    now = datetime(2026, 12, 22, 17, 0, tzinfo=UTC)
    arcade = SimpleNamespace(
        key="tap",
        title="tap",
        blurb="",
        config={},
        engine="tap",
        variation="reaction",
        sort_order=1,
        status="enabled",
    )
    selected = select_eligible_games(
        [arcade],
        {"tap": now - timedelta(minutes=31)},
        now,
        other_content_available=True,
        exhausted_keys={"tap"},
    )
    assert [item.key for item in selected] == ["tap"]


def test_seen_content_does_not_count_as_an_answered_question() -> None:
    from app.modules.feed.eligibility import ANSWERED_EVENT_NAMES

    assert "SEEN" not in ANSWERED_EVENT_NAMES
    assert "SKIPPED" not in ANSWERED_EVENT_NAMES


def test_dismissal_is_not_an_answered_event() -> None:
    from app.modules.feed.eligibility import ANSWERED_EVENT_NAMES

    assert "GAME_ABANDONED" not in ANSWERED_EVENT_NAMES
    assert "quiz_timeout" not in ANSWERED_EVENT_NAMES


def test_cooldown_does_not_empty_a_feed_that_has_only_games() -> None:
    now = datetime(2026, 12, 22, 17, 0, tzinfo=UTC)
    history = {"guess_mythology": now - timedelta(minutes=1)}
    selected = select_eligible_games([game("guess_mythology")], history, now, other_content_available=False)
    assert [item.key for item in selected] == ["guess_mythology"]
    hidden = select_eligible_games([game("guess_mythology")], history, now, other_content_available=True)
    assert hidden == []
