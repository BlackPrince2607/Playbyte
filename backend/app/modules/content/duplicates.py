"""Duplicate checks across published history, languages, and game content."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.modules.content.lifecycle import concept_id, normalize_text, normalized_hash

# Keep every number. One- and two-digit values are the difference between math cards.
_TOKEN_RE = re.compile(r"[0-9]+|[\u0966-\u096f]+|[a-z\u0900-\u097f]{3,}")


def tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(normalize_text(text)))


def token_similarity(a: str, b: str) -> float:
    left, right = tokens(a), tokens(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


@dataclass(frozen=True)
class PublishedPrompt:
    prompt: str
    language: str
    concept_id: str | None = None
    topic_id: str | None = None
    status: str = "live"
    source: str = "moment"


def duplicate_reason(
    *,
    prompt: str,
    language: str,
    concept: str | None,
    topic_id: str | None,
    history: list[PublishedPrompt],
    game_prompts: list[str] | None = None,
    similarity_threshold: float | None = None,
    topic_threshold: float | None = None,
    game_threshold: float | None = None,
) -> str | None:
    from app.modules.runtime_config.store import current_config

    duplicates = current_config()["duplicates"]
    near = float(duplicates["nearSimilarity"] if similarity_threshold is None else similarity_threshold)
    topic = float(duplicates["topicSimilarity"] if topic_threshold is None else topic_threshold)
    game = float(duplicates["gameNearSimilarity"] if game_threshold is None else game_threshold)
    digest = normalized_hash(prompt)
    for row in history:
        if normalized_hash(row.prompt) == digest and row.language == language:
            return "exact-duplicate"
        if row.language == language and token_similarity(prompt, row.prompt) >= near:
            return "near-duplicate"
        if concept and row.concept_id and concept == row.concept_id and row.language == language:
            return "concept-duplicate"
        if (
            topic_id
            and row.topic_id
            and topic_id == row.topic_id
            and row.language == language
            and token_similarity(prompt, row.prompt) >= topic
        ):
            return "topic-duplicate"
    for game_prompt in game_prompts or []:
        if normalized_hash(game_prompt) == digest:
            return "game-duplicate"
        if token_similarity(prompt, game_prompt) >= game:
            return "game-near-duplicate"
    return None


def shared_concept(concept_key: str | None, prompt: str, answer: str | None = None) -> str:
    return concept_id(concept_key, prompt, answer=answer)


def quality_score(prompt: str, options: list[str], *, model_score: float | None = None) -> float:
    """Heuristic quality in 0..1. A supplied model score is capped by structural checks."""
    text = (prompt or "").strip()
    score = 1.0
    if len(text) < 12:
        score -= 0.4
    if len(text) > 140:
        score -= 0.2
    labels = [label.strip().lower() for label in options if label and label.strip()]
    if len(labels) < 2:
        score -= 0.5
    if len(labels) != len(set(labels)):
        score -= 0.4
    if model_score is not None:
        score = min(score, max(0.0, min(1.0, float(model_score))))
    return max(0.0, round(score, 3))


def factual_source_issue(
    *,
    is_factual: bool,
    content_class: str | None,
    source_reference: str | None,
    brief_id: str | None = None,
) -> str | None:
    if not is_factual:
        return None
    if content_class not in {"trending", "current_event"}:
        return None
    if (source_reference or "").strip() or (brief_id or "").strip():
        return None
    return "missing-source-reference"
