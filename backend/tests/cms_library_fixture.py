"""Shared library data for the CMS detail lookup tests."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

NOW = datetime(2026, 6, 15, 12, tzinfo=UTC)
CATEGORIES = {slug: UUID(int=0xC000 + i) for i, slug in enumerate(("cricket", "bollywood", "maths", "mythology"))}
TOPICS = {
    "active": {"id": UUID(int=0xA001), "topic_name": "Final", "topic_status": "ACTIVE",
               "expires_at": NOW + timedelta(days=3), "source_reference": "https://example.com/topic"},
    "invalid": {"id": UUID(int=0xA002), "topic_name": "Rumour", "topic_status": "INVALIDATED",
                "expires_at": None, "source_reference": None},
    "expired": {"id": UUID(int=0xA003), "topic_name": "Old match", "topic_status": "EXPIRED",
                "expires_at": NOW - timedelta(days=3), "source_reference": None},
}


def moment_id(n: int) -> UUID:
    return UUID(int=0xABCDEF00_0000_0000_0000_000000000000 + n)


def moment(n: int, prompt: str, category: str = "cricket", **extra: Any) -> dict[str, Any]:
    created = NOW - timedelta(days=30) + timedelta(minutes=n)
    row = {
        "id": moment_id(n), "type": "pulse", "status": "live", "prompt": prompt, "prompt_hi": None,
        "content_lang": "en", "content_format": None, "content_type": "poll", "scoring_mode": "none",
        "prompt_image_key": None, "prompt_video_url": None, "starts_at": None, "ends_at": None,
        "created_at": created, "updated_at": created, "topic_id": None, "content_concept_id": None,
        "generation_batch_id": None, "source_reference": None, "quality_score": None,
        "quality_details": None, "last_verified_at": None, "content_class": None,
        "restricted_topic": "none", "category_id": CATEGORIES[category],
    }
    row.update(extra)
    return row


def item(n: int, item_id: str, item_type: str = "flag", **extra: Any) -> dict[str, Any]:
    created = NOW - timedelta(days=40) + timedelta(minutes=n)
    row = {
        "id": item_id, "type": item_type, "locale": "hi-IN" if item_id.endswith(".hi") else "en-IN",
        "categories": ["general-knowledge"], "tags": [], "difficulty": 0.5, "answer": None, "aliases": [],
        "attributes": {}, "media": [], "facts": [], "hints": [], "source": None, "status": "approved",
        "version": 1, "created_at": created, "updated_at": created, "content_concept_id": None,
        "expires_at": None,
    }
    row.update(extra)
    return row


def scenario() -> dict[str, Any]:
    """A small library covering every way two records can share a concept."""
    details = {
        "outcome": "approved", "verificationStatus": "verified",
        "dimensions": {"engagement": {"score": 80, "explanation": "ok"}},
        "verification": {"status": "verified", "evidence": [{"url": "https://example.com/e"}]},
    }
    moments = [
        # Exact prompt across categories, ignoring case and punctuation.
        moment(1, "Who opens the batting for India?", topic_id=TOPICS["active"]["id"], quality_score=0.75,
               quality_details=details, content_class="current_event", scoring_mode="correct_option"),
        moment(2, "WHO opens the batting, for India!!", "bollywood", status="retired"),
        # Reworded, contained, and unrelated prompts in one bucket.
        moment(3, "Should India pick a spinner for the Perth final?"),
        moment(4, "Pick a spinner for the Perth final tonight"),
        moment(5, "spinner perth"),
        moment(6, "Should India pick a spinner for the Perth final?", "mythology", content_lang="hi"),
        moment(7, "Best stadium food during a rain delay"),
        # Synonyms.
        moment(8, "Prefer watching movies in the cinema with friends?", "bollywood"),
        moment(9, "Prefer watching films in theatres with friends", "bollywood"),
        moment(10, "OTT weekend binge plans", "bollywood"),
        moment(11, "Streaming weekend binge plans again", "bollywood"),
        # Numbers must agree.
        moment(12, "What is 12 plus 30 in this puzzle?", "maths"),
        moment(13, "What is 12 plus 31 in this puzzle?", "maths"),
        moment(14, "In this puzzle what is 12 plus 30", "maths"),
        moment(15, "इस पहेली में १२ और ३० का योग", "maths", content_lang="hi"),
        moment(16, "पहेली में १२ और ३० का योग बताइए", "maths", content_lang="hi"),
        moment(17, "इस पहेली में १२ और ३१ का योग", "maths", content_lang="hi"),
        # Hindi translation links an English card to a Hindi card.
        moment(18, "Which bowler deserves the award?", prompt_hi="किस गेंदबाज को पुरस्कार मिलना चाहिए?"),
        moment(19, "किस गेंदबाज को पुरस्कार मिलना चाहिए", "bollywood", content_lang="hi"),
        moment(20, "Another English wording entirely", "mythology", prompt_hi="किस गेंदबाज को पुरस्कार मिलना चाहिए!"),
        moment(21, "Blank translation card", prompt_hi="  \u00a0"),
        # Shared concept id across languages and kinds.
        moment(22, "Arjuna and the target", "mythology", content_concept_id="concept:arjuna"),
        moment(23, "अर्जुन का लक्ष्य", "mythology", content_lang="hi", content_concept_id="concept:arjuna"),
        # Prompts with no word characters share the empty key.
        moment(24, "???", status="draft"),
        moment(25, "🔥🔥", "maths", status="closed"),
        moment(26, "Emoji translation", prompt_hi="🎉"),
        # Case folding outside ASCII.
        moment(27, "\u0130stanbul \u212aelvin derby", "bollywood"),
        moment(28, "i stanbul kelvin derby", "maths"),
        moment(29, "Single", "maths", content_concept_id=""),
        moment(30, "single!", "mythology"),
        # Lifecycle states.
        moment(31, "Invalidated topic card here", topic_id=TOPICS["invalid"]["id"], status="retired"),
        moment(32, "Expired topic card here", topic_id=TOPICS["expired"]["id"]),
        moment(33, "Ended card with low engagement", ends_at=NOW - timedelta(hours=1)),
        moment(34, "Skipped by most viewers lately", last_verified_at=NOW - timedelta(days=9),
               content_class="trending", source_reference="https://example.com/s"),
        moment(35, "Seasonal festival sweets", "mythology", quality_details={"editorialStatus": "invalidated"}),
        moment(36, "What is your favourite shot?", quality_score=0.9),
        moment(37, " ".join(f"longword{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(45)), "maths"),
        moment(38, "longwordaa longwordab", "maths"),
    ]
    items = [
        item(1, "flag.in", answer="India", source={"url": "https://example.com/in"}, hints=["Asia"]),
        item(2, "flag.in.hi", answer="भारत"),
        item(3, "flag.india2", answer="  INDIA! "),
        item(4, "food.india", "food", answer="India"),
        item(5, "choice.a", "choice_pair", attributes={"prompt": "Chai or coffee?", "a": "Chai"}),
        item(6, "choice.b", "choice_pair", attributes={"prompt": " ", "question": "chai or coffee"}),
        item(7, "choice.c", "choice_pair", attributes={"prompt": 5, "title": "Chai, or coffee"}),
        item(8, "choice.d", "choice_pair", answer="", attributes={"text": "CHAI OR COFFEE"}),
        item(9, "fact.one", "fact", facts=[{"text": "x"}]),
        item(10, "fact.one.hi", "fact"),
        item(11, "fact_one", "fact"),
        item(12, "fact.two", "fact", answer="   "),
        item(13, "fact.three", "fact", answer="😀"),
        item(14, "fact.four", "fact", answer="🎉"),
        item(15, "myth.arjuna", "myth_figure", answer="Arjuna", content_concept_id="concept:arjuna"),
        item(16, "emoji.arjuna", "emoji_mythology", answer="Partha", content_concept_id="concept:arjuna",
             status="retired"),
        item(17, "flag.old", answer="Burma", status="retired"),
        item(18, "flag.gone", answer="Ceylon", expires_at=NOW - timedelta(days=1), tags=["seasonal"]),
        item(19, "flag.draft", answer="Atlantis", status="draft", categories=[]),
        item(20, "x.hi.hi", "odd", answer="Odd"),
        item(21, "x.hi", "odd", answer="Other"),
        item(22, "x", "odd", answer="Third"),
    ]
    options = [
        {"id": UUID(int=0xB000 + n * 10 + j), "moment_id": row["id"], "label": f"Option {j}", "label_hi": None,
         "image_key": None, "is_correct": j == 0, "sort_order": j}
        for n, row in enumerate(moments) for j in range(2)
    ]
    tags = [(moment_id(1), "quiz"), (moment_id(3), "this_or_that"), (moment_id(35), "seasonal")]
    views = [(moment_id(1), "ANSWERED", 2), (moment_id(1), "SEEN", 1)]
    views += [(moment_id(34), "SKIPPED", 1)] * 5 + [(moment_id(34), "SEEN", 3)]
    return {
        "moments": moments, "items": items, "options": options, "tags": tags, "views": views,
        "responses": [moment_id(1), moment_id(7)], "likes": [moment_id(1)], "shares": [moment_id(1)],
        "audits": [
            ("item", "emoji.arjuna", "item.archive", NOW - timedelta(days=2)),
            ("item", "emoji.arjuna", "item.invalidate", NOW - timedelta(days=1)),
            ("item", "flag.old", "item.invalidate", NOW - timedelta(days=2)),
            ("item", "flag.old", "item.archive", NOW - timedelta(days=1)),
            ("moment", str(moment_id(1)), "moment.edit", NOW - timedelta(days=1)),
        ],
        "legacy_audits": [("moment", str(moment_id(1)), "moment.create", NOW - timedelta(days=5))],
    }


def _word(n: int, salt: str) -> str:
    letters = ""
    n += 26 * 26
    while n:
        n, r = divmod(n, 26)
        letters += chr(97 + r)
    return salt + letters


def add_filler(data: dict[str, Any], count: int) -> dict[str, Any]:
    """Grow the library with unrelated records spread over every bucket."""
    rng = random.Random(count)
    slugs = list(CATEGORIES)
    for i in range(count):
        n = 1000 + i
        # One word shared with a scenario card, so a loose filter would pick these up.
        prompt = f"India {_word(i, 'qa')} {_word(i, 'zb')} {_word(rng.randrange(10**6), 'xc')}?"
        row = moment(n, prompt, slugs[i % len(slugs)], content_lang="hi" if i % 8 >= 4 else "en",
                     content_concept_id=f"concept:filler-{i}", created_at=NOW - timedelta(days=60, minutes=i))
        data["moments"].append(row)
        data["options"].append({"id": UUID(int=0xD0000000 + i), "moment_id": row["id"], "label": "Yes",
                                "label_hi": None, "image_key": None, "is_correct": False, "sort_order": 0})
        data["tags"].append((row["id"], "quiz"))
        data["views"].append((row["id"], "SEEN", 1))
        data["responses"].append(row["id"])
        stamp = NOW - timedelta(days=60, minutes=i)
        data["items"].append(item(n, f"filler.{i}", ("flag", "fact", "choice_pair")[i % 3],
                                  answer=None if i % 3 else f"India {_word(i, 'qa')}",
                                  attributes={"prompt": f"Filler {_word(i, 'zb')}"},
                                  content_concept_id=f"concept:filler-{i}", created_at=stamp, updated_at=stamp,
                                  status="retired" if i % 10 == 0 else "approved"))
    return data


# Targets used by the scaling tests.
SCALE_TARGETS = [("moment", str(moment_id(1))), ("moment", str(moment_id(22))), ("moment", str(moment_id(18))),
                 ("item", "flag.in"), ("item", "emoji.arjuna"), ("item", "choice.a")]
