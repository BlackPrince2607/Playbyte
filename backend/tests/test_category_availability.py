import random
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.modules.feed.availability import (
    category_available,
    game_available,
    moment_available,
    parse_disabled_categories,
    visible_interest_ids,
)
from app.modules.feed.service import build_feed
from app.modules.feed.word_puzzles import word_puzzle_allowed


def test_default_disabled_categories_are_maths_and_puzzles() -> None:
    assert parse_disabled_categories("maths,math-puzzles,word-puzzles") == {
        "maths",
        "math-puzzles",
        "word-puzzles",
    }
    assert parse_disabled_categories("") == frozenset()
    assert category_available("cricket")
    assert category_available("memory-games")
    assert not category_available("maths")
    assert not category_available("math-puzzles")
    assert not category_available("word-puzzles")


def test_empty_disabled_list_reactivates_categories(monkeypatch) -> None:
    monkeypatch.setattr("app.modules.feed.availability.disabled_category_slugs", lambda: frozenset())
    assert category_available("maths")
    assert category_available("math-puzzles")
    assert category_available("word-puzzles")
    assert game_available("math_rush", "math_rush")
    assert game_available("word_search", "word_search")


def test_games_mapped_only_to_disabled_categories_are_hidden() -> None:
    assert not game_available("math_rush", "math_rush")
    assert not game_available("arrow_rush", "arrow_puzzle")
    assert not game_available("word_search", "word_search")
    assert not game_available("emoji_phrase", "emoji_guess")
    assert game_available("guess_cricket", "guess")
    assert game_available("tap_rush", "tap")
    assert game_available("connect_dots", "connect_dots")
    assert game_available("word_search_india", "word_search")
    assert game_available("odd_emoji", "odd_one_out")


def test_saved_disabled_interests_survive_a_client_save() -> None:
    cricket = uuid4()
    maths = uuid4()
    categories = {
        cricket: SimpleNamespace(slug="cricket", active=True),
        maths: SimpleNamespace(slug="maths", active=True),
    }
    merged = visible_interest_ids([cricket], [cricket, maths], categories)
    assert merged == [cricket, maths]
    dropped_new = visible_interest_ids([cricket, maths], [cricket], categories)
    assert dropped_new == [cricket]


def _card(category_id, slug: str, prompt: str, content_type: str = "quiz"):
    return SimpleNamespace(
        id=uuid4(),
        type="quiz",
        prompt=prompt,
        prompt_hi=None,
        content_lang="en",
        prompt_image_key=None,
        scoring_mode="correct_option",
        category_id=category_id,
        category=SimpleNamespace(slug=slug, name=slug, active=True),
        status="live",
        content_window_id=None,
        starts_at=datetime.now(UTC),
        ends_at=None,
        content_type=content_type,
        content_format="quiz",
        quality_details={"verification": {"status": "verified"}},
        options=[
            SimpleNamespace(id=uuid4(), label=label, label_hi=None, sort_order=index, image_key=None, is_correct=index == 0)
            for index, label in enumerate(["A", "B", "C", "D"])
        ],
    )


async def _feed(moments, *, user_id=None, guest_id=None, interests=None, slugs=None, games=None):
    session = AsyncMock()
    session.scalars = AsyncMock(side_effect=[list(games or []), []])
    interest_ids = set(interests or [])
    interest_slugs = set(slugs or [])
    with (
        patch("app.modules.feed.service.interest_ids", AsyncMock(return_value=interest_ids)),
        patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value=interest_slugs)),
        patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=moments)),
        patch("app.modules.feed.service.answered_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.seen_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.my_option_ids", AsyncMock(return_value={})),
        patch("app.modules.feed.service.tags_for_moments", AsyncMock(return_value={})),
        patch("app.modules.feed.service.engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.game_engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.concept_history", AsyncMock(return_value=[])),
        patch("app.modules.feed.service.exposed_moments", AsyncMock(return_value=[])),
        patch("app.modules.feed.service.actor_guest_ids", AsyncMock(return_value=[])),
        patch("app.modules.feed.service.view_last_seen", AsyncMock(return_value={})),
        patch("app.modules.feed.service.answered_times", AsyncMock(return_value={})),
        patch("app.modules.feed.service.recently_seen_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.category_activity_scores", AsyncMock(return_value={})),
    ):
        page = await build_feed(
            session,
            user_id=user_id,
            guest_id=guest_id,
            limit=10,
            rng=random.Random(1),
        )
    return page


@pytest.mark.asyncio
async def test_signed_in_feeds_hide_disabled_categories() -> None:
    cricket_id = uuid4()
    maths_id = uuid4()
    puzzle_id = uuid4()
    cricket = _card(cricket_id, "cricket", "Which shot is this?")
    maths = _card(maths_id, "maths", "What is 2 + 2?")
    puzzle = _card(puzzle_id, "word-puzzles", "Unscramble this word", "anagrams")
    games = [
        SimpleNamespace(
            key="math_rush", title="Math Rush", blurb="", config={}, engine="math_rush",
            variation="classic", sort_order=1, status="enabled",
        ),
        SimpleNamespace(
            key="guess_cricket", title="Guess the Cricketer", blurb="", config={}, engine="guess",
            variation="cricket", sort_order=2, status="enabled",
        ),
        SimpleNamespace(
            key="tap_rush", title="Target Rush", blurb="", config={}, engine="tap",
            variation="rush", sort_order=3, status="enabled",
        ),
    ]
    page = await _feed([cricket, maths, puzzle], user_id=uuid4(), guest_id=None, games=games)
    moment_ids = {item["id"] for item in page["items"] if item["type"] == "moment"}
    game_keys = {item["key"] for item in page["items"] if item["type"] == "mini_game"}
    assert str(cricket.id) in moment_ids
    assert str(maths.id) not in moment_ids
    assert str(puzzle.id) not in moment_ids
    assert "math_rush" not in game_keys
    assert "guess_cricket" in game_keys
    assert "tap_rush" in game_keys


@pytest.mark.asyncio
async def test_interest_filtered_feed_hides_disabled_categories_even_when_selected() -> None:
    cricket_id = uuid4()
    maths_id = uuid4()
    cricket = _card(cricket_id, "cricket", "Which shot is this?")
    maths = _card(maths_id, "maths", "What is 9 - 4?")
    page = await _feed(
        [cricket, maths],
        user_id=uuid4(),
        interests={cricket_id, maths_id},
        slugs={"cricket", "maths"},
        games=[
            SimpleNamespace(
                key="math_rush", title="Math Rush", blurb="", config={}, engine="math_rush",
                variation="classic", sort_order=1, status="enabled",
            ),
            SimpleNamespace(
                key="guess_cricket", title="Guess the Cricketer", blurb="", config={}, engine="guess",
                variation="cricket", sort_order=2, status="enabled",
            ),
        ],
    )
    moment_ids = {item["id"] for item in page["items"] if item["type"] == "moment"}
    game_keys = {item["key"] for item in page["items"] if item["type"] == "mini_game"}
    assert moment_ids == {str(cricket.id)}
    assert "math_rush" not in game_keys
    assert "guess_cricket" in game_keys


@pytest.mark.asyncio
async def test_reactivated_category_stays_limited_to_eligible_users(monkeypatch) -> None:
    monkeypatch.setattr("app.modules.feed.availability.disabled_category_slugs", lambda: frozenset())
    cricket_id = uuid4()
    maths_id = uuid4()
    cricket = _card(cricket_id, "cricket", "Which shot is this?")
    maths = _card(maths_id, "maths", "What is 6 + 1?")
    eligible = await _feed(
        [cricket, maths],
        user_id=uuid4(),
        interests={maths_id},
        slugs={"maths"},
    )
    other = await _feed(
        [cricket, maths],
        user_id=uuid4(),
        interests={cricket_id},
        slugs={"cricket"},
    )
    assert {item["id"] for item in eligible["items"] if item["type"] == "moment"} == {str(maths.id)}
    assert {item["id"] for item in other["items"] if item["type"] == "moment"} == {str(cricket.id)}


def test_word_puzzles_filed_under_other_categories_stay_eligible() -> None:
    cricket = SimpleNamespace(
        category=SimpleNamespace(slug="cricket", active=True),
        content_type="anagrams",
        quality_details={"puzzle": {"theme": "cricket"}},
    )
    assert moment_available(cricket)
    assert word_puzzle_allowed(cricket, {"cricket"})


def test_feed_and_category_responses_are_not_cached() -> None:
    import inspect

    from app.api.v1 import catalog, feed, me

    assert 'Cache-Control"] = "no-store"' in inspect.getsource(feed.get_feed)
    assert 'Cache-Control"] = "no-store"' in inspect.getsource(catalog.list_categories)
    assert 'Cache-Control"] = "no-store"' in inspect.getsource(me.list_categories)
    assert 'Cache-Control"] = "no-store"' in inspect.getsource(me.get_interests)
