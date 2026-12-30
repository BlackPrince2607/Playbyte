"""Maths and word puzzles built and checked without model calls."""

from __future__ import annotations

import random
from typing import Any

from app.modules.content.duplicates import PublishedPrompt, token_similarity
from app.modules.content.math_duplicates import math_repeat_reason
from app.modules.content.math_templates import TEMPLATES, draw
from scripts.content_gen.grounded import Card, PoolResult, quality_issue

_TYPES = {"maths": {"arithmetic": "arithmetic", "percentages": "percentages", "ratios": "ratios", "patterns": "arithmetic"},
          "math-puzzles": {"arithmetic": "quick_calc", "percentages": "quick_calc", "ratios": "number_puzzles",
                           "patterns": "patterns"}}


def _math_card(category: str, language: str, template, rng: random.Random) -> Card:
    prompt, answer, values = draw(template, language, rng)
    step = max(1, round(answer * 0.1))
    offsets = [d * step for d in (-3, -2, -1, 1, 2, 3) if answer + d * step > 0]
    numbers = [answer, *(answer + d for d in rng.sample(offsets, 3))]
    rng.shuffle(numbers)
    unit = template.unit[language]
    labels = [unit.format(n) for n in numbers]
    return Card(kind="quiz", prompt=prompt, labels=labels, labels_en=[str(n) for n in numbers], correct=numbers.index(answer),
                prompt_en=prompt if language == "en" else "", content_format="quiz", content_type=_TYPES[category][template.kind],
                theme=f"math:{template.key}", concept=f"math:{template.key}:{'-'.join(map(str, values))}",
                visual=[str(v) for v in values])


def _word_cards(language: str, rng: random.Random):
    from scripts.content_gen.word_puzzles import (
        _BANKS,
        TOPIC_PUZZLE_CATEGORIES,
        _clusters,
        puzzle_card,
    )

    entries = [(slug, entry) for slug in TOPIC_PUZZLE_CATEGORIES for entry in _BANKS[slug][language]]
    rng.shuffle(entries)
    for slug, entry in entries:
        if " " in entry[0] or "्" in entry[0] or not 4 <= len(_clusters(entry[0])) <= 8:
            continue
        bank = list(_BANKS[slug][language])
        rng.shuffle(bank)
        fmt = rng.choice(("anagrams", "missing_letters"))
        built = puzzle_card(slug, language, fmt, entry, bank, rng)
        if built is None:
            continue
        labels = [str(o["label"]) for o in built.options]
        correct = next(i for i, o in enumerate(built.options) if o["isCorrect"])
        head, shown = built.prompt.rsplit(":", 1)
        shown = shown.strip().upper()
        if language == "en":
            topic = head.removesuffix(" unscramble").removesuffix(" complete the word").removesuffix(entry[2]).strip()
            head = f"{topic} ({entry[2]}) — {'unscramble' if fmt == 'anagrams' else 'complete the word'}"
        prompt = f"{head}: {shown}"
        yield Card(kind="quiz", prompt=prompt, labels=labels, labels_en=labels if language == "en" else [],
                   correct=correct, prompt_en=prompt if language == "en" else "", content_format="quiz",
                   content_type=fmt, theme=f"word:{slug}", concept=f"word:{language}:{labels[correct].lower()}",
                   visual=list(shown.upper()) if language == "en" else [])


def generate_puzzles(job: dict[str, Any], *, history: list[PublishedPrompt], settings: dict[str, Any] | None = None,
                     rng: random.Random | None = None, result: PoolResult | None = None) -> PoolResult:
    category, language, target = job["category"], job["language"], int(job["count"])
    rng = rng or random.Random()
    result = result or PoolResult(category, language, target)
    result.counts["attempted"] += 1
    prompts = [row.prompt for row in history if row.language == language]

    def candidates():
        if category == "word-puzzles":
            yield from _word_cards(language, rng)
            return
        order = list(TEMPLATES)
        for _ in range(8):
            rng.shuffle(order)
            for template in order:
                yield _math_card(category, language, template, rng)

    tried = 0
    for card in candidates():
        if len(result.cards) >= target or tried >= 60:
            break
        if any(card.theme == other.theme for other in result.cards):
            continue
        tried += 1
        result.counts["generated"] += 1
        issue = None
        if category != "word-puzzles":
            issue = math_repeat_reason(card.prompt, [*prompts, *(c.prompt for c in result.cards)])
        issue = issue or next(("near-duplicate-in-batch" for c in result.cards if token_similarity(card.prompt, c.prompt) >= 0.5), None)
        issue = issue or quality_issue(card, category=category, language=language, history=history, settings=settings)
        if issue:
            result.reject(card.prompt, "validation", issue)
            continue
        result.counts["validated"] += 1
        result.counts["verified"] += 1
        result.cards.append(card)
    if not result.cards:
        result.error = "no-new-puzzles"
    return result
