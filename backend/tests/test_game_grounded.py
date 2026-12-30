import random
from datetime import UTC, datetime

import pytest

from app.modules.content.game_replenish import gate_game_candidate, generated_id, limit_jobs
from scripts.content_gen import game_grounded as gg

LEAD = "Anil Kumble is an Indian former international cricketer and captain."
F1 = "In 1999 Kumble dismissed all ten batsmen in a Test innings against Pakistan in Delhi."
F2 = "He was inducted into the ICC Cricket Hall of Fame in 2015."
PAGE = f"{LEAD} {F1} {F2}"
SUBJECT = {"id": "S1", "title": "Anil Kumble", "name": "Anil Kumble", "hindi": "अनिल कुंबले", "about": "Indian cricketer",
           "url": "https://en.wikipedia.org/wiki/Anil_Kumble", "proof": (LEAD, "Anil Kumble"), "facts": [F1, F2, LEAD]}
RAW = {"subject": "S1", "group": "bowl", "emoji": "🎳🔟", "difficulty": 0.3, "hindiName": "अनिल कुंबले",
       "hints": [{"fact": "S1.1", "en": "Took all ten wickets in a 1999 Test innings", "hi": "1999 में एक टेस्ट पारी में दसों विकेट लिए"},
                 {"fact": "S1.2", "en": "Inducted into the ICC Hall of Fame in 2015", "hi": "2015 में आईसीसी हॉल ऑफ फेम में शामिल"}]}
PASS = {"id": 0, "supported": True, "distinctive": True, "fair": True, "translationOk": True}


def model(verdicts):
    def call(messages, **_):
        return ({"results": verdicts} if "You check clues" in messages[0]["content"] else {"items": [RAW]}), 100, 50
    return call


def run(locale="en-IN", verdicts=(PASS,), ledger=None):
    return gg.generate("cricketer", locale, 4, [], ledger or gg.game_ledger({}), call=model(list(verdicts)),
                       loader=lambda *a: [SUBJECT])


@pytest.mark.parametrize(("locale", "answer"), [("en-IN", "Anil Kumble"), ("hi-IN", "अनिल कुंबले")])
def test_grounded_items_pass_the_gate(locale, answer):
    ledger = gg.game_ledger({})
    items, dropped = run(locale, ledger=ledger)
    assert not dropped and items[0]["answer"] == answer
    assert ledger.used == {"generation": 1, "verification": 1}
    item, reasons = gate_game_candidate(items[0], [], fetch=lambda url: PAGE)
    assert item and not reasons
    assert gate_game_candidate(items[0], [], fetch=lambda url: None)[0] is None


@pytest.mark.parametrize("verdicts", [[], [{**PASS, "supported": False}], [{**PASS, "fair": "yes"}], [{"id": 0}]])
def test_verification_fails_closed(verdicts):
    items, dropped = run(verdicts=verdicts)
    assert items == [] and dropped


def test_game_budget_is_capped():
    assert run(ledger=gg.game_ledger({"gameJobsPerRun": 0})) == ([], ["generation-budget-exhausted"])


@pytest.mark.parametrize(("hint", "reason"), [
    ({"fact": "S1.9", "en": "Took all ten wickets"}, "unknown-fact"),
    ({"fact": "S1.1", "en": "Kumble took all ten wickets"}, "hint-reveals-answer"),
    ({"fact": "S1.1", "en": "Took all ten wickets in 2001"}, "hint-number-not-in-evidence"),
    ({"fact": "S1.1", "en": "Took ten wickets against Australia"}, "hint-not-in-evidence"),
    ({"fact": "S1.1", "en": "Plays Test cricket for India"}, "weak-hint"),
])
def test_bad_hints_are_dropped(hint, reason):
    raw = {**RAW, "hints": [hint, RAW["hints"][1]]}
    assert gg.build(raw, {"S1": SUBJECT}, "cricketer", "en", set())[1] == reason


def test_wrong_hindi_name_and_reused_emoji():
    assert gg.build({**RAW, "hindiName": "सचिन तेंदुलकर"}, {"S1": SUBJECT}, "cricketer", "hi", set())[1] == "implausible-hindi-name"
    assert gg.build(RAW, {"S1": SUBJECT}, "cricketer", "en", {RAW["emoji"]})[1] == "invalid-emoji"


def test_catalogue_skips_existing_subjects():
    peers = [{"id": "cricketer.sachin", "answer": "Sachin Tendulkar"},
             {"id": generated_id("cricketer", "MS Dhoni", "hi-IN"), "answer": "धोनी"}]
    rows = gg.catalogue("cricketer", peers, random.Random(1))
    assert rows and "Sachin Tendulkar" not in rows and "MS Dhoni" not in rows


def test_evidence_is_copied_from_the_article():
    assert gg._evidence(PAGE, "Anil Kumble") == (LEAD, "Anil Kumble")
    assert gg._evidence(F1, "Anil Kumble") == (F1, "Kumble")


def test_job_limit_prefers_urgent_and_waiting_packs():
    jobs = [{"packId": p, "locale": "en-IN", "reason": r} for p, r in
            (("a", "below-target"), ("b", "below-target"), ("c", "below-minimum"))]
    runs = [{"category": "game:a", "language": "en-IN", "started_at": datetime.now(UTC)}]
    assert [j["packId"] for j in limit_jobs(jobs, runs, 2)] == ["c", "b"]


async def test_sources_are_prefetched_once_and_failures_remembered(monkeypatch):
    from app.modules.content import sources, verification

    sources.clear_cache()
    seen: list[str] = []
    monkeypatch.setattr(sources, "wiki_text_for_url", lambda url, **_k: seen.append(url))
    monkeypatch.setattr(verification, "_fetch_html", lambda *_a: None)
    url = "https://en.wikipedia.org/wiki/Anil_Kumble"
    await verification.prefetch_evidence([{"source": url}, {"source": url}], None, [{"source": "https://evil.test/x"}])
    assert verification._fetch(url) is None
    assert seen == [url]
    sources.clear_cache()


@pytest.mark.parametrize(("description", "fits"), [
    ("Warrior in the epic Mahabharata", True),
    ("Character from the epic Mahabharata", True),
    ("Personification of the river Ganges as a deity in Hinduism", True),
    ("Ancient Indian Sanskrit epic", False),
    ("City in Uttar Pradesh, India", False),
    ("Indian actor (born 1970)", False),
])
def test_myth_figures_from_epics_are_eligible(description, fits):
    assert gg._fits("myth_figure", description) is fits


def test_unreachable_sources_are_retried_and_reported(monkeypatch):
    monkeypatch.setattr(gg.fi, "lookup_pages", lambda titles: {})
    waits = []
    assert gg.generate("cricketer", "en-IN", 4, [], gg.game_ledger({}), sleep=waits.append) == ([], ["sources-unavailable"])
    assert len(waits) == 1


def test_dropped_model_call_gets_one_shared_retry():
    good, failures = model([PASS]), [g_error()]

    def flaky(messages, **kw):
        if failures:
            raise failures.pop()
        return good(messages, **kw)

    ledger = gg.game_ledger({"gameJobsPerRun": 3})
    kw = {"call": flaky, "loader": lambda *a: [SUBJECT], "sleep": lambda _s: None}
    items, _ = gg.generate("cricketer", "en-IN", 4, [], ledger, **kw)
    assert items and ledger.used == {"generation": 2, "verification": 1}
    failures.append(g_error())
    items, dropped = gg.generate("cricketer", "hi-IN", 4, [], ledger, **kw)
    assert items == [] and dropped[0].startswith("model-failed") and ledger.used["generation"] == 3


def g_error():
    return gg.g.ModelError("provider-unreachable: reset")
