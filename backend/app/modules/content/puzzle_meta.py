"""Shared word-puzzle metadata derived from the answer and concept key."""

from __future__ import annotations


def puzzle_letters(text: str) -> str:
    """Letters used for difficulty, including Devanagari marks."""
    return "".join(ch for ch in text or "" if ch.isalnum() or "\u0900" <= ch <= "\u097f")


def puzzle_difficulty(answer: str) -> str:
    size = len(puzzle_letters(answer))
    if size <= 4:
        return "easy"
    if size <= 7:
        return "medium"
    return "hard"


def puzzle_theme(category: str | None, concept_key: str | None) -> str:
    parts = str(concept_key or "").split(":")
    if len(parts) >= 5 and parts[0] == "word-puzzle" and parts[1] == "word-puzzles" and parts[4]:
        return parts[4]
    return category or ""
