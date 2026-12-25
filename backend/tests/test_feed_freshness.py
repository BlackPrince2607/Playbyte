"""User-level suppression, concept reuse, and global validity."""

import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest

from app.modules.content.freshness import (
    ConceptIndex,
    ContentRecord,
    concept_keys,
    game_concept_keys,
    novelty_tier,
    reuse_eligibility,
    same_concept,
    view_suppresses,
)
from app.modules.feed.ranking import FeedCursor
from app.modules.feed.service import build_feed


def moment(prompt: str, *, quiz: bool = False, lang: str = "en", concept: str | None = None, category: str = "bollywood", created: datetime | None = None):
    return SimpleNamespace(
        id=uuid4(),
        type="quiz" if quiz else "poll",
        prompt=prompt,
        prompt_hi=None,
        content_lang=lang,
        content_concept_id=concept,
        prompt_image_key=None,
        scoring_mode="correct_option" if quiz else "crowd",
        category_id=uuid4(),
        category=SimpleNamespace(slug=category, name=category),
        status="live",
        content_window_id=None,
        starts_at=datetime.now(UTC),
        ends_at=None,
        created_at=created or datetime.now(UTC),
        options=[],
    )


def record_for(m, *, status: str | None = None) -> ContentRecord:
    return ContentRecord(
        id=str(m.id),
        kind="moment",
        prompt=m.prompt,
        language=m.content_lang,
        category=m.category.slug,
        created_at=m.created_at,
        status=status or m.status,
        concept_id=m.content_concept_id,
        prompt_hi=m.prompt_hi,
    )


async def feed(moments, *, exposures=(), history=(), answered=None, seen=None, user_id=None, guest_id=None, cursor=None, limit=20):
    session = AsyncMock()
    session.scalars = AsyncMock(side_effect=[[], []])
    with (
        patch("app.modules.feed.service.interest_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=list(moments))),
        patch("app.modules.feed.service.answered_moment_ids", AsyncMock(return_value=set(answered or ()))),
        patch("app.modules.feed.service.seen_moment_ids", AsyncMock(return_value=set(seen or ()))),
        patch("app.modules.feed.service.my_option_ids", AsyncMock(return_value={})),
        patch("app.modules.feed.service.tags_for_moments", AsyncMock(return_value={})),
        patch("app.modules.feed.service.engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.game_engagement_for", AsyncMock(return_value={})),
        patch("app.modules.feed.service.exposed_moments", AsyncMock(return_value=list(exposures))),
        patch("app.modules.feed.service.concept_history", AsyncMock(return_value=list(history))),
        patch("app.modules.feed.service.actor_guest_ids", AsyncMock(return_value=[guest_id] if guest_id else [])),
        patch("app.modules.feed.service.view_last_seen", AsyncMock(return_value={})),
        patch("app.modules.feed.service.answered_times", AsyncMock(return_value={})),
        patch("app.modules.feed.service.recently_seen_ids", AsyncMock(return_value=set())),
        patch("app.modules.feed.service.category_activity_scores", AsyncMock(return_value={})),
    ):
        page = await build_feed(
            session,
            user_id=user_id if user_id is not None or guest_id is not None else uuid4(),
            guest_id=guest_id,
            limit=limit,
            cursor=cursor,
            rng=random.Random(4),
        )
    return page


def ids(page):
    return {item["id"] for item in page["items"] if item["type"] == "moment"}


@pytest.mark.asyncio
async def test_user_cannot_repeatedly_receive_a_seen_card() -> None:
    seen_card = moment("Which sequel surprised you this year?")
    other = moment("Pick the snack for a long train ride")
    page = await feed([seen_card, other], exposures=[(record_for(seen_card), "SEEN", datetime.now(UTC) - timedelta(days=1))])
    order = [item["id"] for item in page["items"] if item["type"] == "moment"]
    assert order == [str(other.id), str(seen_card.id)]
    tiers = {item["id"]: item.get("feedTier") for item in page["items"] if item["type"] == "moment"}
    assert tiers[str(other.id)] == "fresh"
    assert tiers[str(seen_card.id)] == "seen"


@pytest.mark.asyncio
async def test_new_user_can_receive_the_same_valid_card() -> None:
    card = moment("Which sequel surprised you this year?")
    page = await feed([card], exposures=[])
    assert str(card.id) in ids(page)


@pytest.mark.asyncio
async def test_seen_english_concept_is_suppressed_in_hindi_equivalent() -> None:
    english = moment("Theatre or streaming tonight?", lang="en", concept="concept:watch-choice")
    hindi = moment("आज रात थिएटर या स्ट्रीमिंग?", lang="hi", concept="concept:watch-choice")
    page = await feed([hindi], exposures=[(record_for(english), "SEEN", datetime.now(UTC) - timedelta(hours=2))])
    assert str(hindi.id) not in ids(page)
    assert concept_keys(prompt=english.prompt, language="en", concept_id="concept:watch-choice") & concept_keys(
        prompt=hindi.prompt, language="hi", concept_id="concept:watch-choice"
    )


@pytest.mark.asyncio
async def test_skipped_card_is_not_repeatedly_served() -> None:
    skipped = moment("Rate the interval twist in the new release")
    other = moment("Choose a weekend cricket format")
    page = await feed([skipped, other], exposures=[(record_for(skipped), "SKIPPED", datetime.now(UTC) - timedelta(days=2))])
    order = [item["id"] for item in page["items"] if item["type"] == "moment"]
    assert order == [str(other.id), str(skipped.id)]
    assert view_suppresses("SKIPPED")


@pytest.mark.asyncio
async def test_answered_trivia_stays_suppressed() -> None:
    trivia = moment("Which planet is known as the red planet?", quiz=True, category="general-knowledge")
    page = await feed([trivia], answered={trivia.id})
    assert str(trivia.id) not in ids(page)


@pytest.mark.asyncio
async def test_answered_poll_does_not_repeat_as_new_card() -> None:
    poll = moment("Who should open the batting tomorrow?")
    page = await feed([poll], exposures=[(record_for(poll), "ANSWERED", datetime.now(UTC) - timedelta(days=1))])
    assert str(poll.id) not in ids(page)
    assert view_suppresses("ANSWERED")


def test_expired_topic_suppresses_associated_cards() -> None:
    card = record_for(moment("Match preview for tonight"))
    card.topic_status = "EXPIRED"
    decision = reuse_eligibility(card)
    assert not decision.eligible
    assert decision.reason == "topic-expired"
    invalidated = record_for(moment("Match preview for tonight"))
    invalidated.topic_status = "INVALIDATED"
    assert reuse_eligibility(invalidated).reason == "topic-invalidated"


def test_old_valid_evergreen_content_remains_reusable() -> None:
    old = record_for(moment("Which river flows through Varanasi?", quiz=True, category="general-knowledge", created=datetime.now(UTC) - timedelta(days=120)))
    old.content_class = "evergreen"
    old.last_verified_at = datetime.now(UTC) - timedelta(days=3)
    old.quality_score = 0.95
    assert reuse_eligibility(old).eligible


def test_expired_event_content_is_rejected() -> None:
    event = record_for(moment("Who wins tonight's final?", category="cricket"))
    event.content_class = "current_event"
    event.ends_at = datetime.now(UTC) - timedelta(hours=1)
    decision = reuse_eligibility(event)
    assert not decision.eligible
    assert decision.reason == "expired"


def test_new_record_with_old_concept_is_not_treated_as_novel() -> None:
    old = record_for(moment("Theatre or OTT tonight?", created=datetime(2026, 10, 1, tzinfo=UTC), category="bollywood"), status="retired")
    recreated = record_for(moment("Theatre or OTT tonight?", created=datetime(2026, 12, 20, tzinfo=UTC), category="bollywood"))
    reworded = record_for(moment("Would you rather watch a film at the cinema or stream at home?", created=datetime(2026, 12, 20, tzinfo=UTC), category="bollywood"))
    index = ConceptIndex([old, recreated, reworded])
    assert index.earlier(recreated) is not None
    assert index.earlier(reworded) is not None
    assert novelty_tier(recreated, reused=True) > novelty_tier(recreated, reused=False)
    assert same_concept(old, reworded)


@pytest.mark.asyncio
async def test_guest_history_is_used_after_sign_in() -> None:
    card = moment("Which festival food do you miss most?")
    guest_exposure = (record_for(card), "SEEN", datetime.now(UTC) - timedelta(days=1))
    page = await feed([card], exposures=[guest_exposure], user_id=uuid4())
    tiers = {item["id"]: item.get("feedTier") for item in page["items"] if item["type"] == "moment"}
    assert tiers[str(card.id)] == "seen"
    assert page["caughtUp"] is True


def test_game_questions_share_identity_across_languages_and_repeats() -> None:
    english = game_concept_keys(item_id="lm.taj_mahal", item_type="landmark", concept_id=None, answer="Taj Mahal")
    hindi = game_concept_keys(item_id="lm.taj_mahal.hi", item_type="landmark", concept_id=None, answer="ताज महल")
    assert english & hindi
    assert not view_suppresses("FETCHED")


@pytest.mark.asyncio
async def test_pagination_does_not_reintroduce_suppressed_content() -> None:
    moments = [moment(f"Distinct question number {i} about topic {i * 7}") for i in range(12)]
    hidden = moments[5]
    exposures = [(record_for(hidden), "SEEN", datetime.now(UTC) - timedelta(days=3))]
    first = await feed(moments, exposures=exposures, limit=4)
    collected = ids(first)
    cursor = first["cursor"]
    for _ in range(5):
        if not cursor:
            break
        page = await feed(moments, exposures=exposures, limit=4, cursor=cursor)
        collected |= ids(page)
        cursor = page["cursor"]
    unseen = {str(m.id) for m in moments if m.id != hidden.id}
    assert unseen <= collected
    assert str(hidden.id) in collected
    assert list(ids(first)).count(str(hidden.id)) == 0
    assert FeedCursor.decode(first["cursor"]) is not None


@pytest.mark.asyncio
async def test_later_page_skips_concept_seen_during_the_scroll() -> None:
    moments = [moment(f"Distinct question number {i} about topic {i * 7}") for i in range(10)]
    earlier_wording = moment("Theatre or OTT tonight?", category="bollywood")
    later_wording = moment(
        "Would you rather watch a film at the cinema or stream at home?",
        category="bollywood",
    )
    moments.append(later_wording)
    first = await feed(moments, limit=3)
    cursor = first["cursor"]
    assert cursor
    during_scroll = [(record_for(earlier_wording, status="retired"), "SKIPPED", datetime.now(UTC) + timedelta(seconds=5))]
    collected = ids(first)
    for _ in range(8):
        if not cursor:
            break
        page = await feed(moments, exposures=during_scroll, limit=3, cursor=cursor)
        collected |= ids(page)
        cursor = page["cursor"]
    assert str(later_wording.id) not in collected - ids(first)


def test_fetched_view_does_not_suppress() -> None:
    assert not view_suppresses("FETCHED")
    assert view_suppresses("SEEN")
    assert view_suppresses("SKIPPED")
    assert view_suppresses("ANSWERED")


@pytest.mark.asyncio
async def test_guest_feed_hides_seen_and_answered_cards() -> None:
    seen_card = moment("Which festival snack disappears first?")
    answered = moment("Pick a monsoon commute plan")
    fresh = moment("Choose a late-night study snack")
    page = await feed(
        [seen_card, answered, fresh],
        exposures=[(record_for(seen_card), "SEEN", datetime.now(UTC) - timedelta(hours=3))],
        answered={answered.id},
        guest_id=None,
        user_id=uuid4(),
    )
    order = [item["id"] for item in page["items"] if item["type"] == "moment"]
    assert order == [str(fresh.id), str(seen_card.id)]
    assert str(answered.id) not in ids(page)


@pytest.mark.asyncio
async def test_reused_concept_is_not_labelled_fresh() -> None:
    old = record_for(
        moment("Theatre or OTT tonight?", created=datetime(2026, 10, 1, tzinfo=UTC)),
        status="retired",
    )
    recreated = moment("Theatre or OTT tonight?", created=datetime.now(UTC))
    page = await feed([recreated], history=[old, record_for(recreated)])
    tiers = {item["id"]: item.get("feedTier") for item in page["items"] if item["type"] == "moment"}
    assert tiers[str(recreated.id)] == "backlog"


@pytest.mark.asyncio
async def test_duplicate_concepts_are_not_served_together() -> None:
    first = moment("Theatre or OTT tonight?", category="bollywood")
    second = moment("Would you rather watch a film at the cinema or stream at home?", category="bollywood")
    page = await feed([first, second])
    assert len(ids(page)) == 1
