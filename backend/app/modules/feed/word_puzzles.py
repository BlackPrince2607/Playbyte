"""Eligibility for category-specific word puzzles in the shared feed."""

from __future__ import annotations

from typing import Any

PUZZLE_TYPES = frozenset(
    {
        "anagrams",
        "missing_letters",
        "word_completion",
        "clues",
        "associations",
        "odd_one_out",
        "hidden_words",
        "riddles",
        "synonyms",
    }
)


def is_word_puzzle(moment: Any) -> bool:
    category = getattr(getattr(moment, "category", None), "slug", "") or ""
    if category == "word-puzzles":
        return True
    content_type = str(getattr(moment, "content_type", "") or "")
    return content_type in PUZZLE_TYPES


def puzzle_theme(moment: Any) -> str:
    details = getattr(moment, "quality_details", None)
    if isinstance(details, dict):
        puzzle = details.get("puzzle")
        if isinstance(puzzle, dict) and puzzle.get("theme"):
            return str(puzzle["theme"])
        if details.get("puzzleTheme"):
            return str(details["puzzleTheme"])
    category = getattr(getattr(moment, "category", None), "slug", "") or ""
    return category


def word_puzzle_allowed(moment: Any, interest_slugs: set[str]) -> bool:
    """Word puzzles follow selected categories. No interests keeps the existing fallback."""
    if not is_word_puzzle(moment):
        return True
    if not interest_slugs:
        return True
    theme = puzzle_theme(moment)
    category = getattr(getattr(moment, "category", None), "slug", "") or ""
    if theme in interest_slugs or category in interest_slugs:
        return True
    return False
