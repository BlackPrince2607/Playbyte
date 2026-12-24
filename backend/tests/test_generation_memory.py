"""Regression coverage for refresh 51553340070 generation shortfalls."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from app.common.admin import require_admin, require_admin_manager
from app.common.auth import Actor
from app.infrastructure.postgres.db import get_session
from app.main import create_app
from app.modules.content.duplicates import PublishedPrompt, duplicate_reason
from scripts.content_gen.agent import _messages, _messages_hi, near_duplicate_prompt
from scripts.content_gen.catalog import Card
from scripts.content_gen.generation_memory import (
    memory_from_prompts,
    select_avoid_prompts,
    superficial_variation,
)

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "refresh_feed_content_memory", ROOT / "scripts" / "refresh_feed_content.py"
)
_refresh = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_refresh)

FAILED_POOLS = (
    ("mythology", "en"),
    ("kpop", "hi"),
    ("math-puzzles", "en"),
    ("math-puzzles", "hi"),
    ("word-puzzles", "en"),
    ("word-puzzles", "hi"),
    ("maths", "en"),
    ("maths", "hi"),
)

HISTORY = {
    ("mythology", "en"): [
        "Which quality do you value more?",
        "The Mahabharata war is set mainly around which place?",
        "Who is Sita's husband in the Ramayana?",
    ],
    ("kpop", "hi"): [
        "कौन सा कॉन्सेप्ट ज्यादा एंटरटेनिंग है - रोमांटिक या मस्ती-भरा?",
        "आप किस कॉन्सेप्ट को चुनेंगे — क्यूट या डार्क?",
    ],
    ("math-puzzles", "en"): [
        "Calculate 25% of ₹800.",
        "What comes next: 2, 4, 8, 16, …?",
        "A shirt costs ₹800. 25% off is…",
    ],
    ("math-puzzles", "hi"): [
        "आगे क्या: 2, 4, 8, 16, …?",
        "आपको पहेलियाँ हल करने के बाद कैसा महसूस होता है?",
    ],
    ("word-puzzles", "en"): [
        "Unscramble these letters to make a fruit: PLEAP",
        "Fill in the blanks: C_FF__",
        "I have keys but no locks, space but no room. What am I?",
    ],
    ("word-puzzles", "hi"): [],
    ("maths", "en"): [
        "How many sides does a hexagon have?",
        "What is 60% of ₹1500?",
        "Half of 100 is…",
        "What is 20% of ₹500?",
        "What is 25% of ₹800?",
    ],
    ("maths", "hi"): [
        "समकोण त्रिकोण का कोण क्या होता है?",
        "एक दिन में कितने घंटे होते हैं?",
    ],
}

REJECTIONS = [
    {
        "category": "mythology",
        "language": "en",
        "prompt": "Who was the king of Lanka known for his intelligence?",
        "stage": "quality",
        "reason": "near-duplicate",
    },
    {
        "category": "maths",
        "language": "en",
        "prompt": "What is 25% of ₹1,200?",
        "stage": "quality",
        "reason": "near-duplicate",
    },
    {
        "category": "kpop",
        "language": "hi",
        "prompt": "रॉकी या रोमांटिक — किस कॉन्सेप्ट को पसंद करोगे?",
        "stage": "quality",
        "reason": "near-duplicate",
    },
    {
        "category": "word-puzzles",
        "language": "en",
        "prompt": "Complete the word: T_G_R",
        "stage": "quality",
        "reason": "exact-duplicate",
    },
]


def test_avoid_prompts_cover_history_beyond_the_latest_forty() -> None:
    history = [f"Recent mythology poll {index} about duty?" for index in range(40)]
    history.append("The Mahabharata war is set mainly around which place?")
    avoid = select_avoid_prompts(history)
    assert "The Mahabharata war is set mainly around which place?" in avoid
    assert len(avoid) <= 120


def test_superficial_number_swaps_are_not_new_maths_concepts() -> None:
    history = HISTORY[("maths", "en")]
    assert superficial_variation("What is 60% of ₹1,800?", history)
    assert superficial_variation("What is 25% of ₹1,200?", history)
    assert not superficial_variation("The average of 6, 10 and 14 is…", history)


def test_hindi_near_duplicate_uses_devanagari_tokens() -> None:
    assert near_duplicate_prompt(
        "आप किस कॉन्सेप्ट को चुनेंगे — क्यूट या डार्क?",
        "क्यूट या डार्क — आप कौन सा कॉन्सेप्ट चुनेंगे?",
    )


def test_failed_pools_receive_publication_and_rejection_memory() -> None:
    for slug, language in FAILED_POOLS:
        memory = memory_from_prompts(slug, language, HISTORY[(slug, language)], REJECTIONS)
        builder = _messages_hi if language == "hi" else _messages
        payload = json.loads(
            builder(slug, 8, [], avoid_prompts=memory["avoidPrompts"], memory=memory)[1]["content"]
        )
        rules = " ".join(payload["rules"])
        examples = payload["voiceExamples"]["hindiGood" if language == "hi" else "englishGood"]
        assert payload["generationMemory"]["historyCount"] == len(HISTORY[(slug, language)])
        assert "generationMemory" in rules or "FULL pool history" in rules
        assert "superficial variation" in rules
        assert "must copy prompt and options from the evergreen bank" not in rules
        assert "PLEAP" not in " ".join(examples)
        assert "C_FF__" not in " ".join(examples)
        assert "Half of 100" not in " ".join(examples)
        assert "NUCIM" not in " ".join(examples)
        assert "poolHistory" not in payload["generationMemory"]
        if HISTORY[(slug, language)]:
            assert payload["avoidPrompts"]
            assert HISTORY[(slug, language)][0] in payload["avoidPrompts"]
        if slug in {"maths", "math-puzzles", "word-puzzles"}:
            assert payload["generationMemory"]["quizOnly"] is True
            assert payload["generationMemory"]["preferredClusters"]
        if language == "hi" and slug in {"maths", "math-puzzles", "word-puzzles"}:
            assert any("Devanagari" in rule for rule in payload["rules"])
        matching_rejections = [
            row["prompt"]
            for row in REJECTIONS
            if row["category"] == slug and row["language"] == language
        ]
        for prompt in matching_rejections:
            assert prompt in payload["generationMemory"]["rejectedPrompts"]


def test_refresh_planner_sees_retired_history_and_skips_superficial_maths(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_generate(slug, need, **kwargs):
        seen["avoid"] = list(kwargs.get("avoid_prompts") or [])
        seen["memory"] = kwargs.get("memory")
        return [
            Card(
                type="pulse",
                category_slug="maths",
                format="quiz",
                question_type="percentages",
                prompt="What is 25% of ₹1,200?",
                options=[
                    {"label": "₹300", "isCorrect": True},
                    {"label": "₹250", "isCorrect": False},
                    {"label": "₹200", "isCorrect": False},
                    {"label": "₹400", "isCorrect": False},
                ],
                scoring_mode="correct_option",
                tags=["quiz"],
            ),
            Card(
                type="pulse",
                category_slug="maths",
                format="quiz",
                question_type="averages",
                prompt="The average of 6, 10 and 14 is…",
                options=[
                    {"label": "10", "isCorrect": True},
                    {"label": "8", "isCorrect": False},
                    {"label": "12", "isCorrect": False},
                    {"label": "14", "isCorrect": False},
                ],
                scoring_mode="correct_option",
                tags=["quiz"],
            ),
        ]

    history = [
        {
            "categorySlug": "maths",
            "contentLang": "en",
            "status": "retired",
            "prompt": f"Recent maths filler question number {index}?",
        }
        for index in range(40)
    ]
    history.append(
        {
            "categorySlug": "maths",
            "contentLang": "en",
            "status": "retired",
            "prompt": "What is 25% of ₹800?",
        }
    )
    monkeypatch.setattr("scripts.content_gen.agent.agent_candidates", fake_generate)
    rows = _refresh.plan_agent_batch(
        history,
        per_category=2,
        window_ends=datetime.now(UTC) + timedelta(hours=2),
        window_hours=1,
        jobs=[{"category": "maths", "language": "en", "count": 2, "runId": "job-maths"}],
        rejections=REJECTIONS,
    )
    assert "What is 25% of ₹800?" in seen["avoid"]
    assert seen["memory"]["rejectedPrompts"] == ["What is 25% of ₹1,200?"]
    assert [row["prompt"] for row in rows] == ["The average of 6, 10 and 14 is…"]


def test_refresh_reads_rejection_history_when_available() -> None:
    source = (ROOT / "scripts" / "refresh_feed_content.py").read_text(encoding="utf-8")
    assert "/v1/admin/content/rejections" in source
    assert "memory_from_prompts" in source
    admin = (ROOT / "backend" / "app" / "api" / "v1" / "admin.py").read_text(encoding="utf-8")
    assert '@router.get("/content/rejections")' in admin
    assert '@router.post("/content/rejections"' in admin


def test_rejection_history_api_is_additive_and_keeps_the_write_contract() -> None:
    row = type(
        "RejectionRow",
        (),
        {
            "id": uuid4(),
            "category": "maths",
            "language": "en",
            "prompt": "What is 25% of ₹1,200?",
            "stage": "quality",
            "reason": "near-duplicate",
            "review_status": None,
            "quality_score": None,
            "created_at": datetime(2026, 12, 24, tzinfo=UTC),
            "payload": None,
            "details": None,
        },
    )()

    class Result:
        def all(self) -> list[object]:
            return [row]

    session = AsyncMock()
    session.scalars = AsyncMock(return_value=Result())
    session.execute = AsyncMock(return_value=[])
    app = create_app()
    actor = Actor(kind="user", is_admin=True)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[require_admin] = lambda: actor
    app.dependency_overrides[require_admin_manager] = lambda: None
    try:
        client = TestClient(app)
        listed = client.get("/v1/admin/content/rejections?category=maths&language=en")
        recorder = AsyncMock()
        with patch("app.modules.content.topics.record_rejection", recorder):
            posted = client.post(
                "/v1/admin/content/rejections",
                json={
                    "category": "maths",
                    "language": "en",
                    "prompt": "What is 25% of ₹1,200?",
                    "stage": "quality",
                    "reason": "near-duplicate",
                    "qualityScore": 0.61,
                    "details": {"verificationStatus": "rejected"},
                    "payload": {
                        "prompt": "What is 25% of ₹1,200?",
                        "briefId": "math-percent-1200",
                        "conceptKey": "maths:percent:1200",
                    },
                },
            )
        history = client.get("/v1/admin/moments/history")
    finally:
        app.dependency_overrides.clear()

    assert listed.status_code == 200
    payload = listed.json()
    assert payload["count"] == 1
    item = payload["rejections"][0]
    assert item["prompt"] == "What is 25% of ₹1,200?"
    assert item["stage"] == "quality"
    assert item["reason"] == "near-duplicate"
    assert item["qualityScore"] is None
    assert item["details"] is None
    assert item["payload"] is None
    assert posted.status_code == 200
    assert posted.json() == {"ok": True}
    recorded = recorder.await_args.kwargs
    assert recorded["stage"] == "quality"
    assert recorded["quality_score"] == 0.61
    assert recorded["details"]["verificationStatus"] == "rejected"
    assert recorded["payload"]["briefId"] == "math-percent-1200"
    assert history.status_code == 200


def test_refresh_falls_back_when_rejection_history_is_missing(monkeypatch) -> None:
    def missing(*_args, **_kwargs):
        raise RuntimeError(
            "GET http://example/v1/admin/content/rejections?limit=800 -> 404: not found"
        )

    monkeypatch.setattr(_refresh, "req", missing)
    assert _refresh.fetch_rejection_history(api_url="http://example", headers={}) == []


def test_english_and_hindi_generation_keep_duplicate_prevention() -> None:
    english = json.loads(_messages("maths", 4, [], avoid_prompts=["What is 25% of ₹800?"])[1]["content"])
    hindi = json.loads(_messages_hi("maths", 4, [], avoid_prompts=["80 का तीन-चौथाई कितना है?"])[1]["content"])
    assert english["generationMemory"]["language"] == "en"
    assert hindi["generationMemory"]["language"] == "hi"
    assert hindi["contentLang"] == "hi"
    assert any("ENGLISH ONLY" in rule for rule in english["rules"])
    assert any("HINDI ONLY" in rule for rule in hindi["rules"])
    history = [
        PublishedPrompt(prompt="What is 25% of ₹800?", language="en"),
        PublishedPrompt(prompt="आप किस कॉन्सेप्ट को चुनेंगे — क्यूट या डार्क?", language="hi"),
    ]
    assert duplicate_reason(
        prompt="What is 25% of ₹800?",
        language="en",
        concept=None,
        topic_id=None,
        history=history,
    ) == "exact-duplicate"
    assert duplicate_reason(
        prompt="क्यूट या डार्क — आप कौन सा कॉन्सेप्ट चुनेंगे?",
        language="hi",
        concept=None,
        topic_id=None,
        history=history,
    ) == "near-duplicate"
    assert duplicate_reason(
        prompt="The average of 6, 10 and 14 is…",
        language="en",
        concept=None,
        topic_id=None,
        history=history,
    ) is None
    assert superficial_variation("What is 25% of ₹1,200?", ["What is 25% of ₹800?"])
    assert not superficial_variation("The average of 6, 10 and 14 is…", ["What is 25% of ₹800?"])
