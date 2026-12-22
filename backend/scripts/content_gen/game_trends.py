"""Turn current live headlines into fresh this-or-that game pairs.

Polls and trivia stay on feed moments. Choice games read content packs, so each refresh
upserts a live set and the pack loader serves that set once it can fill a round.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.content_gen.catalog import load_trends, trends_for
from scripts.content_gen.taxonomy import ONBOARDING_SLUGS, normalize_slug

LIVE_TAG = "live"
MIN_LIVE_PAIRS = 8


def _short(topic: str, limit: int = 32) -> str:
    text = " ".join((topic or "").split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].strip()
    return (cut or text[: limit - 1]).rstrip(".,;:") + "…"


def _pair_id(locale: str, left: str, right: str) -> str:
    digest = hashlib.sha1(f"{locale}:{left}|{right}".encode()).hexdigest()[:12]
    prefix = "choice.live.hi" if locale.startswith("hi") else "choice.live.en"
    return f"{prefix}.{digest}"


def live_choice_items(*, folder: Path | None = None, now: datetime | None = None) -> list[dict[str, Any]]:
    """Fresh EN + HI choice pairs from the current trend files."""
    now = now or datetime.now(UTC)
    by_slug = load_trends(folder)
    topics: list[tuple[str, str]] = []
    for slug in ONBOARDING_SLUGS:
        key = normalize_slug(slug)
        for row in trends_for(key, folder=folder, now=now, rows=by_slug.get(key)):
            topic = str(row.get("topic") or "").strip()
            if topic:
                topics.append((key, topic))
    if len(topics) < 2:
        return []
    pairs: list[tuple[tuple[str, str], tuple[str, str]]] = []
    for i in range(0, len(topics) - 1, 2):
        pairs.append((topics[i], topics[i + 1]))
        if len(pairs) >= MIN_LIVE_PAIRS + 4:
            break
    if len(pairs) < MIN_LIVE_PAIRS:
        return []
    out: list[dict[str, Any]] = []
    for (slug_a, topic_a), (slug_b, topic_b) in pairs:
        cats = sorted({slug_a, slug_b, "india"})
        if "indian-foods" in cats:
            cats.append("food")
        left = _short(topic_a)
        right = _short(topic_b)
        out.append(
            {
                "id": _pair_id("en-IN", topic_a, topic_b),
                "type": "choice_pair",
                "locale": "en-IN",
                "categories": cats,
                "tags": [LIVE_TAG],
                "status": "approved",
                "attributes": {
                    "prompt": "Which story are you following?",
                    "a": {"label": left},
                    "b": {"label": right},
                    "split": 50,
                },
                "source": {"kind": "generated", "ref": "live-trends"},
            }
        )
        out.append(
            {
                "id": _pair_id("hi-IN", topic_a, topic_b),
                "type": "choice_pair",
                "locale": "hi-IN",
                "categories": cats,
                "tags": [LIVE_TAG],
                "status": "approved",
                "attributes": {
                    "prompt": "आज कौन सी खबर फॉलो कर रहे हो?",
                    "a": {"label": f"खबर: {left}"},
                    "b": {"label": f"खबर: {right}"},
                    "split": 50,
                },
                "source": {"kind": "generated", "ref": "live-trends"},
            }
        )
    return out
