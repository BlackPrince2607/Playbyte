"""Central verification gate: content types, evidence, pathways, and publication."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.common.errors import AppError
from app.modules.content.demand import (
    CATEGORIES,
    MAX_MODEL_CALLS_PER_RUN,
    DemandSignals,
    InventoryPolicy,
    InventorySnapshot,
    decide_generation,
    plan_generation,
)
from app.modules.content.verification import (
    PENDING,
    REJECTED,
    REVIEW_REQUIRED,
    VERIFIED,
    check_submitted_evidence,
    publication_block,
    verify_fact_statement,
    verify_game_item,
    verify_moment,
)
from scripts.content_gen.category_profiles import PROFILES, profile_for

ROOT = Path(__file__).resolve().parents[2]


def opts(*labels: str, correct: int = 0) -> list[dict]:
    return [{"label": label, "isCorrect": index == correct} for index, label in enumerate(labels)]


def quiz(prompt: str, options: list[dict], **kwargs):
    return verify_moment(prompt, options, scoring_mode="correct_option", **kwargs)


def test_kumkum_bhagya_toofani_regression_is_rejected() -> None:
    result = quiz(
        "In which serial would you hear the dialogue 'Aaj kuch toofani karte hai'?",
        opts("Kahaani Ghar Ghar Kii", "Kumkum Bhagya", "Punar Vivah", "Yeh Hai Mohabbatein", correct=1),
        claimed_status="verified",
    )
    assert result.status == REJECTED
    assert publication_block(result)


@pytest.mark.parametrize(
    ("prompt", "options"),
    [
        ("In the 1st T20I against New Zealand, which player scored 102 runs?", opts("Shreyas Iyer", "Sanju Samson", "Naman Dhir")),
        ("इस मैच में सबसे ज्यादा रन किसने बनाए?", opts("संजू सैमसन", "नमन धीर", "श्रेयरस अय्यर", "कोई अन्य खिलाड़ी", correct=2)),
        ("किस फिल्म ने सबसे ज्यादा बॉक्स ऑफिस कलेक्शन किया था?", opts("बाहुबली", "दंगल", "गुलाबो सिताबो")),
        ("फुटबॉल में सबसे तेज़ गोल कौन सा है?", opts("डेविड बैकहम", "सुनील छेत्री", "मैथियस ब्लेज़क", "क्रिस्टियानो रोनाल्डो", correct=2)),
        ("If you subtract ₹40 from ₹150, what do you get?", opts("₹110", "₹100", "₹120", "₹130", correct=1)),
        ("What is the odd one out: 8, 27, 64, 125?", opts("8", "27", "64", "125", correct=1)),
        ("Unscramble these letters to make a vehicle: RCAI", opts("Car", "Bike", "Train", "Bus")),
        ("Unscramble these letters to make a sweet treat: RICEK", opts("Cake", "Ice Cream", "Candy", "Chocolate", correct=1)),
        ("Which K-pop idol is known for his powerful dance skills: Taeyang or Yunho?", opts("Taeyang", "Yunho", "Both are amazing dancers!", "I can't choose!", correct=1)),
        ("If you have 3 apples and you take away 2, how many do you have?", opts("1", "2", "3", "0", correct=1)),
        ("Bookings opened on which day? This weekend's theatre release", opts("Thursday", "Monday", "Sunday")),
        ("A film you leave the house to see on a large shared screen is a…", opts("Theatre screening", "Dub", "Sequel", "Remake")),
    ],
)
def test_known_faulty_questions_cannot_publish(prompt: str, options: list[dict]) -> None:
    result = quiz(prompt, options, claimed_status="source-verified")
    assert not result.publishable, prompt


@pytest.mark.parametrize(
    ("prompt", "options"),
    [
        ("What is 20% of ₹500?", opts("₹100", "₹80", "₹120", "₹200")),
        ("What is 200 divided by 25?", opts("10", "4", "5", "8", correct=3)),
        ("Half of 100 is…", opts("50", "25", "75", "10")),
        ("What is the square of 7?", opts("49", "48", "50", "45")),
        ("भारत का राष्ट्रीय पशु क्या है?", opts("बाघ", "गेंडा", "हाथी", "सांप")),
        ("In what year was the first FIFA World Cup held?", opts("1930", "1940", "1950", "1920")),
        ("Unscramble these letters to make a fruit: PLEAP", opts("Apple", "Grape", "Mango", "Peach")),
        ("Who sang 'Tum Hi Ho' from 'Aashiqui 2'?", opts("Arijit Singh", "Atif Aslam", "Sonu Nigam", "Mohit Chauhan")),
    ],
)
def test_supported_answers_are_verified(prompt: str, options: list[dict]) -> None:
    result = quiz(prompt, options)
    assert result.status == VERIFIED, (prompt, result)
    assert result.evidence
    assert result.verified_at
    assert result.rule_version


def test_missing_evidence_requires_review_even_if_model_says_verified() -> None:
    result = quiz(
        "Which actor played a minor role in an unnamed film?",
        opts("Actor A", "Actor B", "Actor C", "Actor D"),
        claimed_status="verified",
    )
    assert result.status == REVIEW_REQUIRED
    assert result.reason == "missing-evidence"


def test_hindi_question_without_evidence_is_held() -> None:
    result = quiz("किस अभिनेता ने 'कभी खुशी कभी ग़म' में 'रोमैंटिक' का किरदार निभाया था?", opts("जैकी श्रॉफ", "शाहरुख़ ख़ान", "अक्षय कुमार", "अमिताभ बच्चन", correct=1))
    assert result.status == REVIEW_REQUIRED
    supported = quiz("किस अभिनेता ने 'बाजीराव मस्तानी' में मुख्य भूमिका निभाई थी?", opts("रणवीर सिंह", "सलमान खान", "आमिर खान", "शाहरुख़ ख़ान"))
    assert supported.status == VERIFIED
    assert supported.evidence and supported.evidence[0].source.startswith("https://")


def test_word_problem_subtraction_is_verified_without_external_evidence() -> None:
    leftover = quiz(
        "If a box has 8 chocolates and you eat 3, how many are left?",
        opts("5", "3", "8", "11"),
    )
    present = quiz(
        "If there are 20 students in a class and 5 are absent, how many are present?",
        opts("15", "20", "5", "25"),
    )
    wrong = quiz(
        "If a box has 8 chocolates and you eat 3, how many are left?",
        opts("8", "3", "5", "11"),
    )
    assert leftover.status == VERIFIED
    assert present.status == VERIFIED
    assert wrong.status == REJECTED
    hindi = quiz("8 चॉकलेट में से 3 खा लीं, कितनी बचीं?", opts("5", "3", "8", "11"))
    assert hindi.status == VERIFIED


def test_brief_link_does_not_verify() -> None:
    result = quiz("How many runs did Sanju Samson score?", opts("67", "33", "102", "43"), claimed_status="source-verified")
    assert result.status != VERIFIED


PAGE = "The report says Sanju Samson scored 67 off 33 in the match. Other text."


def test_submitted_evidence_is_checked_against_retrieved_page() -> None:
    evidence = [{"source": "https://www.espncricinfo.com/match", "excerpt": "Sanju Samson scored 67 off 33"}]
    result = quiz("How many runs did Sanju Samson score?", opts("67", "33", "102", "43"), evidence=evidence, fetch=lambda url: PAGE)
    assert result.status == VERIFIED
    assert result.method == "retrieved-source-evidence"
    assert result.evidence[0].source == "https://www.espncricinfo.com/match"


def test_fabricated_evidence_is_rejected() -> None:
    evidence = [{"source": "https://www.espncricinfo.com/match", "excerpt": "Sanju Samson scored 67 in a sentence that is not on the page"}]
    result = check_submitted_evidence(evidence, "67", fetch=lambda url: PAGE)
    assert result is not None and result.status == REVIEW_REQUIRED
    assert result.reason == "fabricated-evidence"


def test_unreliable_source_is_not_evidence() -> None:
    result = check_submitted_evidence(
        [{"source": "https://random-blog.example.com/post", "excerpt": "Sanju Samson scored 67 off 33"}],
        "67",
        fetch=lambda url: PAGE,
    )
    assert result is not None and result.status == REVIEW_REQUIRED
    assert result.reason == "unreliable-source"


def test_conflicting_evidence_goes_to_review() -> None:
    page = "Sanju Samson scored 67 off 33. A later correction says Sanju Samson scored 42."
    result = check_submitted_evidence(
        [
            {"source": "https://www.espncricinfo.com/a", "excerpt": "Sanju Samson scored 67 off 33"},
            {"source": "https://www.cricbuzz.com/b", "excerpt": "A later correction says Sanju Samson scored 42", "stance": "contradicts"},
        ],
        "67",
        fetch=lambda url: page,
    )
    assert result is not None and result.status == REVIEW_REQUIRED
    assert result.reason == "conflicting-evidence"


def test_unavailable_source_is_pending() -> None:
    result = check_submitted_evidence(
        [{"source": "https://en.wikipedia.org/wiki/Example", "excerpt": "Some supporting excerpt text"}],
        "excerpt",
        fetch=lambda url: None,
    )
    assert result is not None and result.status == PENDING


def test_evidence_that_does_not_mention_answer_is_insufficient() -> None:
    result = check_submitted_evidence(
        [{"source": "https://en.wikipedia.org/wiki/Example", "excerpt": "The report says Sanju Samson scored"}],
        "67",
        fetch=lambda url: PAGE,
    )
    assert result is not None and result.status == REVIEW_REQUIRED


def test_hindi_answer_verifies_with_explicit_english_alias_on_retrieved_page() -> None:
    page = "Shah Rukh Khan played the lead in the film."
    evidence = [{"source": "https://en.wikipedia.org/wiki/Example", "excerpt": "Shah Rukh Khan played the lead in the film."}]
    held = quiz(
        "किस अभिनेता ने मुख्य भूमिका निभाई?",
        [
            {"label": "शाहरुख खान", "isCorrect": True},
            {"label": "आमिर खान", "isCorrect": False},
            {"label": "सलमान खान", "isCorrect": False},
            {"label": "अक्षय कुमार", "isCorrect": False},
        ],
        evidence=evidence,
        fetch=lambda url: page,
    )
    assert held.status != VERIFIED
    verified = quiz(
        "किस अभिनेता ने मुख्य भूमिका निभाई?",
        [
            {"label": "शाहरुख खान", "isCorrect": True, "englishAlias": "Shah Rukh Khan"},
            {"label": "आमिर खान", "isCorrect": False},
            {"label": "सलमान खान", "isCorrect": False},
            {"label": "अक्षय कुमार", "isCorrect": False},
        ],
        evidence=evidence,
        fetch=lambda url: page,
    )
    assert verified.status == VERIFIED


def test_evidence_repair_uses_only_the_retrieved_page() -> None:
    from app.modules.content.verification import repair_evidence_excerpts

    page = "The archive states Pav Bhaji originated in Mumbai as a mill-worker meal."
    repaired = repair_evidence_excerpts(
        [{"source": "https://en.wikipedia.org/wiki/Pav_Bhaji", "excerpt": "A paraphrased claim that is not on the page"}],
        "Mumbai",
        fetch=lambda url: page,
    )
    assert repaired is not None
    assert repaired[0]["excerpt"] == "The archive states Pav Bhaji originated in Mumbai as a mill-worker meal."
    unchanged = repair_evidence_excerpts(
        [{"source": "https://en.wikipedia.org/wiki/Pav_Bhaji", "excerpt": "Invented sentence about Delhi"}],
        "Delhi",
        fetch=lambda url: page,
    )
    assert unchanged is not None
    assert unchanged[0]["excerpt"] == "Invented sentence about Delhi"


def test_confirmed_incorrect_english_match_question_is_rejected() -> None:
    result = quiz(
        "In the 1st T20I, which player scored 102 runs?",
        [{"label": "Shreyas Iyer", "isCorrect": True}, {"label": "Sanju Samson", "isCorrect": False}, {"label": "Naman Dhir", "isCorrect": False}],
    )
    assert result.status == REJECTED


def test_event_opinion_repeating_incorrect_score_is_rejected() -> None:
    result = verify_moment(
        "Sanju Samson got Player of the Match. Fair decision?",
        opts("Sanju Samson earned it", "Naman Dhir finished the chase", "Shreyas Iyer scored 102 off 43 and mattered too", "India won as a team"),
        scoring_mode="none",
        content_format="opinion",
    )
    assert result.status == REJECTED


def test_event_brief_no_longer_claims_incorrect_score() -> None:
    brief = json.loads((ROOT / "backend/scripts/content_gen/briefs/ind-nz-t20.json").read_text(encoding="utf-8"))
    assert "Shreyas Iyer scored 102 off 43" not in json.dumps(brief)


def test_evidence_that_negates_the_answer_does_not_verify() -> None:
    result = check_submitted_evidence(
        [{"source": "https://www.espncricinfo.com/match", "excerpt": "The top scorer was not Sanju Samson"}],
        "Sanju Samson",
        fetch=lambda url: "The top scorer was not Sanju Samson in this match.",
    )
    assert result is not None and not result.publishable


def test_refresh_forwards_evidence_to_publication() -> None:
    source = (ROOT / "scripts/refresh_feed_content.py").read_text(encoding="utf-8")
    body_keys = source.split("def publish_moment", 1)[1].split("created = req", 1)[0]
    assert '"evidence"' in body_keys


def test_bundled_identification_games_match_reference() -> None:
    packs = ROOT / "backend/reference_packs"
    flag = next(item for item in json.loads((packs / "flag.json").read_text(encoding="utf-8"))["items"] if item["id"] == "flag.in")
    assert verify_game_item(flag).status == VERIFIED
    changed = {**flag, "answer": "Pakistan"}
    assert not verify_game_item(changed).publishable
    new = {**flag, "id": "flag.new-unreviewed"}
    assert verify_game_item(new).status == REVIEW_REQUIRED


def test_below_target_refill_retries_on_four_hour_cadence() -> None:
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 22, 12, tzinfo=UTC)
    decision = decide_generation(
        DemandSignals(category="cricket"),
        InventorySnapshot(category="cricket", language="hi", active_eligible=9, unseen=9),
        InventoryPolicy(),
        now=now,
        last_generated_at=now - timedelta(hours=4, minutes=5),
        inventory_at_last_generation=9,
    )
    assert decision.generate and decision.reason == "below-target"


@pytest.mark.parametrize(
    ("prompt", "options"),
    [
        ("12 + 8 − 5 equals…", opts("15", "16", "10")),
        ("A shirt costs ₹800. 25% off is…", opts("₹600", "₹700", "₹500")),
        ("The next even number after 8 is…", opts("10", "9", "7")),
        ("A 2:1 mix of water to milk. For 2 cups milk you need…", opts("4 cups water", "2 cups water", "1 cup water")),
        ("If there are 12 apples and 8 oranges, what is the ratio of apples to oranges?", opts("3:2", "2:3", "4:3", "3:4")),
        ("What number is missing in the pattern: 7, 14, __, 28?", opts("21", "20", "24", "25")),
        ("Which number does not belong: 4, 9, 16, 25, 30?", opts("9", "25", "30", "16", correct=2)),
        ("₹500 का 20% कितना है?", opts("₹100", "₹80", "₹120", "₹200")),
        ("₹150 में से ₹40 घटाने पर कितना बचेगा?", opts("₹110", "₹100", "₹120", "₹130")),
        ("6 × 7 + 3 कितना होता है?", opts("45", "60", "42", "21")),
    ],
)
def test_arithmetic_and_number_puzzles_are_checked_by_calculation(prompt: str, options: list[dict]) -> None:
    assert quiz(prompt, options).status == VERIFIED, prompt


@pytest.mark.parametrize(
    ("prompt", "options"),
    [
        ("12 + 8 − 5 equals…", opts("16", "15", "10")),
        ("₹150 में से ₹40 घटाने पर कितना बचेगा?", opts("₹100", "₹110", "₹120", "₹130")),
        ("If there are 12 apples and 8 oranges, what is the ratio of apples to oranges?", opts("2:3", "3:2", "4:3", "3:4")),
    ],
)
def test_wrong_calculated_answers_are_rejected(prompt: str, options: list[dict]) -> None:
    assert quiz(prompt, options).status == REJECTED


def test_bundled_ronaldo_emoji_items_have_distinct_alternatives() -> None:
    import glob

    items = []
    for path in glob.glob(str(ROOT / "backend/reference_packs/**/*.json"), recursive=True):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            items.extend(item for item in data.get("items") or [] if isinstance(item, dict))
    by_id = {item["id"]: item for item in items}
    for item_id, kept in {
        "ef.ronaldo": "CR7",
        "ef.r9": "R9",
        "ef.ronaldo.hi": "CR7",
        "ef.r9.hi": "R9",
    }.items():
        item = by_id[item_id]
        assert kept in item["aliases"]
        assert "Ronaldo" not in item["aliases"] and "रोनाल्डो" not in item["aliases"]
        assert verify_game_item(item, peers=items).status == VERIFIED
    emoji_items = [item for item in items if str(item.get("type", "")).startswith("emoji")]
    assert all(verify_game_item(item, peers=items).status == VERIFIED for item in emoji_items)


def test_brief_template_csv_has_corrected_score() -> None:
    text = (ROOT / "docs/content/maja-content-gen-prompts-csv/Brief_Templates.csv").read_text(encoding="utf-8")
    assert "Shreyas Iyer scored 102 off 43" not in text
    assert "Shreyas Iyer scored 42" in text


def test_hindi_replenishment_covers_every_category() -> None:
    from datetime import UTC, datetime

    decisions = [
        decide_generation(
            DemandSignals(category=slug),
            InventorySnapshot(category=slug, language="hi", active_eligible=0),
            InventoryPolicy(),
            now=datetime(2026, 12, 22, tzinfo=UTC),
        )
        for slug in CATEGORIES
    ]
    assert all(decision.generate and decision.language == "hi" and decision.count > 0 for decision in decisions)
    planned = plan_generation(decisions)
    visible_hi = [slug for slug in CATEGORIES if slug not in {"maths", "math-puzzles", "word-puzzles"}]
    assert len(visible_hi) == 10
    assert len(planned) == 6
    assert {decision.category for decision in planned} <= set(visible_hi)
    assert all(decision.language == "hi" for decision in planned)
    for slug in CATEGORIES:
        profile = profile_for(slug, "hi")
        assert profile["hindiVoice"] and profile["topicBoundaries"] and profile["interestingTopicClusters"]


def test_hindi_generation_prompt_is_category_specific() -> None:
    from datetime import UTC, datetime

    from scripts.content_gen.agent import _messages_hi

    for slug in CATEGORIES:
        payload = json.loads(_messages_hi(slug, 4, [], now=datetime(2026, 12, 22, tzinfo=UTC))[1]["content"])
        assert payload["categoryProfile"]["instructions"] == profile_for(slug, "hi")["instructions"]
        assert "Do not translate English cards" in payload["categoryProfile"]["hindiIndependence"]


def test_unproductive_run_waits_before_spending_again() -> None:
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 22, 12, tzinfo=UTC)
    args = dict(
        signals=DemandSignals(category="maths"),
        snapshot=InventorySnapshot(category="maths", language="hi", active_eligible=0),
        policy=InventoryPolicy(),
        now=now,
        last_run_unproductive=True,
    )
    empty = decide_generation(**args, last_generated_at=now - timedelta(minutes=30))
    assert empty.generate and empty.reason == "below-minimum"
    stocked = decide_generation(
        signals=DemandSignals(category="maths", stale_topics=1),
        snapshot=InventorySnapshot(category="maths", language="hi", active_eligible=8, unseen=8),
        policy=InventoryPolicy(),
        now=now,
        last_generated_at=now - timedelta(minutes=30),
        last_run_unproductive=True,
        inventory_at_last_generation=8,
    )
    assert not stocked.generate and stocked.reason == "cooldown-after-unproductive-run"
    overridden = decide_generation(
        signals=DemandSignals(category="maths", stale_topics=1),
        snapshot=InventorySnapshot(category="maths", language="hi", active_eligible=8, unseen=8),
        policy=InventoryPolicy(),
        now=now,
        last_generated_at=now - timedelta(minutes=30),
        last_run_unproductive=True,
        inventory_at_last_generation=8,
        ignore_cooldown=True,
    )
    assert overridden.generate
    later = decide_generation(**args, last_generated_at=now - timedelta(hours=4))
    assert later.generate


def test_running_job_blocks_duplicate_generation() -> None:
    from datetime import UTC, datetime

    decision = decide_generation(
        DemandSignals(category="cricket"),
        InventorySnapshot(category="cricket", language="hi", active_eligible=0),
        InventoryPolicy(),
        now=datetime(2026, 12, 22, tzinfo=UTC),
        generation_in_progress=True,
    )
    assert not decision.generate and decision.reason == "generation-in-progress"


def test_inventory_ignores_cards_the_feed_hides() -> None:
    from app.modules.content.inventory import MEMORY_GAME_ITEM_TYPES, feed_can_show

    def option(label, correct=False):
        return SimpleNamespace(label=label, is_correct=correct)

    three = SimpleNamespace(scoring_mode="correct_option", prompt="What is 2 + 2?", options=[option("4", True), option("3"), option("5")])
    wrong = SimpleNamespace(
        scoring_mode="correct_option",
        prompt="If you subtract ₹40 from ₹150, what do you get?",
        options=[option("₹110"), option("₹100", True), option("₹120"), option("₹130")],
    )
    good = SimpleNamespace(
        scoring_mode="correct_option",
        prompt="What is 20% of ₹500?",
        options=[option("₹100", True), option("₹80"), option("₹120"), option("₹200")],
    )
    assert not feed_can_show(three)
    assert not feed_can_show(wrong)
    assert feed_can_show(good)
    assert "spot_pair" in MEMORY_GAME_ITEM_TYPES


def test_scheduled_workflow_and_publication_share_verification() -> None:
    workflow = (ROOT / ".github/workflows/refresh-feed-content.yml").read_text(encoding="utf-8")
    active = "\n".join(line for line in workflow.splitlines() if not line.lstrip().startswith("#"))
    assert "schedule:" in active
    assert 'cron: "0 */4 * * *"' in active
    assert "extra+=(--scheduled)" in active
    assert "workflow_dispatch:" in active
    assert "python -u scripts/refresh_feed_content.py" in workflow
    refresh = (ROOT / "scripts/refresh_feed_content.py").read_text(encoding="utf-8")
    assert "/v1/admin/content/generation-plan" in refresh
    assert 'f"{api_url}/v1/admin/moments/history"' in refresh
    assert '/transition' in refresh
    publish = refresh.split("def publish_moment", 1)[1].split("created = req", 1)[0]
    assert '"evidence"' in publish
    publication = (ROOT / "backend/app/modules/content/publication.py").read_text(encoding="utf-8")
    transition = (ROOT / "backend/app/modules/cms/service.py").read_text(encoding="utf-8")
    assert "verify_moment" in publication and "verify_moment" in transition
    claim = (ROOT / "backend/app/modules/content/inventory.py").read_text(encoding="utf-8")
    assert "pg_advisory_xact_lock" in claim


def test_opinion_poll_does_not_need_factual_evidence() -> None:
    result = verify_moment("Who would you pick for the last over: Bumrah or Shami?", opts("Bumrah", "Shami"), scoring_mode="none", content_format="poll")
    assert result.publishable


@pytest.mark.parametrize(
    ("text", "label", "status"),
    [
        ("Botanically, a banana is a berry.", True, VERIFIED),
        ("Botanically, a strawberry is a true berry.", False, VERIFIED),
        ("K2 is taller than Mount Everest.", False, VERIFIED),
        ("K2 is taller than Mount Everest.", True, REJECTED),
        ("Bats are completely blind.", True, REJECTED),
        ("An unverified statement about something obscure.", True, REVIEW_REQUIRED),
    ],
)
def test_fact_or_fake_truth_labels(text: str, label: bool, status: str) -> None:
    assert verify_fact_statement(text, label).status == status


def test_fact_item_preserves_correctly_labelled_false_statement() -> None:
    item = {
        "id": "fact.banana",
        "type": "fact",
        "facts": [
            {"text": "Botanically, a banana is a berry.", "isTrue": True},
            {"text": "Botanically, a strawberry is a true berry.", "isTrue": False},
        ],
    }
    assert verify_game_item(item).status == VERIFIED


def emoji(item_id: str, answer: str, aliases: list[str], locale: str = "en-IN") -> dict:
    return {
        "id": item_id,
        "type": "emoji_football",
        "locale": locale,
        "answer": answer,
        "aliases": aliases,
        "media": [{"kind": "emoji", "value": "⚽"}],
        "attributes": {},
    }


def test_emoji_accepted_alternatives_are_valid() -> None:
    item = emoji("ef.messi", "Lionel Messi", ["Messi"])
    assert verify_game_item(item, peers=[item]).status == VERIFIED


def test_emoji_alias_shared_by_two_answers_needs_review() -> None:
    r9 = emoji("ef.r9", "Ronaldo Nazário", ["Ronaldo", "R9"])
    cr7 = emoji("ef.ronaldo", "Cristiano Ronaldo", ["Ronaldo", "CR7"])
    result = verify_game_item(r9, peers=[r9, cr7])
    assert result.status == REVIEW_REQUIRED
    assert result.reason == "ambiguous-alias"
    hi_r9 = emoji("ef.r9.hi", "रोनाल्डो नाज़ारियो", ["रोनाल्डो"], "hi-IN")
    hi_cr7 = emoji("ef.ronaldo.hi", "क्रिस्टियानो रोनाल्डो", ["रोनाल्डो"], "hi-IN")
    assert verify_game_item(hi_cr7, peers=[hi_r9, hi_cr7]).status == REVIEW_REQUIRED


def test_emoji_without_clue_or_answer_is_rejected() -> None:
    item = emoji("ef.x", "", [])
    assert verify_game_item(item).status == REJECTED


def test_memory_and_difference_structure() -> None:
    assert verify_game_item({"type": "memory_pair", "attributes": {"pairs": [1]}}).status == REJECTED
    assert verify_game_item({"type": "memory_pair", "attributes": {"pairs": [1, 2, 3]}}).status == VERIFIED
    assert verify_game_item({"type": "spot_difference", "attributes": {"differences": []}}).status == REJECTED
    assert verify_game_item({"type": "spot_pair", "attributes": {"differences": [{"x": 1}]}, "media": [{}, {}]}).status == VERIFIED


def test_every_category_has_a_profile_in_both_languages() -> None:
    assert set(PROFILES) == set(CATEGORIES)
    for slug in CATEGORIES:
        for language in ("en", "hi"):
            profile = profile_for(slug, language)
            for key in ("instructions", "topicBoundaries", "interestingTopicClusters", "suitableFormats", "qualityStandards", "strongExamples", "weakExamplesToAvoid", "diversityAndRepetition"):
                assert profile[key], (slug, key)
        assert profile_for(slug, "hi")["hindiVoice"]


def test_generation_prompts_include_category_profile_and_evidence() -> None:
    from datetime import UTC, datetime

    from scripts.content_gen.agent import _messages, _messages_hi

    for builder in (_messages, _messages_hi):
        payload = json.loads(builder("tv-serials", 4, [], now=datetime(2026, 12, 22, tzinfo=UTC))[1]["content"])
        assert payload["categoryProfile"]["weakExamplesToAvoid"]
        assert "evidence" in payload["rules"][0] or any("evidence" in rule for rule in payload["rules"])


def test_brief_linked_cards_are_sent_to_fact_check() -> None:
    from scripts.content_gen.agent import needs_fact_verify

    card = SimpleNamespace(format="quiz", brief_id="ind-nz-t20-2026-10-22", question_type="dialogue")
    assert needs_fact_verify(card)


def test_model_pass_does_not_mark_card_verified() -> None:
    from scripts.content_gen.agent import verify_quiz_facts
    from scripts.content_gen.catalog import Card

    card = Card(
        type="pulse",
        category_slug="tv-serials",
        format="quiz",
        question_type="dialogue",
        prompt="Which actor played a minor role in an unnamed serial?",
        options=opts("A", "B", "C", "D"),
        scoring_mode="correct_option",
        tags=["quiz"],
        brief_id="brief-1",
    )
    kept, _ = verify_quiz_facts([card], call_model=lambda messages: {"results": [{"id": "0", "verdict": "pass"}]})
    assert kept and kept[0].verification_status != "verified"


def test_evergreen_is_not_labelled_source_verified() -> None:
    source = (ROOT / "backend" / "scripts" / "content_gen" / "agent.py").read_text(encoding="utf-8")
    assert 'verification_status="source-verified"' not in source
    refresh = (ROOT / "scripts" / "refresh_feed_content.py").read_text(encoding="utf-8")
    assert 'row["verificationStatus"] = "source-verified"' not in refresh


def test_publication_pathways_call_the_central_gate() -> None:
    pathways = {
        "backend/app/modules/content/publication.py": "verify_moment",
        "backend/app/modules/cms/service.py": "verify_moment",
        "backend/app/api/v1/admin_cms.py": "verify_game_item",
        "backend/app/modules/content/service.py": "verify_game_item",
        "scripts/seed_question_pack_db.py": "verify_moment",
        "backend/app/modules/feed/service.py": "moment_deliverable",
        "backend/app/modules/content/verification.py": "def moment_deliverable",
        "backend/scripts/content_gen/agent.py": "verify_moment",
    }
    for path, call in pathways.items():
        assert call in (ROOT / path).read_text(encoding="utf-8"), path
    for path in ("backend/scripts/import_content.py", "backend/scripts/localize_content_hi.py"):
        assert "upsert_items" in (ROOT / path).read_text(encoding="utf-8"), path


@pytest.mark.asyncio
async def test_transition_blocks_unverified_card_marked_verified_upstream() -> None:
    from app.modules.cms.service import transition_moment

    options = [SimpleNamespace(label=label, is_correct=index == 0) for index, label in enumerate(["A", "B", "C", "D"])]
    moment = SimpleNamespace(
        id=uuid4(),
        status="ready",
        scoring_mode="correct_option",
        options=options,
        prompt="Which actor starred in an unidentified film?",
        topic_id=None,
        restricted_topic="none",
        starts_at=None,
        ends_at=None,
        updated_at=None,
        quality_details={"verificationStatus": "verified", "verification": {"status": "verified"}},
    )
    session = AsyncMock()
    session.get = AsyncMock(return_value=moment)
    session.scalars = AsyncMock(side_effect=[iter([]), iter([])])
    session.add = MagicMock()
    with pytest.raises(AppError):
        await transition_moment(session, moment.id, "live", None)
    assert moment.status == "ready"


def test_seed_script_holds_unverified_live_imports() -> None:
    source = (ROOT / "scripts" / "seed_question_pack_db.py").read_text(encoding="utf-8")
    assert 'status="live" if go_live and not verification_block else "draft"' in source


def _decision(available: int):
    from datetime import UTC, datetime

    return decide_generation(
        DemandSignals(category="cricket"),
        InventorySnapshot(category="cricket", language="en", active_eligible=available, unseen=available),
        InventoryPolicy(),
        now=datetime(2026, 12, 22, tzinfo=UTC),
    )


def test_replenishment_starts_below_target() -> None:
    decision = _decision(9)
    assert decision.generate
    assert decision.reason == "below-target"
    assert decision.count >= 3
    assert not _decision(12).generate
    assert not _decision(24).generate


def test_low_inventory_requests_larger_batch() -> None:
    assert _decision(0).count == 4


def test_generation_plan_can_cover_every_pool() -> None:
    decisions = []
    for slug in CATEGORIES:
        for language in ("en", "hi"):
            from datetime import UTC, datetime

            decisions.append(
                decide_generation(
                    DemandSignals(category=slug),
                    InventorySnapshot(category=slug, language=language, active_eligible=0),
                    InventoryPolicy(),
                    now=datetime(2026, 12, 22, tzinfo=UTC),
                )
            )
    assert MAX_MODEL_CALLS_PER_RUN == 12
    assert len(plan_generation(decisions)) == 6


def test_inventory_policy_limits_are_preserved() -> None:
    policy = InventoryPolicy()
    assert (policy.min_inventory, policy.target_inventory, policy.max_inventory) == (6, 12, 24)
    assert policy.cooldown_hours == 4


def test_feed_holds_review_required_scored_cards() -> None:
    from app.modules.content.verification import RULE_VERSION, moment_deliverable
    from app.modules.feed.service import _factual_answer_ok

    options = opts("Actor A", "Actor B", "Actor C", "Actor D")
    prompt = "Which actor starred in an unidentified film?"
    assert verify_moment(prompt, options, scoring_mode="correct_option").status == REVIEW_REQUIRED
    assert not moment_deliverable(prompt, options, scoring_mode="correct_option")
    card = SimpleNamespace(
        prompt=prompt,
        options=[SimpleNamespace(label=o["label"], is_correct=o["isCorrect"]) for o in options],
        scoring_mode="correct_option",
        content_format="trivia",
        quality_details={},
    )
    assert not _factual_answer_ok(card)

    math = opts("₹100", "₹80", "₹120", "₹200")
    assert moment_deliverable("What is 20% of ₹500?", math, scoring_mode="correct_option")

    evidence = {
        "verification": {
            "status": VERIFIED,
            "method": "retrieved-source-evidence",
            "ruleVersion": RULE_VERSION,
            "evidence": [{"source": "https://en.wikipedia.org/wiki/Example", "excerpt": "Actor A starred in the film.", "supports": "Actor A"}],
        }
    }
    assert moment_deliverable(prompt, options, scoring_mode="correct_option", quality_details=evidence)
    held = {"verification": {"status": REVIEW_REQUIRED, "method": "retrieved-source-evidence", "ruleVersion": RULE_VERSION}}
    assert not moment_deliverable("What is 20% of ₹500?", math, scoring_mode="correct_option", quality_details=held)


def test_feed_holds_rejected_opinion_cards() -> None:
    from app.modules.content.verification import moment_deliverable

    assert moment_deliverable(
        "Who would you pick for the last over: Bumrah or Shami?",
        opts("Bumrah", "Shami"),
        scoring_mode="none",
        content_format="poll",
    )
    assert not moment_deliverable(
        "Shreyas Iyer scored 102 off 43 against New Zealand. Who was the best batter?",
        opts("Sanju Samson", "Shreyas Iyer", "Naman Dhir", "Someone else"),
        scoring_mode="none",
        content_format="poll",
    )


def test_pack_delivery_holds_ambiguous_emoji_items() -> None:
    from app.modules.content.verification import game_item_deliverable

    r9 = emoji("ef.r9", "Ronaldo Nazário", ["Ronaldo", "R9"])
    cr7 = emoji("ef.ronaldo", "Cristiano Ronaldo", ["Ronaldo", "CR7"])
    assert not game_item_deliverable(r9, peers=[r9, cr7])
    fixed = emoji("ef.r9", "Ronaldo Nazário", ["R9", "Brazilian Ronaldo"])
    fixed_cr7 = emoji("ef.ronaldo", "Cristiano Ronaldo", ["CR7"])
    assert game_item_deliverable(fixed, peers=[fixed, fixed_cr7])

    root = ROOT / "backend" / "reference_packs"
    for relative, ids in (
        ("emoji_football.json", {"ef.ronaldo": ["CR7"], "ef.r9": ["R9", "Brazilian Ronaldo"]}),
        ("hi/emoji_football.json", {"ef.ronaldo.hi": ["CR7"], "ef.r9.hi": ["R9", "ब्राज़ीलियाई रोनाल्डो"]}),
    ):
        items = json.loads((root / relative).read_text(encoding="utf-8"))["items"]
        by_id = {item["id"]: item for item in items}
        for item_id, aliases in ids.items():
            assert by_id[item_id]["aliases"] == aliases
        assert all(game_item_deliverable(item, peers=items) for item in items)


@pytest.mark.parametrize(
    "prompt,answer",
    [
        ("₹500 का 20% कितना है?", "₹100"),
        ("₹150 में से ₹40 घटाने पर कितना बचता है?", "₹110"),
    ],
)
def test_hindi_math_can_be_verified(prompt: str, answer: str) -> None:
    options = opts(answer, "₹90", "₹120", "₹130")
    assert verify_moment(prompt, options, scoring_mode="correct_option").status == VERIFIED


def test_hindi_word_puzzle_can_be_verified() -> None:
    options = opts("मित्र", "शत्रु", "पुस्तक", "नदी")
    assert verify_moment("अक्षरों को सही क्रम में लगाएँ: र ति म ्", options, scoring_mode="correct_option").status == VERIFIED
    wrong = opts("शत्रु", "मित्र", "पुस्तक", "नदी")
    assert verify_moment("अक्षरों को सही क्रम में लगाएँ: र ति म ्", wrong, scoring_mode="correct_option").status == REJECTED
    ambiguous = opts("कमल", "कलम", "नमक", "जल")
    assert verify_moment("अक्षर जोड़कर शब्द बनाएँ: ल म क", ambiguous, scoring_mode="correct_option").status == REJECTED
    blank = opts("किताब", "कमल", "नमक", "जल")
    assert verify_moment("खाली जगह भरें: कि_ाब", blank, scoring_mode="correct_option").status == VERIFIED


def test_english_word_puzzles_still_verify() -> None:
    assert verify_moment("Unscramble: LPAEP", opts("APPLE", "PEAR", "GRAPE", "MANGO"), scoring_mode="correct_option").status == VERIFIED
    assert verify_moment("Fill in the blank: B_OK", opts("BOOK", "BALL", "BIRD", "BOAT"), scoring_mode="correct_option").status == VERIFIED
    assert verify_moment("Unscramble: LPAEP", opts("PEAR", "APPLE", "GRAPE", "MANGO"), scoring_mode="correct_option").status == REJECTED
