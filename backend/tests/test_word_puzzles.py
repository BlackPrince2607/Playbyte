"""Category word puzzles, verification scope, and interest delivery."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.modules.content.quality import Candidate, evaluate_candidate
from app.modules.content.verification import (
    REVIEW_REQUIRED,
    VERIFIED,
    moment_deliverable,
    verify_moment,
)
from app.modules.feed.word_puzzles import word_puzzle_allowed
from scripts.content_gen.agent import needs_fact_verify
from scripts.content_gen.catalog import Card, has_devanagari
from scripts.content_gen.word_puzzles import (
    PUZZLE_FORMATS,
    TOPIC_PUZZLE_CATEGORIES,
    category_word_puzzles,
    puzzle_metadata,
)


def opts(*labels: str, correct: int = 0) -> list[dict]:
    return [{"label": label, "isCorrect": index == correct} for index, label in enumerate(labels)]


@pytest.mark.parametrize("language", ["en", "hi"])
@pytest.mark.parametrize("category", [*TOPIC_PUZZLE_CATEGORIES, "word-puzzles"])
def test_category_puzzles_carry_required_metadata(category: str, language: str) -> None:
    cards = category_word_puzzles(category, language, 8)
    assert len(cards) == 8
    formats = {card.question_type for card in cards}
    assert formats <= set(PUZZLE_FORMATS)
    assert len(formats) >= 4
    for card in cards:
        meta = puzzle_metadata(card, language)
        assert meta["category"] == category
        assert meta["language"] == language
        assert meta["format"] in PUZZLE_FORMATS
        assert meta["difficulty"] in {"easy", "medium", "hard"}
        assert meta["prompt"] == card.prompt
        assert meta["answer"]
        assert len(card.options) == 4
        assert sum(1 for option in card.options if option["isCorrect"]) == 1
        if language == "hi":
            assert has_devanagari(card.prompt)
            assert all(has_devanagari(option["label"]) for option in card.options)
        decision = verify_moment(
            card.prompt,
            card.options,
            scoring_mode="correct_option",
            content_format="quiz",
            content_type=card.question_type,
            tags=["quiz"],
        )
        quality = evaluate_candidate(
            Candidate(
                prompt=card.prompt,
                options=card.options,
                category=card.category_slug,
                language=language,
                content_format="quiz",
                content_type=card.question_type,
                scoring_mode="correct_option",
                tags=["quiz"],
            )
        )
        if card.question_type in {"anagrams", "missing_letters", "word_completion", "hidden_words"}:
            assert decision.status == VERIFIED, (card.prompt, decision)
            assert quality.outcome == "approved", (card.prompt, quality.outcome, quality.rejection_reasons)
        elif decision.status == VERIFIED:
            assert decision.method in {"curated-evidence", "retrieved-source-evidence", "deterministic-arithmetic"}
            assert quality.outcome == "approved", (card.prompt, quality.outcome, quality.rejection_reasons)
        else:
            assert decision.status == REVIEW_REQUIRED, (card.prompt, decision)
            assert decision.reason == "missing-evidence"
            assert quality.outcome != "approved", (card.prompt, quality.outcome)


def test_invented_puzzle_skips_fact_gate_and_factual_quiz_does_not() -> None:
    puzzle = Card(
        type="pulse",
        category_slug="cricket",
        format="quiz",
        question_type="anagrams",
        prompt="Cricket drive unscramble: revoC",
        options=opts("Cover", "Sweep", "Pull", "Slip"),
        scoring_mode="correct_option",
        tags=["quiz", "word-puzzle"],
    )
    factual = Card(
        type="pulse",
        category_slug="cricket",
        format="quiz",
        question_type="who",
        prompt="Which batter scored a century in the latest Test?",
        options=opts("A", "B", "C", "D"),
        scoring_mode="correct_option",
        tags=["trivia"],
    )
    clue = Card(
        type="pulse",
        category_slug="indian-foods",
        format="quiz",
        question_type="clues",
        prompt="Indian food clue: Comfort rice and lentil dish",
        options=opts("Dosa", "Khichdi", "Samosa", "Idli", correct=1),
        scoring_mode="correct_option",
        tags=["quiz", "word-puzzle"],
    )
    assert needs_fact_verify(puzzle) is False
    assert needs_fact_verify(factual) is True
    assert needs_fact_verify(clue) is True
    clue_check = verify_moment(
        clue.prompt,
        clue.options,
        scoring_mode="correct_option",
        content_format="quiz",
        content_type="clues",
        tags=clue.tags,
    )
    assert clue_check.status == REVIEW_REQUIRED
    assert clue_check.reason == "missing-evidence"
    assert not moment_deliverable(
        clue.prompt,
        clue.options,
        scoring_mode="correct_option",
        content_format="quiz",
        tags=clue.tags,
        quality_details={"verification": {"status": "verified", "method": "deterministic-puzzle"}},
    )
    held = verify_moment(
        factual.prompt,
        factual.options,
        scoring_mode="correct_option",
        content_format="quiz",
        tags=factual.tags,
    )
    assert held.status == REVIEW_REQUIRED


def test_opinion_poll_does_not_need_factual_verification() -> None:
    result = verify_moment(
        "If your bias missed the encore, would you stay for the ment?",
        [{"label": "Stay", "isCorrect": False}, {"label": "Leave", "isCorrect": False}],
        scoring_mode="none",
        content_format="poll",
        tags=["poll"],
    )
    assert result.status == "not_required"


def test_word_puzzle_delivery_follows_selected_categories() -> None:
    cricket = SimpleNamespace(
        category=SimpleNamespace(slug="cricket"),
        content_type="anagrams",
        quality_details={"puzzle": {"theme": "cricket"}},
    )
    bollywood = SimpleNamespace(
        category=SimpleNamespace(slug="word-puzzles"),
        content_type="clues",
        quality_details={"puzzle": {"theme": "bollywood"}},
    )
    poll = SimpleNamespace(category=SimpleNamespace(slug="kpop"), content_type="hypothetical", quality_details=None)
    assert word_puzzle_allowed(cricket, {"cricket"})
    assert not word_puzzle_allowed(bollywood, {"cricket"})
    assert word_puzzle_allowed(bollywood, {"word-puzzles"})
    assert word_puzzle_allowed(bollywood, set())
    assert word_puzzle_allowed(poll, {"kpop"})
    assert word_puzzle_allowed(cricket, set())


@pytest.mark.asyncio
async def test_signed_in_feed_keeps_word_puzzle_interest_rules() -> None:
    import random
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock, patch

    from app.modules.feed.service import build_feed

    cricket_id = uuid4()
    puzzle_id = uuid4()

    def card(category_id, slug, prompt, content_type):
        return SimpleNamespace(
            id=uuid4(),
            type="quiz",
            prompt=prompt,
            prompt_hi=None,
            content_lang="en",
            prompt_image_key=None,
            scoring_mode="correct_option",
            category_id=category_id,
            category=SimpleNamespace(slug=slug, name=slug),
            status="live",
            content_window_id=None,
            starts_at=datetime.now(UTC),
            ends_at=None,
            content_type=content_type,
            content_format="quiz",
            quality_details={"verification": {"status": "verified"}, "puzzle": {"theme": slug}},
            options=[
                SimpleNamespace(id=uuid4(), label=label, label_hi=None, sort_order=index, image_key=None, is_correct=index == 0)
                for index, label in enumerate(["Cover", "Sweep", "Pull", "Slip"])
            ],
        )

    cricket = card(cricket_id, "cricket", "Cricket drive unscramble: revoC", "anagrams")
    other = card(puzzle_id, "word-puzzles", "Bollywood clue: Raj and Simran Europe trip film", "clues")
    session = AsyncMock()
    session.scalars = AsyncMock(side_effect=[[], []])

    async def run(user_id, guest_id):
        session.scalars = AsyncMock(side_effect=[[], []])
        with (
            patch("app.modules.feed.service.interest_ids", AsyncMock(return_value={cricket_id})),
            patch("app.modules.feed.service.interest_slugs", AsyncMock(return_value={"cricket"})),
            patch("app.modules.feed.service.active_window_ids", AsyncMock(return_value=set())),
            patch("app.modules.feed.service.load_live_moments", AsyncMock(return_value=[cricket, other])),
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
            page = await build_feed(session, user_id=user_id, guest_id=guest_id, limit=10, rng=random.Random(1))
        return [item["id"] for item in page["items"] if item["type"] == "moment"]

    assert await run(uuid4(), None) == [str(cricket.id)]


def test_hindi_and_english_puzzle_difficulty_ignore_publish_tags() -> None:
    from app.modules.content.puzzle_meta import puzzle_difficulty, puzzle_letters, puzzle_theme

    hindi = "कुरुक्षेत्र"
    english = "Kurukshetra"
    assert len(puzzle_letters(hindi)) > sum(1 for ch in hindi if ch.isalnum())
    assert puzzle_difficulty(hindi) == "hard"
    assert puzzle_difficulty(english) == "hard"
    assert puzzle_difficulty(hindi) == puzzle_difficulty(english)
    cards = category_word_puzzles("mythology", "hi", 24, seed=7)
    matching = [
        card
        for card in cards
        if any(option.get("isCorrect") and option.get("label") == hindi for option in card.options)
    ]
    if not matching:
        cards = category_word_puzzles("word-puzzles", "hi", 48, seed=11)
        matching = [
            card
            for card in cards
            if any(option.get("isCorrect") and option.get("label") == hindi for option in card.options)
        ]
    assert matching, "expected a Hindi puzzle whose answer is कुरुक्षेत्र"
    card = matching[0]
    stripped = Card(
        type=card.type,
        category_slug=card.category_slug,
        format=card.format,
        question_type=card.question_type,
        prompt=card.prompt,
        options=card.options,
        scoring_mode=card.scoring_mode,
        tags=["quiz"],
        concept_key=card.concept_key,
    )
    meta = puzzle_metadata(stripped, "hi")
    assert meta["difficulty"] == "hard"
    assert meta["theme"] == puzzle_theme(stripped.category_slug, stripped.concept_key)
    assert "difficulty:hard" not in stripped.tags
    assert not any(tag.startswith("theme:") for tag in stripped.tags)
