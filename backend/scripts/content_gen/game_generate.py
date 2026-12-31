"""Generate mini-game candidates for inventory replenishment.

The model proposes candidates only. Publication still requires the shared
validation, quality, duplicate, and verification gates.
"""

from __future__ import annotations

from typing import Any

from app.modules.content.game_replenish import EMOJI_PACKS, FACTUAL_AI_PACKS, prepare_generated_item
from scripts.content_gen.agent import call_openai

_PROMPTS = {
    "flag": "country flag questions. Each answer is a country. media emoji must be that country's flag.",
    "indian_state": "Indian state or union territory questions with a clear answer and two hints.",
    "food": "dish questions. Include an emoji clue and two hints that do not name the dish.",
    "landmark": "landmark questions. Include an emoji clue and two hints that do not name the landmark.",
    "cricketer": "cricketer identification questions with two hints that do not name the player.",
    "footballer": "footballer identification questions with two hints that do not name the player.",
    "myth_figure": "mythology figure questions with two hints that do not name the figure.",
    "emoji_movie": "movie titles encoded only as emoji, plus two hints that do not contain the title.",
    "emoji_phrase": "phrases or idioms encoded as emoji, plus two hints that do not contain the phrase.",
    "emoji_word": "single words encoded as emoji, plus two hints that do not contain the word.",
    "emoji_song": "song titles encoded as emoji, plus two hints that do not contain the title.",
    "emoji_cricket": "cricketers encoded as emoji, plus two hints that do not contain the name.",
    "emoji_football": "footballers encoded as emoji, plus two hints that do not contain the name.",
    "emoji_mythology": "mythological figures encoded as emoji, plus two hints that do not contain the name.",
    "choice_pair": "this-or-that pairs with a specific prompt and two distinct, interesting options.",
}


class GeneratedBatch(list):
    """Prepared candidates, plus how many model items were discarded while preparing them."""

    malformed = 0
    surplus = 0


def generate_game_candidates(pack_id: str, locale: str, count: int, existing_answers: list[str]) -> list[dict[str, Any]]:
    if count < 1:
        return []
    language = "Hindi" if locale.lower().startswith("hi") else "English"
    factual = pack_id in FACTUAL_AI_PACKS
    evidence_rule = (
        "Each factual item must include evidence: [{source: https URL on wikipedia.org, britannica.com, or another allowed reference site, excerpt: copy one exact sentence from that page that contains the answer or a listed alias}]. Do not paraphrase the excerpt. For Hindi answers, include the English name in aliases."
        if factual
        else "Do not invent factual claims that the clue cannot support."
    )
    script_rule = (
        "Every player-facing string must be Hindi in Devanagari."
        if locale.lower().startswith("hi")
        else "Every player-facing string must be English."
    )
    messages = [
        {
            "role": "system",
            "content": (
                "You write playable mini-game questions. Return JSON only: "
                '{"items":[{"conceptKey":"stable-english-concept","answer":"...","aliases":[],"hints":["...","..."],'
                '"categories":["..."],"difficulty":0.4,"media":[{"kind":"emoji","value":"..."}],'
                '"attributes":{},"evidence":[{"source":"https://...","excerpt":"..."}]}]}. '
                "Do not include quality scores. Do not repeat existing answers."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Create {count} new {language} items for {_PROMPTS[pack_id]} "
                f"{script_rule} {evidence_rule} "
                f"Avoid these existing answers: {existing_answers[:80]}. "
                "conceptKey must be the same English concept id for a Hindi translation of the same question."
            ),
        },
    ]
    payload = call_openai(messages)
    raw_items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list):
        raise ValueError("Game generator did not return items")
    prepared = GeneratedBatch()
    prepared.surplus = max(0, len(raw_items) - count)
    for raw in raw_items[:count]:
        if isinstance(raw, dict):
            prepared.append(prepare_generated_item(pack_id, locale, raw))
        else:
            prepared.malformed += 1
    return prepared


def supports_generation(pack_id: str) -> bool:
    return pack_id in _PROMPTS and (pack_id in FACTUAL_AI_PACKS or pack_id in EMOJI_PACKS or pack_id == "choice_pair")
