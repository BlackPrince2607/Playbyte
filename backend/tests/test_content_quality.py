import importlib.util
from pathlib import Path

import pytest

from app.modules.content.duplicates import PublishedPrompt, shared_concept
from app.modules.content.lifecycle import concept_id
from app.modules.content.quality import (
    Candidate,
    QualityThresholds,
    QualityWeights,
    configured_thresholds,
    evaluate_candidate,
    evaluate_game_item,
)

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("refresh_feed_content", ROOT / "scripts" / "refresh_feed_content.py")
_refresh = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_refresh)
retirement_candidates = _refresh.retirement_candidates



def poll(prompt: str, labels: list[str], **kwargs) -> Candidate:
    return Candidate(
        prompt=prompt,
        options=[{"label": label, "isCorrect": False} for label in labels],
        category=kwargs.pop("category", "bollywood"),
        content_format=kwargs.pop("content_format", "poll"),
        tags=["poll"],
        **kwargs,
    )


def quiz(prompt: str, options: list[tuple[str, bool]], **kwargs) -> Candidate:
    return Candidate(
        prompt=prompt,
        options=[{"label": label, "isCorrect": correct} for label, correct in options],
        category=kwargs.pop("category", "general-knowledge"),
        content_format=kwargs.pop("content_format", "trivia"),
        scoring_mode="correct_option",
        tags=kwargs.pop("tags", ["trivia"]),
        verification_status=kwargs.pop("verification_status", "verified"),
        **kwargs,
    )


def test_quality_scoring_returns_structured_dimensions_and_ignores_self_report() -> None:
    result = evaluate_candidate(
        poll(
            "King trailer: did the interval twist earn a theatre repeat?",
            ["Watch it again", "One viewing was enough"],
            self_reported_score=0.1,
        )
    )
    payload = result.to_dict()
    assert set(payload["dimensions"]) == {
        "factual_accuracy",
        "relevance_freshness",
        "engagement",
        "language_quality",
        "originality",
    }
    for dimension in payload["dimensions"].values():
        assert "score" in dimension and dimension["explanation"]
    assert payload["selfReportedScoreIgnored"] == 0.1
    assert result.outcome == "approved"
    assert result.overall_score >= 90
    weights = QualityWeights().as_dict()
    assert round(sum(weights.values()), 5) == 1
    assert weights["factual_accuracy"] == 0.25


def test_mandatory_rejection_overrides_a_high_score() -> None:
    result = evaluate_candidate(
        poll(
            "This trailer is trending everywhere. Did the twist work?",
            ["The twist worked", "The twist fell flat"],
            content_class="trending",
        )
    )
    assert "unsupported-current-event" in result.rejection_reasons
    assert result.outcome == "rejected"


def test_incorrect_trivia_answer_is_rejected() -> None:
    result = evaluate_candidate(
        quiz("What is 12 + 8?", [("18", True), ("20", False), ("22", False)], category="maths", content_format="quiz", tags=["quiz"])
    )
    assert "incorrect-answer" in result.rejection_reasons
    assert result.outcome == "rejected"
    correct = evaluate_candidate(
        quiz("What is 12 + 8?", [("18", False), ("20", True), ("22", False)], category="maths", content_format="quiz", tags=["quiz"])
    )
    assert correct.verification_status == "verified"
    assert correct.outcome == "approved"
    word_problem = evaluate_candidate(
        quiz(
            "If a box has 8 chocolates and you eat 3, how many are left?",
            [("5", True), ("3", False), ("8", False), ("11", False)],
            category="math-puzzles",
            content_format="quiz",
            tags=["quiz"],
        )
    )
    assert word_problem.verification_status == "verified"
    assert word_problem.outcome == "approved"


def test_retrieved_evidence_lets_quality_approve_verified_trivia(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.modules.content.verification._fetch",
        lambda url: "The report says Sanju Samson scored 67 off 33 in the match.",
    )
    evidenced = evaluate_candidate(
        quiz(
            "How many runs did Sanju Samson score?",
            [("67", True), ("33", False), ("102", False), ("43", False)],
            verification_status=None,
            evidence=[{"source": "https://www.espncricinfo.com/match", "excerpt": "Sanju Samson scored 67 off 33"}],
        )
    )
    assert evidenced.verification_status == "verified"
    assert evidenced.outcome == "approved"


def test_ambiguous_question_is_rejected() -> None:
    result = evaluate_candidate(
        quiz("Which is better for a quiz about planets?", [("Mars", True), ("Venus", False)])
    )
    assert "ambiguous-question" in result.rejection_reasons
    assert result.outcome == "rejected"


def test_multiple_correct_answers_are_rejected() -> None:
    result = evaluate_candidate(
        quiz("Which planet is known as the Red Planet?", [("Mars", True), ("Venus", True), ("Jupiter", False)])
    )
    assert "multiple-correct-answers" in result.rejection_reasons
    assert result.outcome == "rejected"


def test_poor_quality_poll_is_rejected() -> None:
    result = evaluate_candidate(poll("Who is your favourite actor?", ["Shah Rukh Khan", "Aamir Khan"]))
    assert "meaningless-poll" in result.rejection_reasons
    assert result.outcome == "rejected"
    generic = evaluate_candidate(
        poll("Homemade comfort: What would you choose?", ["Khichdi", "Dal rice"], category="indian-foods", content_format="this_or_that")
    )
    assert "meaningless-poll" in generic.rejection_reasons
    hindi = evaluate_candidate(
        poll("किसके साथ खेलना चाहोगे?", ["रोहित", "विराट"], category="football", content_format="this_or_that", language="hi")
    )
    assert "meaningless-poll" in hindi.rejection_reasons
    bare = evaluate_candidate(poll("What would you choose?", ["Tea", "Coffee"]))
    assert "meaningless-poll" in bare.rejection_reasons
    hindi_choice = evaluate_candidate(
        poll("आप क्या चुनेंगे?", ["चाय", "कॉफ़ी"], language="hi")
    )
    assert "meaningless-poll" in hindi_choice.rejection_reasons
    pair = evaluate_game_item(
        {
            "id": "choice.live.en.abc",
            "type": "choice_pair",
            "locale": "en-IN",
            "categories": ["cricket", "bollywood", "india"],
            "status": "approved",
            "attributes": {
                "prompt": "Which story are you following?",
                "a": {"label": "Match report"},
                "b": {"label": "Film trailer"},
            },
            "source": {"kind": "generated", "ref": "live-trends"},
        }
    )
    assert "meaningless-poll" in pair
    assert "unrelated-comparison" in pair


def test_duplicate_concepts_are_rejected_including_closed_cards() -> None:
    history = [
        PublishedPrompt(
            prompt="King trailer: did the interval twist earn a theatre repeat?",
            language="en",
            concept_id="concept:king-trailer",
            status="retired",
        )
    ]
    result = evaluate_candidate(
        poll(
            "Did the interval twist in the King trailer earn a theatre repeat?",
            ["Watch it again", "One viewing was enough"],
            history=history,
        )
    )
    assert any("duplicate" in reason for reason in result.rejection_reasons)
    assert result.outcome == "rejected"


def test_english_language_quality() -> None:
    result = evaluate_candidate(
        poll(
            "As an AI, let's dive into the tapestry of this film debate.",
            ["The ending worked", "The ending dragged"],
        )
    )
    assert "poor-language-quality" in result.rejection_reasons
    assert result.dimensions["language_quality"].score < 75


def test_hindi_language_quality() -> None:
    good = evaluate_candidate(
        poll(
            "किंग के ट्रेलर का इंटरवल ट्विस्ट दोबारा देखने लायक था?",
            ["फिर से देखूँगा", "एक बार काफी था"],
            language="hi",
        )
    )
    assert good.outcome == "approved"
    bad = evaluate_candidate(
        poll(
            "Kya scene hai for the new trailer release today?",
            ["अभी देखूँगा", "बाद में देखूँगा"],
            language="hi",
        )
    )
    assert "poor-language-quality" in bad.rejection_reasons
    assert bad.outcome == "rejected"


def test_cross_language_concept_matching() -> None:
    english = shared_concept("king trailer interval twist", "Did the King trailer twist work?")
    hindi = concept_id("king trailer interval twist", "किंग ट्रेलर का ट्विस्ट कैसा था?")
    assert english == hindi
    result = evaluate_candidate(
        poll(
            "किंग के ट्रेलर का इंटरवल ट्विस्ट दोबारा देखने लायक था?",
            ["फिर से देखूँगा", "एक बार काफी था"],
            language="hi",
            concept_id=english,
            history=[
                PublishedPrompt(
                    prompt="King trailer: did the interval twist earn a theatre repeat?",
                    language="en",
                    concept_id=english,
                )
            ],
        )
    )
    assert not any("duplicate" in reason for reason in result.rejection_reasons)


def test_category_format_restrictions() -> None:
    result = evaluate_candidate(
        poll("Which puzzle style feels more fun tonight?", ["Anagrams", "Riddles"], category="word-puzzles")
    )
    assert "category-format-restriction" in result.rejection_reasons
    publication = (ROOT / "backend" / "app" / "modules" / "content" / "publication.py").read_text(encoding="utf-8")
    assert "This category accepts quiz content only." in publication


def test_insufficient_inventory_does_not_reduce_quality_threshold() -> None:
    thresholds = configured_thresholds()
    assert thresholds.approve == 90
    assert thresholds.review == 75
    demand = (ROOT / "backend" / "app" / "modules" / "content" / "demand.py").read_text(encoding="utf-8")
    assert "CONTENT_QUALITY_APPROVE_THRESHOLD" not in demand
    weak = evaluate_candidate(
        poll("Who is your favourite actor?", ["Shah Rukh Khan", "Aamir Khan"]),
        thresholds=QualityThresholds(),
    )
    assert weak.outcome == "rejected"
    source = (ROOT / "backend" / "scripts" / "content_gen" / "agent.py").read_text(encoding="utf-8")
    assert 'if verdict.outcome == "rejected":' in source


def test_quality_monitoring_fields_are_exposed() -> None:
    admin = (ROOT / "backend" / "app" / "api" / "v1" / "admin.py").read_text(encoding="utf-8")
    report = (ROOT / "backend" / "app" / "modules" / "content" / "quality_monitoring.py").read_text(encoding="utf-8")
    assert 'result["quality"]' in admin
    for field in (
        "averageQualityByCategory",
        "averageQualityByLanguage",
        "rejectionRate",
        "rejectionReasons",
        "factualVerificationFailures",
        "duplicateRejections",
        "weakPollRate",
        "invalidQuizRate",
        "approvalRate",
        "humanReviewQueue",
        "qualityTrends",
    ):
        assert field in report
    assert '"topicsByStatus"' in admin


def test_failed_verification_preserves_existing_valid_content() -> None:
    live = [
        {
            "id": "live-1",
            "prompt": "King trailer: did the interval twist earn a theatre repeat?",
            "contentLang": "en",
            "status": "live",
            "contentConceptId": "concept:king",
        }
    ]
    assert retirement_candidates(live, []) == []
    refresh = (ROOT / "scripts" / "refresh_feed_content.py").read_text(encoding="utf-8")
    assert "Nothing published; keeping the" in refresh
    migration = (ROOT / "supabase" / "migrations" / "0021_content_quality.sql").read_text(encoding="utf-8")
    assert "DROP TABLE" not in migration.upper()


def test_unverified_trivia_is_held_for_review() -> None:
    result = evaluate_candidate(
        quiz(
            "Which river flows through Varanasi?",
            [("Ganga", True), ("Yamuna", False), ("Godavari", False)],
            verification_status=None,
        )
    )
    assert result.verification_status == "unverified"
    assert result.outcome == "review"


def test_word_puzzle_rejects_wrong_solution() -> None:
    result = evaluate_candidate(
        quiz(
            "Unscramble the anagram: PLEAP",
            [("MANGO", True), ("APPLE", False)],
            category="word-puzzles",
            content_format="quiz",
            tags=["quiz"],
        )
    )
    assert "broken-puzzle" in result.rejection_reasons
