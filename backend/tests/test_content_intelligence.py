import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.modules.content.duplicates import (
    PublishedPrompt,
    duplicate_reason,
    factual_source_issue,
    quality_score,
    shared_concept,
)
from app.modules.content.lifecycle import card_is_valid
from app.modules.feed.ranking import (
    FeedCursor,
    RankedItem,
    diversify,
    fill_priority_page,
    weighted_score,
)

_refresh_path = Path(__file__).resolve().parents[2] / "scripts" / "refresh_feed_content.py"
_spec = importlib.util.spec_from_file_location("refresh_feed_content", _refresh_path)
_refresh = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_refresh)
retirement_candidates = _refresh.retirement_candidates


def test_short_numbers_keep_distinct_math_prompts_apart() -> None:
    history = [
        PublishedPrompt("What is 9 × 6?", "en", status="retired"),
        PublishedPrompt("Calculate: 35 + 68 - 23 = ?", "en", status="retired"),
        PublishedPrompt("What is 9 multiplied by 8?", "en", status="retired"),
    ]
    assert (
        duplicate_reason(
            prompt="What is 72 ÷ 8?",
            language="en",
            concept=None,
            topic_id=None,
            history=history,
        )
        is None
    )
    assert (
        duplicate_reason(
            prompt="Calculate 18 × 7.",
            language="en",
            concept=None,
            topic_id=None,
            history=history,
        )
        is None
    )
    assert (
        duplicate_reason(
            prompt="What is 9 × 6?",
            language="en",
            concept=None,
            topic_id=None,
            history=history,
        )
        == "exact-duplicate"
    )
    from app.modules.content.duplicates import token_similarity

    assert token_similarity("What is 72 ÷ 8?", "What is 9 × 6?") < 0.55


def test_exact_and_near_duplicates_include_closed_history() -> None:
    history = [
        PublishedPrompt("Which city is known as the Pink City?", "en", status="retired"),
        PublishedPrompt("Who won the final match between India and Australia?", "en", status="closed"),
    ]
    assert (
        duplicate_reason(
            prompt="Which city is known as the Pink City?",
            language="en",
            concept=None,
            topic_id=None,
            history=history,
        )
        == "exact-duplicate"
    )
    assert (
        duplicate_reason(
            prompt="Who won the final match between India and Australia yesterday",
            language="en",
            concept=None,
            topic_id=None,
            history=history,
        )
        == "near-duplicate"
    )


def test_cross_language_concept_is_shared_and_same_language_concept_is_duplicate() -> None:
    concept = shared_concept("pink city jaipur", "Which city is known as the Pink City?")
    hindi = shared_concept("pink city jaipur", "गुलाबी शहर के नाम से कौन-सा शहर जाना जाता है?")
    assert concept == hindi
    history = [PublishedPrompt("Which city is known as the Pink City?", "en", concept_id=concept)]
    assert (
        duplicate_reason(
            prompt="गुलाबी शहर के नाम से कौन-सा शहर जाना जाता है?",
            language="hi",
            concept=hindi,
            topic_id=None,
            history=history,
        )
        is None
    )
    assert (
        duplicate_reason(
            prompt="Name the Pink City of India",
            language="en",
            concept=concept,
            topic_id=None,
            history=history,
        )
        == "concept-duplicate"
    )


def test_game_content_overlap_is_rejected() -> None:
    assert (
        duplicate_reason(
            prompt="Which planet is known as the Red Planet?",
            language="en",
            concept=None,
            topic_id=None,
            history=[],
            game_prompts=["Which planet is known as the Red Planet?"],
        )
        == "game-duplicate"
    )


def test_current_event_fact_requires_source_and_quality_can_reject() -> None:
    assert (
        factual_source_issue(
            is_factual=True,
            content_class="current_event",
            source_reference=None,
        )
        == "missing-source-reference"
    )
    assert (
        factual_source_issue(
            is_factual=True,
            content_class="current_event",
            source_reference="https://example.com/story",
        )
        is None
    )
    assert quality_score("Hi", ["Yes"]) < 0.5


def test_expired_topic_hides_card_even_when_card_expiry_is_later() -> None:
    now = datetime(2026, 12, 20, tzinfo=UTC)
    assert not card_is_valid(
        card_status="live",
        card_ends_at=now + timedelta(days=3),
        topic_status="ACTIVE",
        topic_expires_at=now - timedelta(hours=1),
        now=now,
    )


def test_failed_generation_keeps_previous_cards_and_retirement_is_selective() -> None:
    previous = [
        {"id": "evergreen", "prompt": "Which city is the Pink City?", "contentLang": "en", "contentClass": "evergreen"},
        {"id": "expired", "prompt": "Old match result?", "contentLang": "en", "endsAt": "2026-01-01T00:00:00Z"},
        {"id": "same", "prompt": "Did you like the King trailer?", "contentLang": "en", "contentConceptId": "concept:king"},
    ]
    assert retirement_candidates(previous, []) == [previous[1]]
    published = [{"prompt": "Did you like the 'King' trailer?", "contentLang": "en", "contentConceptId": "concept:king"}]
    retired = {row["id"] for row in retirement_candidates(previous, published, now=datetime(2026, 12, 20, tzinfo=UTC))}
    assert retired == {"expired", "same"}


def test_pagination_does_not_repeat_and_priority_groups_stay_ordered() -> None:
    unseen = [RankedItem("moment", f"u{i}", 1) for i in range(3)]
    seen = [RankedItem("moment", f"s{i}", 1) for i in range(2)]
    answered = [RankedItem("moment", "a0", 1)]
    cursor = FeedCursor(1, 0, 1, 0, 1, 0, 0, 10)
    collected: list[str] = []
    for _ in range(6):
        page, cursor_next, _caught_up = fill_priority_page(
            groups=[(unseen, [], []), (seen, [], []), (answered, [], [])],
            cursor=cursor,
            limit=2,
        )
        collected.extend(item.id for item in page)
        if cursor_next is None:
            break
        cursor = cursor_next
    assert collected == ["u0", "u1", "u2", "s0", "s1", "a0"]
    assert len(collected) == len(set(collected))


def test_diversity_limits_category_runs_and_repeated_topics() -> None:
    items = [
        RankedItem("moment", "a1", 3),
        RankedItem("moment", "a2", 2),
        RankedItem("moment", "a3", 1),
        RankedItem("moment", "b1", 1),
        RankedItem("moment", "dup", 1),
    ]
    categories = {"a1": "cricket", "a2": "cricket", "a3": "cricket", "b1": "food", "dup": "food"}
    topics = {"a1": "match", "a2": "squad", "a3": "final", "b1": "dish", "dup": "match"}
    ordered = diversify(items, lambda item: categories[item.id], lambda item: topics[item.id])
    ids = [item.id for item in ordered]
    assert "dup" not in ids
    for index in range(2, len(ids)):
        assert not (
            categories[ids[index]] == categories[ids[index - 1]] == categories[ids[index - 2]]
        )


def test_weighted_score_uses_configured_weights() -> None:
    assert weighted_score(freshness=1, interest=0, engagement=0, diversity=0, personalization=0) == 0.30
    assert weighted_score(freshness=0, interest=1, engagement=0, diversity=0, personalization=0) == 0.20


def test_cursor_keeps_session_start() -> None:
    cursor = FeedCursor(1, 2, 3, 4, 5, 6, 1, 1797748539)
    decoded = FeedCursor.decode(cursor.encode())
    assert decoded == cursor
    assert len(cursor.encode()) <= 128


def test_math_duplicates_catch_reordered_equivalent_and_superficial_calculations() -> None:
    from app.modules.content.duplicates import token_similarity
    from app.modules.content.math_duplicates import math_repeat_reason

    history = ["What is 9 × 6?", "Calculate: 35 + 68 - 23 = ?", "What is 25% of 80?"]
    assert math_repeat_reason("What is 9 × 6?", history) == "math-equivalent"
    assert math_repeat_reason("What is 6 × 9?", history) == "math-equivalent"
    assert math_repeat_reason("What is 9 multiplied by 6?", history) == "math-equivalent"
    assert math_repeat_reason("Calculate 68 + 35 - 23.", history) == "math-equivalent"
    assert math_repeat_reason("८० का २५ प्रतिशत कितना है?", history) == "math-equivalent"
    assert math_repeat_reason("What is 8 × 7?", history) == "superficial-variation"
    assert math_repeat_reason("What is 72 ÷ 8?", history) is None
    assert math_repeat_reason("Calculate 18 × 7.", history) is None
    assert token_similarity("What is 72 ÷ 8?", "What is 9 × 6?") < 0.55
    assert (
        duplicate_reason(
            prompt="Which city is known as the Pink City?",
            language="en",
            concept=None,
            topic_id=None,
            history=[PublishedPrompt("Which city is called the Pink City?", "en")],
        )
        == "near-duplicate"
    )
    assert math_repeat_reason(
        "Which city is known as the Pink City?",
        ["Which city is called the Pink City?"],
    ) is None
