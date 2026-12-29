"""Inventory policy, replenishment planning, and publication gates."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.content.game_policy import load_game_policy, policy_for
from app.modules.content.game_replenish import (
    ARCADE_GAMES,
    batch_counts,
    duplicate_game_reason,
    gate_game_candidate,
    generation_mode,
    inventory_health,
    prepare_generated_item,
    select_replenishment_jobs,
    shortfall,
)
from app.modules.content.reference_packs import REQUIRED_PACKS, ensure_reference_packs


def _report(available: dict[tuple[str, str], int]) -> dict:
    packs = {}
    for pack_id in REQUIRED_PACKS:
        packs[pack_id] = {"locales": {}}
        for locale in ("en-IN", "hi-IN"):
            count = available.get((pack_id, locale), policy_for(pack_id, locale)["target"])
            packs[pack_id]["locales"][locale] = {"available": count, "deliverable": count}
    return {"packs": packs}


def test_policy_is_configurable_per_pack_and_language() -> None:
    policy = load_game_policy()
    assert policy["defaults"]["min"] == 12
    assert policy["defaults"]["batchSize"] == 8
    for pack_id in REQUIRED_PACKS:
        for locale in ("en-IN", "hi-IN"):
            row = policy_for(pack_id, locale)
            assert row["min"] <= row["target"] <= row["max"]
            assert row["cooldownHours"] >= 1


def test_healthy_inventory_requests_no_generation() -> None:
    jobs = select_replenishment_jobs(_report({}), [])
    assert jobs == []


def test_low_inventory_requests_only_the_shortfall() -> None:
    jobs = select_replenishment_jobs(_report({("emoji_movie", "en-IN"): 7}), [])
    assert len(jobs) == 1
    job = jobs[0]
    assert job["packId"] == "emoji_movie"
    assert job["locale"] == "en-IN"
    policy = policy_for("emoji_movie", "en-IN")
    assert job["needed"] == shortfall(7, policy)
    assert job["needed"] == policy["target"] - 7
    assert job["batches"] == batch_counts(job["needed"], policy["batchSize"])
    assert sum(job["batches"]) == job["needed"]
    assert all(size <= policy["batchSize"] for size in job["batches"])


def test_maximum_inventory_caps_generation() -> None:
    policy = {"min": 12, "target": 24, "max": 20, "batchSize": 8, "cooldownHours": 4}
    assert shortfall(7, policy) == 13
    assert shortfall(20, policy) == 0
    assert shortfall(12, policy) == 8
    assert shortfall(24, policy) == 0


def test_restore_only_and_arcade_games_are_not_sent_to_the_model() -> None:
    low = {(pack_id, "en-IN"): 0 for pack_id in REQUIRED_PACKS}
    jobs = select_replenishment_jobs(_report(low), [])
    generated = {job["packId"] for job in jobs}
    assert "fact" not in generated
    assert "word_group" not in generated
    assert "spot_pair" not in generated
    assert generation_mode("spot_pair") == "reviewed_restore"
    assert generation_mode("fact") == "reviewed_restore"
    assert all(generation_mode(game) == "unsupported" for game in ARCADE_GAMES)
    assert "lane_dash" not in generated


def test_cooldown_and_running_jobs_are_idempotent() -> None:
    now = datetime(2026, 12, 23, tzinfo=UTC)
    report = _report({("choice_pair", "hi-IN"): 3})
    running = [
        {
            "category": "game:choice_pair",
            "language": "hi-IN",
            "status": "running",
            "started_at": now - timedelta(minutes=10),
        }
    ]
    assert select_replenishment_jobs(report, running, now=now) == []
    recent = [
        {
            "category": "game:choice_pair",
            "language": "hi-IN",
            "status": "published",
            "started_at": now - timedelta(hours=1),
        }
    ]
    assert select_replenishment_jobs(report, recent, now=now) == []
    stale = [
        {
            "category": "game:choice_pair",
            "language": "hi-IN",
            "status": "failed",
            "started_at": now - timedelta(hours=5),
        }
    ]
    jobs = select_replenishment_jobs(report, stale, now=now)
    assert len(jobs) == 1


def test_below_target_inventory_requests_generation() -> None:
    policy = policy_for("emoji_movie", "en-IN")
    jobs = select_replenishment_jobs(_report({("emoji_movie", "en-IN"): policy["min"]}), [])
    assert len(jobs) == 1
    assert jobs[0]["needed"] == policy["target"] - policy["min"]
    assert jobs[0]["reason"] == "below-target"


def test_empty_game_pack_recovers_despite_cooldown() -> None:
    now = datetime(2026, 12, 23, tzinfo=UTC)
    report = _report({("choice_pair", "hi-IN"): 0})
    recent = [
        {
            "category": "game:choice_pair",
            "language": "hi-IN",
            "status": "failed",
            "started_at": now - timedelta(hours=1),
        }
    ]
    jobs = select_replenishment_jobs(report, recent, now=now)
    assert len(jobs) == 1
    assert jobs[0]["available"] == 0


def test_rejected_and_duplicate_candidates_are_not_approved() -> None:
    catalog = ensure_reference_packs()
    peer = catalog["packs"]["emoji_movie"]["en-IN"][0]
    duplicate = prepare_generated_item(
        "emoji_movie",
        "en-IN",
        {
            "conceptKey": "copy-sholay",
            "answer": peer["answer"],
            "hints": ["A classic film", "A famous villain"],
            "categories": ["movies"],
            "media": [{"kind": "emoji", "value": "🎬🎬"}],
        },
    )
    item, reasons = gate_game_candidate(duplicate, [peer])
    assert item is None
    assert reasons

    weak = prepare_generated_item(
        "choice_pair",
        "en-IN",
        {
            "conceptKey": "lazy",
            "attributes": {"prompt": "Who is your favourite?", "a": {"label": "A"}, "b": {"label": "A"}},
        },
    )
    item, reasons = gate_game_candidate(weak, [])
    assert item is None
    assert reasons


def test_english_and_hindi_concept_duplicates_are_blocked() -> None:
    english = {
        "id": "emoji_movie.gen.abc",
        "type": "emoji_movie",
        "locale": "en-IN",
        "answer": "Sholay",
        "hints": ["Classic"],
        "media": [{"kind": "emoji", "value": "🔥🔥"}],
    }
    hindi_same_concept = {**english, "id": "emoji_movie.gen.abc.hi", "locale": "hi-IN", "answer": "शोले"}
    assert duplicate_game_reason(hindi_same_concept, [english]) is None
    hindi_other = {**hindi_same_concept, "id": "emoji_movie.gen.zzz.hi", "answer": "Sholay"}
    assert duplicate_game_reason(hindi_other, [english]) == "cross-language-duplicate"


def test_factual_candidate_without_evidence_is_rejected() -> None:
    raw = prepare_generated_item(
        "food",
        "en-IN",
        {
            "conceptKey": "invented-dish",
            "answer": "Moon Curry",
            "hints": ["Served hot", "Eaten with rice"],
            "categories": ["food"],
            "media": [{"kind": "emoji", "value": "🍛"}],
        },
    )
    item, reasons = gate_game_candidate(raw, [], fetch=lambda url: None)
    assert item is None
    assert any("evidence" in reason or "missing" in reason for reason in reasons)


def test_verified_factual_candidate_can_pass_when_source_supports_answer() -> None:
    page = "Hyderabad is famous for Hyderabadi biryani, a layered rice dish."
    raw = prepare_generated_item(
        "food",
        "en-IN",
        {
            "conceptKey": "hyderabadi-biryani-extra",
            "answer": "Hyderabadi biryani",
            "hints": ["A layered rice dish", "Often served with raita"],
            "categories": ["food", "india"],
            "media": [{"kind": "emoji", "value": "🍚🍗"}],
            "evidence": [{"source": "https://en.wikipedia.org/wiki/Hyderabadi_biryani", "excerpt": page}],
        },
    )
    item, reasons = gate_game_candidate(raw, [], fetch=lambda url: page)
    assert reasons == []
    assert item is not None
    assert item["contentConceptId"].startswith("game:food:")


def test_paraphrased_game_excerpt_is_repaired_from_the_retrieved_page() -> None:
    page = "Hyderabad is famous for Hyderabadi biryani, a layered rice dish."
    raw = prepare_generated_item(
        "food",
        "en-IN",
        {
            "conceptKey": "hyderabadi-biryani-paraphrase",
            "answer": "Hyderabadi biryani",
            "hints": ["A layered rice dish", "Often served with raita"],
            "categories": ["food", "india"],
            "media": [{"kind": "emoji", "value": "🍚🍗"}],
            "evidence": [
                {
                    "source": "https://en.wikipedia.org/wiki/Hyderabadi_biryani",
                    "excerpt": "This city is well known for a famous layered rice meal.",
                }
            ],
        },
    )
    item, reasons = gate_game_candidate(raw, [], fetch=lambda url: page)
    assert reasons == []
    assert item is not None
    assert "Hyderabadi biryani" in item["source"]["evidence"][0]["excerpt"]


def test_hindi_game_answer_can_verify_through_an_english_alias() -> None:
    page = "Sachin Tendulkar is an Indian former international cricketer."
    raw = prepare_generated_item(
        "cricketer",
        "hi-IN",
        {
            "conceptKey": "sachin-tendulkar",
            "answer": "सचिन तेंदुलकर",
            "aliases": ["Sachin Tendulkar"],
            "hints": ["मुंबई के बल्लेबाज़", "लंबे समय तक भारतीय टीम में रहे"],
            "categories": ["cricket", "india"],
            "media": [{"kind": "emoji", "value": "🏏"}],
            "evidence": [{"source": "https://en.wikipedia.org/wiki/Sachin_Tendulkar", "excerpt": page}],
        },
    )
    item, reasons = gate_game_candidate(raw, [], fetch=lambda url: page)
    assert reasons == []
    assert item is not None


def test_health_labels() -> None:
    assert inventory_health(20, 12) == "healthy"
    assert inventory_health(4, 12) == "low"
    assert inventory_health(0, 12) == "critical"
    assert inventory_health(2, 12, generation_failed=True) == "generation_failed"


def test_new_ids_do_not_reuse_consumed_questions() -> None:
    consumed = "em.sholay"
    generated = prepare_generated_item("emoji_movie", "en-IN", {"conceptKey": "new-film", "answer": "New Film"})
    assert generated["id"] != consumed
    assert not generated["id"].endswith(".hi")


@pytest.mark.parametrize("pack_id", ["emoji_movie", "choice_pair", "flag"])
def test_supported_games_have_an_ai_mode(pack_id: str) -> None:
    assert generation_mode(pack_id) == "ai"
