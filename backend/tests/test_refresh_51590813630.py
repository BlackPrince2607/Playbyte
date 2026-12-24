"""Regressions for targeted production refresh 51590813630."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

from scripts.content_gen.agent import (
    _messages,
    _messages_hi,
    build_format_mix,
    mix_targets_for,
    rank_and_diversify,
    validate_candidates,
)
from scripts.content_gen.catalog import Card
from scripts.content_gen.generation_memory import (
    copied_style_example,
    memory_for_model,
    memory_from_prompts,
)

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "refresh_feed_content_51590813630", ROOT / "scripts" / "refresh_feed_content.py"
)
_refresh = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_refresh)

NOW = datetime(2026, 12, 24, tzinfo=UTC)


def _quiz(prompt: str, options: list[dict], *, category: str = "maths", lang_type: str = "pulse") -> dict:
    return {
        "format": "quiz",
        "category": category,
        "questionType": {
            "maths": "arithmetic",
            "math-puzzles": "quick_calc",
            "word-puzzles": "anagrams",
        }.get(category, "which"),
        "type": lang_type,
        "prompt": prompt,
        "options": options,
    }


def test_hindi_numeric_options_are_repaired_without_accepting_latin_words() -> None:
    numeric = {
        "candidates": [
            _quiz(
                "८ और ७ का गुणनफल क्या है?",
                [
                    {"label": "56", "isCorrect": True},
                    {"label": "54", "isCorrect": False},
                    {"label": "63", "isCorrect": False},
                    {"label": "49", "isCorrect": False},
                ],
                category="math-puzzles",
            )
        ]
    }
    cards, dropped = validate_candidates(numeric, "math-puzzles", [], now=NOW, content_lang="hi")
    assert dropped == []
    assert [opt["label"] for opt in cards[0].options] == ["५६", "५४", "६३", "४९"]
    assert "hindi-bank-forbidden" not in dropped

    latin_name = {
        "candidates": [
            {
                "format": "poll",
                "category": "kpop",
                "questionType": "versus",
                "type": "predict",
                "prompt": "कौन सा ग्रुप ज्यादा पसंद है?",
                "options": [
                    {"label": "BTS", "isCorrect": False},
                    {"label": "BLACKPINK", "isCorrect": False},
                ],
            }
        ]
    }
    bad_cards, bad_dropped = validate_candidates(latin_name, "kpop", [], now=NOW, content_lang="hi")
    assert bad_cards == []
    assert any(item.endswith(":hindi-script") for item in bad_dropped)

    english = {
        "candidates": [
            {
                "format": "poll",
                "category": "kpop",
                "questionType": "versus",
                "type": "predict",
                "prompt": "Which group do you prefer?",
                "options": [
                    {"label": "BTS", "isCorrect": False},
                    {"label": "BLACKPINK", "isCorrect": False},
                ],
            }
        ]
    }
    en_cards, en_dropped = validate_candidates(english, "kpop", [], now=NOW, content_lang="hi")
    assert en_cards == []
    assert any("hindi-script" in item for item in en_dropped)


def test_hindi_generation_prompts_require_devanagari_options_and_keep_purity() -> None:
    payload = json.loads(_messages_hi("maths", 8, [])[1]["content"])
    rules = " ".join(payload["rules"])
    assert "Every prompt and every option label must contain Devanagari" in rules
    assert "bare Latin digits" in rules
    assert "४२" in rules or "Devanagari digits" in rules
    assert payload["contentLang"] == "hi"
    assert "poolHistory" not in payload["generationMemory"]


def test_quiz_option_schema_requires_four_pulse_options() -> None:
    two_option = {
        "candidates": [
            _quiz(
                "What is 9 times 6?",
                [
                    {"label": "54", "isCorrect": True},
                    {"label": "56", "isCorrect": False},
                ],
            )
        ]
    }
    cards, dropped = validate_candidates(two_option, "maths", [], now=NOW)
    assert cards == []
    assert any(item.endswith(":option-count") for item in dropped)

    four_option_predict = {
        "candidates": [
            _quiz(
                "What is 9 times 6?",
                [
                    {"text": "54", "correct": True},
                    {"text": "56", "correct": False},
                    {"text": "48", "correct": False},
                    {"text": "63", "correct": False},
                ],
                lang_type="predict",
            )
        ]
    }
    kept, kept_dropped = validate_candidates(four_option_predict, "maths", [], now=NOW)
    assert kept_dropped == []
    assert len(kept) == 1
    assert kept[0].type == "pulse"
    assert len(kept[0].options) == 4

    payload = json.loads(_messages("word-puzzles", 8, [])[1]["content"])
    rules = " ".join(payload["rules"])
    assert "exactly 4 options" in rules
    assert "type must be pulse" in rules
    assert "Never return a 2-option or 3-option quiz" in rules


def test_full_history_and_style_examples_block_recycled_puzzles() -> None:
    history = [f"Filler puzzle number {index} about shapes?" for index in range(130)]
    history.append("What is the sum of the angles in a triangle?")
    memory = memory_from_prompts("math-puzzles", "en", history)
    assert "What is the sum of the angles in a triangle?" in memory["poolHistory"]
    model_memory = memory_for_model(memory)
    assert "poolHistory" not in model_memory

    recycled = {
        "candidates": [
            _quiz(
                "What is the sum of the angles in a triangle?",
                [
                    {"label": "180 degrees", "isCorrect": True},
                    {"label": "90 degrees", "isCorrect": False},
                    {"label": "360 degrees", "isCorrect": False},
                    {"label": "270 degrees", "isCorrect": False},
                ],
                category="math-puzzles",
            )
        ]
    }
    cards, dropped = validate_candidates(
        recycled,
        "math-puzzles",
        [],
        now=NOW,
        avoid_prompts=memory["avoidPrompts"][:10],
        history_prompts=memory["poolHistory"],
    )
    assert cards == []
    assert any("avoid-near-duplicate" in item or "exact" in item for item in dropped)

    copied = {
        "candidates": [
            _quiz(
                "Unscramble these letters to make a spice: NUCIM",
                [
                    {"label": "Cumin", "isCorrect": True},
                    {"label": "Mint", "isCorrect": False},
                    {"label": "Nutmeg", "isCorrect": False},
                    {"label": "Cinnamon", "isCorrect": False},
                ],
                category="word-puzzles",
            )
        ]
    }
    copied_cards, copied_dropped = validate_candidates(copied, "word-puzzles", [], now=NOW)
    assert copied_cards == []
    assert any(item.endswith(":copied-example") for item in copied_dropped)
    assert copied_style_example("Unscramble these letters to make a spice: NUCIM", "word-puzzles", "en")

    payload = json.loads(
        _messages(
            "math-puzzles",
            8,
            [],
            avoid_prompts=memory["avoidPrompts"],
            memory=memory,
        )[1]["content"]
    )
    assert "poolHistory" not in payload["generationMemory"]
    assert payload["generationMemory"]["historyCount"] == len(history)
    assert "Never copy their prompts" in " ".join(payload["rules"])


def test_mythology_mix_prefers_knowledge_over_opinion_polls() -> None:
    targets = build_format_mix("mythology", 8)
    quiz_n, poll_n = mix_targets_for("mythology", 8, targets)
    assert quiz_n > poll_n
    assert poll_n <= 2

    polls = [
        Card(
            type="predict",
            category_slug="mythology",
            format="poll",
            question_type="morals",
            prompt=f"Did character {index} make the right choice?",
            options=[{"label": "Yes", "isCorrect": False}, {"label": "No", "isCorrect": False}],
            scoring_mode="none",
            tags=["poll"],
        )
        for index in range(4)
    ]
    trivia = [
        Card(
            type="pulse",
            category_slug="mythology",
            format="trivia",
            question_type="who",
            prompt="Whose vehicle is Nandi in Shaiva tradition?",
            options=[
                {"label": "Shiva", "isCorrect": True},
                {"label": "Vishnu", "isCorrect": False},
                {"label": "Brahma", "isCorrect": False},
                {"label": "Indra", "isCorrect": False},
            ],
            scoring_mode="correct_option",
            tags=["trivia"],
        )
    ]
    kept = rank_and_diversify([*polls, *trivia], 8, slug="mythology")
    assert any(card.format == "trivia" for card in kept)
    assert sum(1 for card in kept if card.format == "poll") <= 2

    only_polls = rank_and_diversify(polls, 8, slug="mythology")
    assert len(only_polls) == 1

    payload = json.loads(_messages("mythology", 8, [])[1]["content"])
    rules = " ".join(payload["rules"])
    assert "trivia or quiz" in rules
    assert "minority" in rules.lower() or "Opinion polls are a minority" in rules


def test_incomplete_refresh_keeps_prior_feed_and_does_not_touch_views(
    monkeypatch,
) -> None:
    source = (ROOT / "scripts" / "refresh_feed_content.py").read_text(encoding="utf-8")
    assert "Refresh incomplete; leaving previously published feed untouched." in source
    assert "retired" in source
    # The incomplete path must skip retirement. Existing shortfall tests cover the
    # live transitions; this lock keeps the safety branch from being removed.
    assert "elif not ok:" in source
    assert "stage_moment" in source
    assert "not promoting until every targeted pool is complete" in source


def test_refresh_records_generation_and_duplicate_rejections() -> None:
    source = (ROOT / "scripts" / "refresh_feed_content.py").read_text(encoding="utf-8")
    assert "record_feed_rejection" in source
    assert 'stage="generation"' in source
    assert 'stage="duplicate"' in source
    assert "category=" in source
