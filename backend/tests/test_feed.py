import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.modules.feed.ranking import FeedCursor, RankedItem, fill_page, rotate_games
from app.modules.feed.service import build_feed, serialize_moment

# Enabled games per engine, as seeded by supabase/seed/003_sdk_games.sql (50 rows, 15 engines).
CATALOG = {
    "guess": 4, "emoji_guess": 5, "odd_one_out": 4, "tap": 3, "word_search": 4, "spot_difference": 4,
    "fact_fake": 5, "choice": 4, "tap_dont_tap": 3, "maze": 4, "connect_dots": 3, "arrow_puzzle": 2,
    "math_rush": 3, "memory": 1, "lane_dash": 1,
}


def catalog_games() -> list[SimpleNamespace]:
    games, order = [], 0
    for engine, n in CATALOG.items():
        for i in range(n):
            games.append(
                SimpleNamespace(
                    key=f"{engine}_{i}", title=engine, blurb="", config={}, engine=engine,
                    variation=f"v{i}", sort_order=order, status="enabled",
                )
            )
            order += 1
    return games


def moment(i: int, *, quiz: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(), type="quiz" if quiz else "poll", prompt=f"Moment {i}", prompt_hi=None, content_lang="en",
        prompt_image_key=None, scoring_mode="correct_option" if quiz else "crowd",
        category_id=uuid4(), category=SimpleNamespace(slug="sports", name="Sports"), status="live",
        content_window_id=None, starts_at=datetime.now(UTC), ends_at=None,
        options=[SimpleNamespace(id=uuid4(), label="A", label_hi=None, sort_order=0, image_key=None, is_correct=quiz)],
    )


def test_rotate_games_keeps_every_game_once() -> None:
    games = catalog_games()
    rotated = rotate_games(games, lambda g: g.engine, random.Random(1))
    assert sorted(g.key for g in rotated) == sorted(g.key for g in games)


def test_rotate_games_leads_with_one_game_per_engine() -> None:
    rotated = rotate_games(catalog_games(), lambda g: g.engine, random.Random(2))
    assert len({g.engine for g in rotated[: len(CATALOG)]}) == len(CATALOG)


def test_rotate_games_is_seeded() -> None:
    keys = lambda seed: [g.key for g in rotate_games(catalog_games(), lambda g: g.engine, random.Random(seed))]  # noqa: E731
    assert keys(7) == keys(7)
    assert keys(7) != keys(8)


def test_rotate_games_surfaces_every_game_across_feeds() -> None:
    seen: set[str] = set()
    take = 6
    for seed in range(200):
        seen |= {g.key for g in rotate_games(catalog_games(), lambda g: g.engine, random.Random(seed))[:take]}
    assert seen == {g.key for g in catalog_games()}


@pytest.mark.asyncio
async def test_build_feed_game_slots_span_distinct_engines() -> None:
    session = AsyncMock()
    session.scalars = AsyncMock(side_effect=[catalog_games(), []])
    with (
        patch("app.modules.feed.service.interest_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=[moment(i) for i in range(14)])),
        patch("app.modules.feed.service.answered_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.seen_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.my_option_ids", AsyncMock(return_value={})),
        patch("app.modules.feed.service.tags_for_moments", AsyncMock(return_value={})),
        patch("app.modules.feed.service.engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.game_engagement_for", AsyncMock(return_value={})),
    ):
        items = (await build_feed(session, user_id=uuid4(), guest_id=None, limit=20, rng=random.Random(3)))["items"]
    games = [i for i in items if i["type"] == "mini_game"]
    assert len(items) == 20
    # Poll-only pool → cycle skips trivia slots → game, poll, game, poll…
    assert len(games) == 10
    assert len({g["engine"] for g in games[:6]}) == 6


def test_serialize_moment_includes_my_option_id() -> None:
    moment_id = uuid4()
    option_id = uuid4()
    m = SimpleNamespace(
        id=moment_id,
        type="poll",
        prompt="Pick one",
        prompt_hi=None,
        content_lang="en",
        prompt_image_key=None,
        scoring_mode="crowd",
        category=SimpleNamespace(slug="sports", name="Sports"),
        status="live",
        starts_at=datetime.now(UTC),
        ends_at=None,
        options=[
            SimpleNamespace(id=option_id, label="A", label_hi=None, sort_order=0, image_key=None, is_correct=False),
            SimpleNamespace(id=uuid4(), label="B", label_hi=None, sort_order=1, image_key=None, is_correct=False),
        ],
    )
    payload = serialize_moment(m, snap=None, my_option_id=option_id)
    assert payload["myOptionId"] == str(option_id)


def test_serialize_moment_uses_hindi_when_lang_hi() -> None:
    option_id = uuid4()
    m = SimpleNamespace(
        id=uuid4(),
        type="poll",
        prompt="Who wins tonight?",
        prompt_hi="आज रात कौन जीतेगा?",
        content_lang="en",
        prompt_image_key=None,
        scoring_mode="crowd",
        category=SimpleNamespace(slug="sports", name="Sports"),
        status="live",
        starts_at=datetime.now(UTC),
        ends_at=None,
        options=[
            SimpleNamespace(id=option_id, label="India", label_hi="भारत", sort_order=0, image_key=None, is_correct=False),
            SimpleNamespace(id=uuid4(), label="Australia", label_hi=None, sort_order=1, image_key=None, is_correct=False),
        ],
    )
    hi = serialize_moment(m, snap=None, my_option_id=None, lang="hi")
    assert hi["prompt"] == "आज रात कौन जीतेगा?"
    assert hi["options"][0]["label"] == "भारत"
    # Missing label_hi must not fall back to English on Hindi UI.
    assert hi["options"][1]["label"] == ""
    en = serialize_moment(m, snap=None, my_option_id=None, lang="en")
    assert en["prompt"] == "Who wins tonight?"
    assert en["options"][0]["label"] == "India"


def test_serialize_moment_hindi_native_uses_primary_fields() -> None:
    m = SimpleNamespace(
        id=uuid4(),
        type="poll",
        prompt="आज रात कौन जीतेगा?",
        prompt_hi=None,
        content_lang="hi",
        prompt_image_key=None,
        scoring_mode="crowd",
        category=SimpleNamespace(slug="sports", name="Sports"),
        status="live",
        starts_at=datetime.now(UTC),
        ends_at=None,
        options=[
            SimpleNamespace(id=uuid4(), label="भारत", label_hi=None, sort_order=0, image_key=None, is_correct=False),
            SimpleNamespace(id=uuid4(), label="ऑस्ट्रेलिया", label_hi=None, sort_order=1, image_key=None, is_correct=False),
        ],
    )
    hi = serialize_moment(m, snap=None, my_option_id=None, lang="hi")
    assert hi["prompt"] == "आज रात कौन जीतेगा?"
    assert hi["options"][0]["label"] == "भारत"


def test_serialize_moment_hindi_does_not_fall_back_to_english() -> None:
    m = SimpleNamespace(
        id=uuid4(),
        type="poll",
        prompt="How often do you check news updates?",
        prompt_hi=None,
        content_lang="en",
        prompt_image_key=None,
        scoring_mode="crowd",
        category=SimpleNamespace(slug="news", name="News"),
        status="live",
        starts_at=datetime.now(UTC),
        ends_at=None,
        options=[
            SimpleNamespace(id=uuid4(), label="Once a day.", label_hi=None, sort_order=0, image_key=None, is_correct=False),
        ],
    )
    hi = serialize_moment(m, snap=None, my_option_id=None, lang="hi")
    assert hi["prompt"] == ""
    assert hi["options"][0]["label"] == ""


def test_serialize_moment_strips_devanagari_in_english_mode() -> None:
    m = SimpleNamespace(
        id=uuid4(),
        type="poll",
        prompt="Who wins tonight? आज रात कौन जीतेगा?",
        prompt_hi="आज रात कौन जीतेगा?",
        content_lang="en",
        prompt_image_key=None,
        scoring_mode="crowd",
        category=SimpleNamespace(slug="sports", name="Sports"),
        status="live",
        starts_at=datetime.now(UTC),
        ends_at=None,
        options=[
            SimpleNamespace(
                id=uuid4(), label="India / भारत", label_hi="भारत", sort_order=0, image_key=None, is_correct=False
            ),
            SimpleNamespace(
                id=uuid4(), label="Australia", label_hi="ऑस्ट्रेलिया", sort_order=1, image_key=None, is_correct=False
            ),
        ],
    )
    en = serialize_moment(m, snap=None, my_option_id=None, lang="en")
    assert en["prompt"] == "Who wins tonight?"
    assert "आज" not in en["prompt"]
    assert en["options"][0]["label"] == "India"
    hi = serialize_moment(m, snap=None, my_option_id=None, lang="hi")
    assert hi["prompt"] == "आज रात कौन जीतेगा?"
    assert hi["options"][0]["label"] == "भारत"


def test_serialize_moment_strips_arabic_script() -> None:
    m = SimpleNamespace(
        id=uuid4(),
        type="quiz",
        prompt="किस क्लब ने सबसे ज्यादा चैंपियंस लीग जीते हैं?",
        prompt_hi=None,
        content_lang="hi",
        prompt_image_key=None,
        scoring_mode="correct_option",
        category=SimpleNamespace(slug="football", name="Football"),
        status="live",
        starts_at=datetime.now(UTC),
        ends_at=None,
        options=[
            SimpleNamespace(
                id=uuid4(),
                label="रियल مدريد",
                label_hi=None,
                sort_order=0,
                image_key=None,
                is_correct=True,
            ),
            SimpleNamespace(
                id=uuid4(),
                label="बार्सिलोना",
                label_hi=None,
                sort_order=1,
                image_key=None,
                is_correct=False,
            ),
        ],
    )
    hi = serialize_moment(m, snap=None, my_option_id=None, lang="hi")
    assert "مدريد" not in hi["options"][0]["label"]
    assert "रियल" in hi["options"][0]["label"]
    assert hi["options"][1]["label"] == "बार्सिलोना"


def test_serialize_moment_strips_latin_from_hindi_fields() -> None:
    m = SimpleNamespace(
        id=uuid4(),
        type="poll",
        prompt="What's your vibe?",
        prompt_hi="Excited! / कितने एक्साइटेड हो?",
        content_lang="en",
        prompt_image_key=None,
        scoring_mode="crowd",
        category=SimpleNamespace(slug="cinema", name="Cinema"),
        status="live",
        starts_at=datetime.now(UTC),
        ends_at=None,
        options=[
            SimpleNamespace(
                id=uuid4(),
                label="Excited!",
                label_hi="Excited! / बहुत ज़्यादा! 🔥",
                sort_order=0,
                image_key=None,
                is_correct=False,
            ),
        ],
    )
    hi = serialize_moment(m, snap=None, my_option_id=None, lang="hi")
    assert "Excited" not in hi["prompt"]
    assert "एक्साइटेड" in hi["prompt"]
    assert "Excited" not in hi["options"][0]["label"]
    assert "बहुत" in hi["options"][0]["label"]
    en = serialize_moment(m, snap=None, my_option_id=None, lang="en")
    assert en["prompt"] == "What's your vibe?"
    assert en["options"][0]["label"] == "Excited!"


def test_serialize_moment_keeps_quoted_trailer_title_in_hindi() -> None:
    m = SimpleNamespace(
        id=uuid4(),
        type="pulse",
        prompt="क्या आपको 'King' का ट्रेलर पसंद आया?",
        prompt_hi=None,
        content_lang="hi",
        prompt_image_key=None,
        prompt_video_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        scoring_mode="none",
        category=SimpleNamespace(slug="bollywood", name="Bollywood"),
        status="live",
        starts_at=datetime.now(UTC),
        ends_at=None,
        options=[
            SimpleNamespace(id=uuid4(), label="बहुत पसंद आया", label_hi=None, sort_order=0, image_key=None, is_correct=False),
            SimpleNamespace(id=uuid4(), label="मेरे लिए नहीं", label_hi=None, sort_order=1, image_key=None, is_correct=False),
        ],
    )
    hi = serialize_moment(m, snap=None, my_option_id=None, lang="hi")
    assert "King" in hi["prompt"]
    assert hi["promptVideoUrl"].endswith("dQw4w9WgXcQ")


def test_moment_matches_lang_keeps_pools_separate() -> None:
    from app.modules.feed.service import _moment_matches_lang

    en_only = SimpleNamespace(content_lang="en", prompt_hi=None)
    en_legacy = SimpleNamespace(content_lang="en", prompt_hi="आज रात?")
    hi_native = SimpleNamespace(content_lang="hi", prompt_hi=None)
    assert _moment_matches_lang(en_only, "en")
    assert not _moment_matches_lang(hi_native, "en")
    assert _moment_matches_lang(hi_native, "hi")
    assert _moment_matches_lang(en_legacy, "hi")
    assert not _moment_matches_lang(en_only, "hi")


@pytest.fixture(autouse=True)
def no_stored_exposure_history():
    with (
        patch("app.modules.feed.service.exposed_moments", AsyncMock(return_value=[])),
        patch("app.modules.feed.service.concept_history", AsyncMock(return_value=[])),
        patch("app.modules.feed.service.actor_guest_ids", AsyncMock(return_value=[])),
        patch("app.modules.feed.service.view_last_seen", AsyncMock(return_value={})),
        patch("app.modules.feed.service.answered_times", AsyncMock(return_value={})),
        patch("app.modules.feed.service.recently_seen_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.category_activity_scores", AsyncMock(return_value={})),
    ):
        yield


async def feed_page(
    moments: list[SimpleNamespace],
    answered: set,
    seed: int,
    user_id=None,
    *,
    games: list[SimpleNamespace] | None = None,
    limit: int = 20,
    cursor: str | None = None,
    seen: set | None = None,
) -> dict:
    session = AsyncMock()
    session.scalars = AsyncMock(side_effect=[list(games or []), []])
    with (
        patch("app.modules.feed.service.interest_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=moments)),
        patch("app.modules.feed.service.answered_moment_ids", AsyncMock(return_value=answered)) as answered_ids,
        patch("app.modules.feed.service.seen_moment_ids", AsyncMock(return_value=seen or set())),
        patch("app.modules.feed.service.my_option_ids", AsyncMock(return_value={})),
        patch("app.modules.feed.service.tags_for_moments", AsyncMock(return_value={})),
        patch("app.modules.feed.service.engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.game_engagement_for", AsyncMock(return_value={})),
    ):
        page = await build_feed(
            session, user_id=user_id, guest_id=None, limit=limit, cursor=cursor, rng=random.Random(seed)
        )
    if user_id:
        answered_ids.assert_awaited_once()
    return page


async def feed_moment_ids(moments: list[SimpleNamespace], answered: set, seed: int, user_id=None) -> list[str]:
    page = await feed_page(moments, answered, seed, user_id)
    return [i["id"] for i in page["items"] if i["type"] == "moment"]


@pytest.mark.asyncio
async def test_build_feed_keeps_only_the_selected_category() -> None:
    kpop_id = uuid4()
    sports_id = uuid4()
    kpop = moment(0)
    kpop.category_id = kpop_id
    kpop.category = SimpleNamespace(slug="kpop", name="K-Pop")
    kpop.prompt = "Your bias is the one who…"
    sports = moment(1)
    sports.category_id = sports_id
    sports.category = SimpleNamespace(slug="sports", name="Sports")
    session = AsyncMock()
    session.scalars = AsyncMock(side_effect=[[], []])
    with (
        patch("app.modules.feed.service.interest_ids", AsyncMock(return_value={kpop_id})),
        patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value={"kpop"})),
        patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=[kpop, sports])),
        patch("app.modules.feed.service.answered_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.seen_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.my_option_ids", AsyncMock(return_value={})),
        patch("app.modules.feed.service.tags_for_moments", AsyncMock(return_value={})),
        patch("app.modules.feed.service.engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.game_engagement_for", AsyncMock(return_value={})),
    ):
        page = await build_feed(session, user_id=uuid4(), guest_id=None, limit=10, rng=random.Random(1))
    moment_ids = [item["id"] for item in page["items"] if item["type"] == "moment"]
    assert moment_ids == [str(kpop.id)]


@pytest.mark.asyncio
async def test_build_feed_filters_games_by_saved_interests() -> None:
    cricket_id = uuid4()
    cricket = moment(0, quiz=True)
    cricket.category_id = cricket_id
    cricket.category = SimpleNamespace(slug="cricket", name="Cricket")
    games = [
        SimpleNamespace(
            key="guess_cricket", title="Guess the Cricketer", blurb="", config={}, engine="guess",
            variation="cricket", sort_order=1, status="enabled",
        ),
        SimpleNamespace(
            key="guess_mythology", title="Guess the Legend", blurb="", config={}, engine="guess",
            variation="mythology", sort_order=2, status="enabled",
        ),
        SimpleNamespace(
            key="fact_fake_football", title="Fact or Fake: Football", blurb="", config={}, engine="fact_fake",
            variation="football", sort_order=3, status="enabled",
        ),
        SimpleNamespace(
            key="tap_rush", title="Target Rush", blurb="", config={}, engine="tap",
            variation="rush", sort_order=4, status="enabled",
        ),
    ]
    session = AsyncMock()
    session.scalars = AsyncMock(side_effect=[games, []])
    with (
        patch("app.modules.feed.service.interest_ids", AsyncMock(return_value={cricket_id})),
        patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value={"cricket"})),
        patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=[cricket])),
        patch("app.modules.feed.service.answered_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.seen_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.my_option_ids", AsyncMock(return_value={})),
        patch("app.modules.feed.service.tags_for_moments", AsyncMock(return_value={})),
        patch("app.modules.feed.service.engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.game_engagement_for", AsyncMock(return_value={})),
    ):
        page = await build_feed(session, user_id=uuid4(), guest_id=None, limit=10, rng=random.Random(1))
    game_keys = [item["key"] for item in page["items"] if item["type"] == "mini_game"]
    assert "guess_mythology" not in game_keys
    assert "fact_fake_football" not in game_keys
    assert "guess_cricket" in game_keys
    assert "tap_rush" in game_keys
    assert all(item.get("eligible") is True for item in page["items"] if item["type"] == "mini_game")


@pytest.mark.asyncio
async def test_build_feed_does_not_widen_when_selected_category_is_empty() -> None:
    """Unselected categories must stay out of the feed even if the pick has no live cards yet."""
    cricket_id = uuid4()
    sports = moment(1)
    sports.category = SimpleNamespace(slug="sports", name="Sports")
    session = AsyncMock()
    session.scalars = AsyncMock(side_effect=[[], []])
    with (
        patch("app.modules.feed.service.interest_ids", AsyncMock(return_value={cricket_id})),
        patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value={"cricket"})),
        patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=[sports])),
        patch("app.modules.feed.service.answered_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.seen_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.my_option_ids", AsyncMock(return_value={})),
        patch("app.modules.feed.service.tags_for_moments", AsyncMock(return_value={})),
        patch("app.modules.feed.service.engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.game_engagement_for", AsyncMock(return_value={})),
    ):
        page = await build_feed(session, user_id=uuid4(), guest_id=None, limit=10, rng=random.Random(1))
    assert [item["id"] for item in page["items"] if item["type"] == "moment"] == []


@pytest.mark.asyncio
async def test_build_feed_mixes_selected_categories() -> None:
    """Swipe order should rotate across preference categories, not dump one topic then the next."""
    cricket_id, music_id, food_id = uuid4(), uuid4(), uuid4()
    moments = []
    for i, (cid, slug) in enumerate(
        [(cricket_id, "cricket"), (cricket_id, "cricket"), (music_id, "music"), (music_id, "music"), (food_id, "food"), (food_id, "food")]
    ):
        m = moment(i)
        m.category_id = cid
        m.category = SimpleNamespace(slug=slug, name=slug.title())
        m.scoring_mode = "correct_option" if i % 2 == 0 else "none"
        moments.append(m)
    session = AsyncMock()
    session.scalars = AsyncMock(side_effect=[[], []])
    with (
        patch("app.modules.feed.service.interest_ids", AsyncMock(return_value={cricket_id, music_id, food_id})),
        patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value={"cricket", "music", "food"})),
        patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=moments)),
        patch("app.modules.feed.service.answered_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.seen_moment_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.my_option_ids", AsyncMock(return_value={})),
        patch("app.modules.feed.service.tags_for_moments", AsyncMock(return_value={})),
        patch("app.modules.feed.service.engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.game_engagement_for", AsyncMock(return_value={})),
    ):
        page = await build_feed(session, user_id=uuid4(), guest_id=None, limit=12, rng=random.Random(2))
    slugs = [item["category"]["slug"] for item in page["items"] if item["type"] == "moment"]
    assert set(slugs) == {"cricket", "music", "food"}
    # Trivia and poll streams each round-robin categories (games slots sit between them), so the
    # first handful of moment cards should still span every selected pick.
    assert len(set(slugs[:6])) == 3


@pytest.mark.asyncio
async def test_build_feed_leads_with_fresh_unanswered_then_stale_unattended() -> None:
    cat = uuid4()
    now = datetime.now(UTC)
    moments = [moment(i) for i in range(6)]
    for m in moments:
        m.category_id = cat
    for m in moments[:3]:
        m.starts_at = now
    for m in moments[3:]:
        m.starts_at = now - timedelta(days=3)
    answered = {moments[0].id}  # fresh but attended — must not lead
    ids = await feed_moment_ids(moments, answered, seed=1, user_id=uuid4())
    fresh_open = {str(m.id) for m in moments[:3] if m.id not in answered}
    assert set(ids[: len(fresh_open)]) == fresh_open
    older_open = {str(m.id) for m in moments[3:]}
    assert older_open <= set(ids)
    assert str(moments[0].id) not in ids


@pytest.mark.asyncio
async def test_build_feed_unseen_then_seen_unplayed_then_played() -> None:
    cat = uuid4()
    moments = [moment(i) for i in range(6)]
    for m in moments:
        m.category_id = cat
    seen = {moments[0].id, moments[1].id}
    answered = {moments[2].id}
    page = await feed_page(moments, answered, 1, user_id=uuid4(), seen=seen)
    ids = [i["id"] for i in page["items"] if i["type"] == "moment"]
    unseen = [str(m.id) for m in moments if m.id not in seen and m.id not in answered]
    replay = {str(moments[0].id), str(moments[1].id)}
    assert set(ids[: len(unseen)]) == set(unseen)
    assert set(ids[len(unseen) :]) == replay
    assert str(moments[2].id) not in ids
    assert page["caughtUp"] is True
    tiers = {i["id"]: i.get("feedTier") for i in page["items"] if i["type"] == "moment"}
    assert tiers[str(moments[3].id)] == "fresh"
    assert tiers[str(moments[0].id)] == "seen"


@pytest.mark.asyncio
async def test_build_feed_keeps_skipped_live_cards_ahead_of_older_unseen() -> None:
    cat = uuid4()
    now = datetime.now(UTC)
    moments = [moment(i) for i in range(4)]
    for m in moments:
        m.category_id = cat
    moments[0].starts_at = now
    moments[1].starts_at = now
    moments[2].starts_at = now - timedelta(days=3)
    moments[3].starts_at = now - timedelta(days=3)
    seen = {moments[1].id}
    page = await feed_page(moments, set(), 1, user_id=uuid4(), seen=seen)
    ids = [i["id"] for i in page["items"] if i["type"] == "moment"]
    assert ids[0] == str(moments[0].id)
    assert {str(moments[2].id), str(moments[3].id)} <= set(ids[:3])
    assert ids[-1] == str(moments[1].id)
    assert page["items"][[i["id"] for i in page["items"]].index(str(moments[1].id))]["feedTier"] == "seen"


@pytest.mark.asyncio
async def test_build_feed_leads_with_unanswered_then_recycles() -> None:
    cat = uuid4()
    moments = [moment(i) for i in range(6)]
    for m in moments:
        m.category_id = cat
    answered = {moments[0].id, moments[3].id}
    unanswered = [str(m.id) for m in moments if m.id not in answered]
    ids = await feed_moment_ids(moments, answered, seed=1, user_id=uuid4())
    assert sorted(ids) == sorted(unanswered)


@pytest.mark.asyncio
async def test_build_feed_keeps_all_unanswered_ahead_across_categories() -> None:
    """A fully-answered category must not jump ahead of unanswered cards in other categories."""
    cat_a, cat_b = uuid4(), uuid4()
    moments = [moment(i) for i in range(5)]
    moments[0].category_id = moments[1].category_id = cat_a
    moments[2].category_id = moments[3].category_id = moments[4].category_id = cat_b
    # Cat A is fully answered; cat B still has open cards.
    answered = {moments[0].id, moments[1].id, moments[2].id}
    unanswered = {str(m.id) for m in moments if m.id not in answered}
    ids = await feed_moment_ids(moments, answered, seed=3, user_id=uuid4())
    assert set(ids) == unanswered


@pytest.mark.asyncio
async def test_build_feed_reshuffles_moments_each_request() -> None:
    moments = [moment(i) for i in range(10)]
    orders = {tuple(await feed_moment_ids(moments, set(), seed=s)) for s in range(5)}
    assert len(orders) > 1
    assert all(sorted(o) == sorted(str(m.id) for m in moments) for o in orders)


def moment_ids_of(page: dict) -> list[str]:
    return [i["id"] for i in page["items"] if i["type"] == "moment"]


@pytest.mark.asyncio
async def test_build_feed_cursor_pages_through_every_moment_then_starts_over() -> None:
    moments = [moment(i) for i in range(25)]
    seen: list[str] = []
    cursor = None
    for seed in range(3):
        page = await feed_page(moments, set(), seed, limit=10, cursor=cursor)
        seen += moment_ids_of(page)
        cursor = page["cursor"]
    assert len(seen) == 25
    assert len(set(seen)) == 25
    assert sorted(set(seen)) == sorted(str(m.id) for m in moments)
    assert cursor is None


@pytest.mark.asyncio
async def test_build_feed_cursor_prefers_still_unanswered_on_next_page() -> None:
    cat = uuid4()
    moments = [moment(i) for i in range(12)]
    for m in moments:
        m.category_id = cat
    first = await feed_page(moments, set(), 1, limit=4)
    rest = [m for m in moments if str(m.id) not in moment_ids_of(first)]
    answered_now = {m.id for m in rest[:4]}
    still_open = {str(m.id) for m in rest[4:]}
    answered_later = {mid: datetime.now(UTC) + timedelta(minutes=1) for mid in answered_now}
    with patch("app.modules.feed.service.answered_times", AsyncMock(return_value=answered_later)):
        second = await feed_page(moments, answered_now, 2, limit=4, cursor=first["cursor"])
    second_moments = moment_ids_of(second)
    assert not set(second_moments) & set(moment_ids_of(first))
    assert set(second_moments) <= still_open | {str(mid) for mid in answered_now}
    assert set(second_moments) & still_open
    answered_positions = [second_moments.index(str(mid)) for mid in answered_now if str(mid) in second_moments]
    open_positions = [second_moments.index(mid) for mid in still_open if mid in second_moments]
    if answered_positions and open_positions:
        assert min(answered_positions) > max(open_positions)


@pytest.mark.asyncio
async def test_build_feed_does_not_recycle_played_polls() -> None:
    moments = [moment(i) for i in range(3)]
    page = await feed_page(moments, {m.id for m in moments}, 1, games=catalog_games()[:5], limit=10)
    types = [i["type"] for i in page["items"]]
    # Answered polls keep their stored results, and do not return as feed cards.
    assert types.count("moment") == 0
    assert types.count("mini_game") == 5
    assert page["caughtUp"] is True


@pytest.mark.asyncio
async def test_build_feed_marks_caught_up_after_this_users_new_moments() -> None:
    moments = [moment(i) for i in range(2)]
    page = await feed_page(moments, set(), 1, games=catalog_games()[:8], limit=20)
    assert sorted(moment_ids_of(page)) == sorted(str(m.id) for m in moments)
    assert page["caughtUp"] is True
    seen = await feed_page(moments, set(), 1, games=catalog_games()[:4], limit=10, seen={m.id for m in moments})
    assert sorted(moment_ids_of(seen)) == sorted(str(m.id) for m in moments)
    assert seen["caughtUp"] is True
    assert all(item.get("feedTier") == "seen" for item in seen["items"] if item["type"] == "moment")
    more = [moment(i) for i in range(24)]
    first = await feed_page(more, set(), 1, games=catalog_games()[:3], limit=8)
    assert first["caughtUp"] is False
    assert first["cursor"]


@pytest.mark.asyncio
async def test_build_feed_ends_only_when_there_is_nothing_to_show() -> None:
    page = await feed_page([], set(), 1)
    assert page == {"items": [], "cursor": None, "caughtUp": True}


@pytest.mark.asyncio
async def test_build_feed_does_not_revive_stale_cards() -> None:
    """Valid unseen cards older than a day remain eligible after fresher cards."""
    stale = [moment(i) for i in range(4)]
    for m in stale:
        m.starts_at = datetime.now(UTC) - timedelta(days=3)
    page = await feed_page(stale, set(), 1, games=catalog_games()[:3], limit=10)
    assert sorted(moment_ids_of(page)) == sorted(str(m.id) for m in stale)
    assert sum(1 for i in page["items"] if i["type"] == "mini_game") == 3


@pytest.mark.asyncio
async def test_build_feed_small_pool_shows_each_moment_once_per_page() -> None:
    moments = [moment(0)]
    page = await feed_page(moments, set(), 1, limit=20)
    assert moment_ids_of(page) == [str(moments[0].id)]
    again = await feed_page(moments, set(), 2, limit=20, cursor=page["cursor"])
    assert moment_ids_of(again) == [str(moments[0].id)]


@pytest.mark.asyncio
async def test_build_feed_bad_cursor_starts_a_fresh_feed() -> None:
    moments = [moment(i) for i in range(4)]
    page = await feed_page(moments, set(), 1, cursor="not-a-cursor")
    assert sorted(moment_ids_of(page)) == sorted(str(m.id) for m in moments)


def test_fill_page_priority_mix_trivia_game_poll() -> None:
    quizzes = [RankedItem("moment", f"q{i}", 10) for i in range(4)]
    polls = [RankedItem("moment", f"p{i}", 10) for i in range(4)]
    games = [RankedItem("mini_game", f"g{i}", 1) for i in range(4)]
    page, _ = fill_page(
        rank_quizzes=lambda _: quizzes,
        rank_polls=lambda _: polls,
        rank_games=lambda _: games,
        cursor=FeedCursor(0, 0, 0, 0, 0, 0),
        exclude=set(),
        limit=9,
        new_seed=lambda: 1,
    )
    assert [i.id[0] for i in page] == list("qgp qgp qgp".replace(" ", ""))


@pytest.mark.asyncio
async def test_build_feed_priority_mix_starts_with_trivia() -> None:
    cat = uuid4()
    moments = []
    for i in range(6):
        m = moment(i, quiz=(i % 2 == 0))
        m.category_id = cat
        moments.append(m)
    games = [
        SimpleNamespace(
            key="fact_fake_sports",
            title="Fact or Fake",
            blurb="",
            config={},
            engine="fact_fake",
            variation="sports",
            sort_order=1,
            status="enabled",
        ),
        SimpleNamespace(
            key="balloon_pop",
            title="Balloon Pop",
            blurb="",
            config={},
            engine="tap_dont_tap",
            variation="balloons",
            sort_order=2,
            status="enabled",
        ),
        SimpleNamespace(
            key="fact_fake_india",
            title="Fact or Fake India",
            blurb="",
            config={},
            engine="fact_fake",
            variation="india",
            sort_order=3,
            status="enabled",
        ),
    ]
    page = await feed_page(moments, set(), seed=4, games=games, limit=8)
    kinds = []
    for item in page["items"]:
        if item["type"] == "mini_game":
            kinds.append("game")
        elif item.get("scoringMode") == "correct_option":
            kinds.append("trivia")
        else:
            kinds.append("poll")
    assert kinds[0] == "trivia"
    assert kinds[:3] == ["trivia", "game", "poll"]
    assert page["items"][0]["type"] == "moment"
    assert page["items"][0].get("scoringMode") == "correct_option"


def test_feed_cursor_round_trips_and_rejects_garbage() -> None:
    c = FeedCursor(5, 12, 7, 3, 9, 1, 2)
    assert FeedCursor.decode(c.encode()) == c
    assert FeedCursor.decode("5.12.7.3.9.1") == FeedCursor(5, 12, 7, 3, 9, 1, 0)
    for raw in ("", "1.2.3", "1.2.3.4", "1.2.3.x.5.6", "1.-2.3.4.5.6", "1.2.3.4.5.6.3"):
        assert FeedCursor.decode(raw) is None


def test_fill_page_continues_mix_across_cursor_pages() -> None:
    quizzes = [RankedItem("moment", f"q{i}", 10) for i in range(8)]
    polls = [RankedItem("moment", f"p{i}", 10) for i in range(8)]
    games = [RankedItem("mini_game", f"g{i}", 1) for i in range(8)]
    first, cursor = fill_page(
        rank_quizzes=lambda _: quizzes,
        rank_polls=lambda _: polls,
        rank_games=lambda _: games,
        cursor=FeedCursor(0, 0, 0, 0, 0, 0),
        exclude=set(),
        limit=4,
        new_seed=lambda: 1,
    )
    assert [i.id[0] if i.kind == "moment" else "g" for i in first] == ["q", "g", "p", "q"]
    assert cursor is not None
    second, _ = fill_page(
        rank_quizzes=lambda _: quizzes,
        rank_polls=lambda _: polls,
        rank_games=lambda _: games,
        cursor=cursor,
        exclude={i.id for i in first},
        limit=4,
        new_seed=lambda: 1,
    )
    # Page of 4 ends on trivia, so the next page resumes at game → poll → trivia → game.
    assert [i.id[0] if i.kind == "moment" else "g" for i in second] == ["g", "p", "q", "g"]
