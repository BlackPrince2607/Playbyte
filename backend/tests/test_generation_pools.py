"""Every category/language pool, recovery, validation, and publication independence."""

from datetime import UTC, datetime, timedelta

from app.modules.content.demand import (
    CATEGORIES,
    LANGUAGES,
    MAX_MODEL_CALLS_PER_RUN,
    DemandSignals,
    InventoryPolicy,
    InventorySnapshot,
    decide_generation,
    plan_generation,
)
from app.modules.content.quality import Candidate, evaluate_candidate
from app.modules.content.verification import VERIFIED, verify_moment
from app.modules.feed.availability import parse_disabled_categories

NOW = datetime(2026, 12, 25, 6, 0, tzinfo=UTC)


def test_every_category_language_pool_is_checked_for_generation() -> None:
    assert len(CATEGORIES) == 13
    assert LANGUAGES == ("en", "hi")
    hidden = parse_disabled_categories("maths,math-puzzles,word-puzzles")
    decisions = []
    for category in CATEGORIES:
        for language in LANGUAGES:
            decision = decide_generation(
                DemandSignals(category=category),
                InventorySnapshot(category=category, language=language, active_eligible=0),
                InventoryPolicy(),
                now=NOW,
                last_generated_at=NOW - timedelta(minutes=20),
                last_run_unproductive=True,
            )
            assert decision.generate, f"{language}/{category} stayed blocked"
            assert decision.reason == "below-minimum"
            decisions.append(decision)
    planned = plan_generation(decisions)
    assert len(planned) == MAX_MODEL_CALLS_PER_RUN == 12
    assert len({(row.category, row.language) for row in planned}) == 12
    assert hidden <= set(CATEGORIES)
    assert not any(row.category in hidden for row in planned)
    assert all(row.reason == "category-hidden" for row in decisions if row.category in hidden)
    visible = [slug for slug in CATEGORIES if slug not in hidden]
    assert {row.category for row in planned} == set(visible)
    assert len({row.category for row in planned[: len(visible)]}) == len(visible)


def test_empty_pool_recovery_ignores_cooldown_and_unproductive_wait() -> None:
    recovered = decide_generation(
        DemandSignals(category="word-puzzles"),
        InventorySnapshot(category="word-puzzles", language="en", active_eligible=0),
        InventoryPolicy(),
        now=NOW,
        last_generated_at=NOW - timedelta(minutes=15),
        inventory_at_last_generation=0,
        last_run_unproductive=True,
    )
    assert recovered.generate
    assert recovered.count > 0


def test_specific_opinion_and_hypothetical_polls_are_not_rejected_as_generic() -> None:
    opinion = evaluate_candidate(
        Candidate(
            prompt="The group chat is planning a last-minute movie night. What do you do?",
            options=[
                {"label": "Pick a film and send the link", "isCorrect": False},
                {"label": "Wait to see who actually shows up", "isCorrect": False},
            ],
            category="boys-girls",
            content_format="poll",
            tags=["poll"],
        )
    )
    hypothetical = evaluate_candidate(
        Candidate(
            prompt="If the last metro left without you, what would you do?",
            options=[
                {"label": "Book a cab and go home", "isCorrect": False},
                {"label": "Call a friend nearby", "isCorrect": False},
            ],
            category="boys-girls",
            content_format="poll",
            content_type="hypothetical",
            tags=["poll"],
        )
    )
    assert opinion.outcome == "approved"
    assert hypothetical.outcome == "approved"
    assert verify_moment(
        "If the last metro left without you, what would you do?",
        [
            {"label": "Book a cab and go home", "isCorrect": False},
            {"label": "Call a friend nearby", "isCorrect": False},
        ],
        scoring_mode="none",
        content_format="poll",
        tags=["poll"],
    ).publishable


def test_opinion_cards_do_not_need_factual_evidence() -> None:
    result = verify_moment(
        "Would you rather host a quiet dinner or a loud house party?",
        [{"label": "Quiet dinner", "isCorrect": False}, {"label": "Loud house party", "isCorrect": False}],
        scoring_mode="none",
        content_format="poll",
        tags=["poll"],
    )
    assert result.status == "not_required"
    assert result.publishable


def test_valid_sequence_puzzle_is_verified_without_external_evidence() -> None:
    result = verify_moment(
        "What comes next: 2, 4, 8, 16, …?",
        [
            {"label": "32", "isCorrect": True},
            {"label": "24", "isCorrect": False},
            {"label": "20", "isCorrect": False},
            {"label": "18", "isCorrect": False},
        ],
        scoring_mode="correct_option",
        content_format="quiz",
        tags=["quiz"],
    )
    assert result.status == VERIFIED


def test_wrong_quiz_answer_is_still_rejected() -> None:
    result = verify_moment(
        "What comes next: 2, 4, 8, 16, …?",
        [
            {"label": "24", "isCorrect": True},
            {"label": "32", "isCorrect": False},
            {"label": "20", "isCorrect": False},
            {"label": "18", "isCorrect": False},
        ],
        scoring_mode="correct_option",
        content_format="quiz",
        tags=["quiz"],
    )
    assert result.status == "rejected"


def test_generation_catalogue_source_is_not_the_public_category_list() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    refresh = (root / "scripts" / "refresh_feed_content.py").read_text(encoding="utf-8")
    catalog = (root / "backend" / "app" / "api" / "v1" / "catalog.py").read_text(encoding="utf-8")
    admin = (root / "backend" / "app" / "api" / "v1" / "admin.py").read_text(encoding="utf-8")
    inventory = (root / "backend" / "app" / "modules" / "content" / "inventory.py").read_text(encoding="utf-8")
    assert "/v1/admin/content/generation-categories" in refresh
    assert "category_available" in catalog
    assert "generation-categories" in admin
    assert "for slug in CATEGORIES" in inventory
    assert "publiclyHidden" in inventory
