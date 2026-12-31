"""Budget, planning, grounded generation, verification and publication regressions."""

from __future__ import annotations

import importlib.util
import io
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.modules.content import sources
from app.modules.content.budget import (
    DEFAULT_BUDGET,
    PIPELINE,
    Budget,
    BudgetExhausted,
    BudgetLedger,
    PoolState,
    cooldown_for,
    decide_pool,
    mix_for,
    select_pools,
)
from app.modules.content.duplicates import PublishedPrompt, gambling_word
from app.modules.content.grounded_plan import decode_metrics, encode_notes, pool_states
from app.modules.content.grounding import alias_plausible, contains_phrase, strict_evidence_issue
from app.modules.content.verification import moment_deliverable, verify_moment
from app.modules.runtime_config.validate import RuntimeConfigError, validate_config
from scripts.content_gen import feed_images as fi
from scripts.content_gen import grounded as g
from scripts.content_gen import grounded_run as gr
from scripts.content_gen.puzzles import generate_puzzles

NOW = datetime(2026, 12, 30, 8, tzinfo=UTC)
FACT = "In 2008, Gambhir was signed by the Kolkata Knight Riders franchise for the inaugural season."
URL = "https://en.wikipedia.org/wiki/Gautam_Gambhir"
QUESTION = "Which franchise signed Gautam Gambhir in 2008?"
ANSWER = "Kolkata Knight Riders"
WRONG = ["Mumbai Indians", "Chennai Super Kings", "Rajasthan Royals", "Deccan Chargers"]


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(sources, "wiki_hindi_title", lambda *_a, **_k: None, raising=False)


def image_info(name="Gambhir"):
    return {"file": f"{name}.jpg", "url": f"https://upload.wikimedia.org/wikipedia/commons/{name}.jpg",
            "page": f"https://commons.wikimedia.org/wiki/File:{name}.jpg", "width": 800, "height": 1000,
            "mime": "image/jpeg", "license": "CC BY-SA 4.0", "licenseUrl": "https://creativecommons.org/licenses/by-sa/4.0",
            "credit": "A. Photographer", "restrictions": "", "categories": "", "description": "", "nonFree": False}


def subject(title="Gautam Gambhir", fact=FACT, sid="S1", qid="Q1", pictured=None):
    page = {"title": title, "requested": title, "wikidata": qid, "description": "Indian cricketer (born 1981)",
            "file": f"{title}.jpg", "hindi": "गौतम गंभीर"}
    facts = [{"text": fact, "context": fact, "prev": "", "next": ""}]
    return g.Subject(sid, title, sources.wiki_url(title), page["description"], page, pictured or page,
                     image_info(qid), facts, fact)


def quiz_raw(**over):
    return {"kind": "quiz", "subject": "S1", "fact": "S1.1", "prompt": QUESTION, "answer": ANSWER,
            "distractors": WRONG, "explanation": f"Gambhir was signed by {ANSWER} in 2008.", **over}


def hindi_raw(**over):
    def pair(en, hi):
        return {"en": en, "hi": hi}

    return {"kind": "quiz", "subject": "S1", "fact": "S1.1",
            "question": pair(QUESTION, "2008 में गौतम गंभीर को किस फ्रेंचाइज़ी ने साइन किया?"),
            "correct": pair(ANSWER, "कोलकाता नाइट राइडर्स"),
            "wrong": [pair(e, h) for e, h in zip(WRONG, ["मुंबई इंडियंस", "चेन्नई सुपर किंग्स", "राजस्थान रॉयल्स", "डेक्कन चार्जर्स"], strict=True)],
            **over}


POLL = {"kind": "poll", "subject": "S1", "prompt": "What made Gautam Gambhir so tough to bowl at?",
        "options": ["Fearless sweep shots", "Calm under pressure", "Sharp running"]}


def build(raw, language="en", category="cricket", subj=None):
    subj = subj or subject()
    return g.build_card(raw, category=category, language=language, subjects={subj.sid: subj}, rng=random.Random(1))


def verdict_for(messages, **over):
    items = json.loads(messages[1]["content"])["items"]
    out = []
    for item in items:
        labels = item.get("optionsEn") or item["options"]
        out.append({"id": item["id"], "choice": labels.index(ANSWER), "supported": True, "otherAnswer": "", "unique": True, "clear": True, "plausible": True,
                    "suitable": True, "translationOk": True, **over})
    return {"results": out}


def fake_model(quizzes=(), polls=(), verify=None, calls=None):
    def call(messages, **_kw):
        verifying = messages[0]["content"].startswith("You are a strict fact checker")
        if calls is not None:
            calls.append("verification" if verifying else "generation")
        if verifying:
            if isinstance(verify, Exception):
                raise verify
            return verify(messages) if verify else verdict_for(messages), 500, 100
        return {"quizzes": list(quizzes), "polls": list(polls)}, 3000, 1500
    return call


def finder(*_a, **_k):
    return [subject()]


def run_pool(call, quizzes=1, polls=1, category="cricket", language="en"):
    ledger = BudgetLedger(Budget(generation_calls=2, verification_calls=2))
    ledger.reserve(f"{category}:{language}", category)
    job = {"category": category, "language": language, "count": quizzes + polls, "quizTarget": quizzes, "pollTarget": polls}
    result = g.generate_pool(job, ledger=ledger, history=[], recent_prompts=[], recent_subjects=[],
                             registry=fi.ImageRegistry(), call=call, finder=finder, rng=random.Random(2), sleep=lambda _s: None)
    return result, ledger


# ------------------------------------------------------------------ budget


def test_budgets_are_independent_hard_caps():
    ledger = BudgetLedger(Budget(generation_calls=1, verification_calls=1))
    ledger.reserve("a", "cricket")
    ledger.acquire("generation", "a")
    with pytest.raises(BudgetExhausted, match="generation-budget-exhausted"):
        ledger.acquire("generation", "a", retry=True)
    ledger.acquire("verification", "a")
    assert ledger.used == {"generation": 1, "verification": 1}


def test_retry_cannot_take_another_pools_first_pass():
    ledger = BudgetLedger(Budget(generation_calls=2, verification_calls=2))
    ledger.reserve("a", "cricket")
    ledger.reserve("b", "cricket")
    ledger.acquire("generation", "a")
    assert ledger.blocked("generation", "a", retry=True) == "generation-reserved-for-first-pass"
    ledger.acquire("generation", "b")


def test_retries_are_bounded():
    ledger = BudgetLedger(Budget(generation_calls=5, max_retries_per_pool=1))
    ledger.acquire("generation", "a", retry=True)
    assert ledger.blocked("generation", "a", retry=True) == "retry-limit"


def test_runtime_and_cost_limits():
    clock = [0.0]
    ledger = BudgetLedger(Budget(max_runtime_seconds=60), clock=lambda: clock[0])
    clock[0] = 61
    assert ledger.blocked("generation", "a") == "runtime-limit"
    ledger = BudgetLedger(Budget(max_cost_usd=0.01, output_cost_per_million=1.0))
    ledger.reserve("a", "cricket")
    ledger.acquire("generation", "a")
    ledger.record("generation", "a", retry=False, ok=True, seconds=1, output_tokens=6000)
    assert ledger.blocked("verification", "a") == "cost-limit"


def test_poll_and_puzzle_pools_reserve_no_verification():
    ledger = BudgetLedger(Budget())
    ledger.reserve("p", "boys-girls")
    ledger.reserve("m", "maths")
    assert ledger.reserved == {"generation": {"p"}, "verification": set()}


def test_max_calls_scales_both_budgets():
    budget = Budget.from_config({}, max_calls=8)
    assert (budget.generation_calls, budget.verification_calls) == (4, 4)
    assert Budget.from_config(budget.to_dict()) == budget


def test_budget_is_runtime_configurable():
    cfg = validate_config({"generationBudget": {"generationCalls": 8, "verificationCalls": 7}})
    assert cfg["generationBudget"]["generationCalls"] == 8
    assert cfg["generationBudget"]["verificationCalls"] == 7
    for bad in ({"generationCalls": 500}, {"pipeline": "x"}, {"nope": 1}, {"generationModel": "a b"}):
        with pytest.raises(RuntimeConfigError):
            validate_config({"generationBudget": bad})


# ------------------------------------------------------------------ planning


def test_zero_unseen_pool_at_target_is_replenished():
    plan = decide_pool(PoolState("cricket", "en", available=14, unseen=0, quizzes=5), DEFAULT_BUDGET, now=NOW)
    assert plan.generate and plan.reason == "zero-unseen" and plan.count == 4
    healthy = decide_pool(PoolState("cricket", "en", available=14, unseen=8, quizzes=5), DEFAULT_BUDGET, now=NOW)
    assert healthy.reason == "inventory-healthy"


def test_full_pool_rotates_seen_cards():
    state = PoolState("cricket", "en", available=23, unseen=0, quizzes=5)
    assert decide_pool(PoolState("cricket", "en", available=24), DEFAULT_BUDGET, now=NOW).reason == "inventory-at-maximum"
    state.rotatable = ["a", "b", "c", "d"]
    plan = decide_pool(state, DEFAULT_BUDGET, now=NOW)
    assert plan.count == 4 and plan.rotate == ["a", "b", "c"]


def test_cooldown_is_capped():
    assert cooldown_for(20, 4, DEFAULT_BUDGET) <= timedelta(hours=12)
    state = PoolState("cricket", "en", consecutive_failures=20, last_attempt=NOW - timedelta(hours=13))
    assert decide_pool(state, DEFAULT_BUDGET, now=NOW).generate
    state.last_attempt = NOW - timedelta(hours=2)
    assert decide_pool(state, DEFAULT_BUDGET, now=NOW).reason == "cooldown-after-unproductive-run"


def test_selection_balances_languages_and_reports_unclaimed():
    cats = ["cricket", "football", "kpop", "bollywood"]
    plans = [decide_pool(PoolState(c, lang, demand=9 if lang == "en" else 1), DEFAULT_BUDGET, now=NOW)
             for c in cats for lang in ("en", "hi")]
    plans.append(decide_pool(PoolState("maths", "en", blocked="category-hidden"), DEFAULT_BUDGET, now=NOW))
    chosen, unclaimed = select_pools(plans, Budget(generation_calls=5, verification_calls=5), DEFAULT_BUDGET, now=NOW)
    assert sorted(p.state.language for p in chosen) == ["en", "en", "hi", "hi"]
    assert len({p.state.category for p in chosen}) == 4
    assert {u["reason"] for u in unclaimed} == {"generation-budget", "category-hidden"}


def test_starved_pool_moves_ahead():
    fresh = decide_pool(PoolState("cricket", "en", last_attempt=NOW - timedelta(hours=4)), DEFAULT_BUDGET, now=NOW)
    old = decide_pool(PoolState("kpop", "en", available=8, unseen=8, last_attempt=NOW - timedelta(hours=40)), DEFAULT_BUDGET, now=NOW)
    chosen, _ = select_pools([fresh, old], Budget(generation_calls=1, verification_calls=1), DEFAULT_BUDGET, now=NOW)
    assert chosen[0].state.category == "kpop"


def test_mix_covers_quizzes_and_polls():
    assert mix_for(PoolState("boys-girls", "en"), 4, DEFAULT_BUDGET) == (0, 4)
    assert mix_for(PoolState("cricket", "en", quizzes=5), 4, DEFAULT_BUDGET) == (2, 2)
    assert decide_pool(PoolState("memory-games", "en"), DEFAULT_BUDGET, now=NOW).reason == "requires-game-pack-images"


def _inventory(runs):
    snap = SimpleNamespace(category="cricket", language="en", active_eligible=10, active_polls=10, unseen=0,
                           answered_trivia=0, answered=0)
    policy = SimpleNamespace(min_inventory=6, target_inventory=12, max_inventory=24)
    cfg = {"generation": {"categories": ["cricket"], "languages": ["en"], "disabledPools": []}}
    return {"now": NOW, "runs": runs, "snapshots": [snap], "policies": {"cricket": policy}, "signals": {"cricket": None}}, cfg


def test_deferred_and_legacy_failures_do_not_cool_down(monkeypatch):
    from app.modules.content import grounded_plan

    monkeypatch.setattr(grounded_plan, "available_inventory", lambda s: s.active_eligible)
    monkeypatch.setattr(grounded_plan, "demand_score", lambda *_a: 1.0)

    def run(hours, notes, status="failed", published=0):
        return SimpleNamespace(category="cricket", language="en", status=status, published=published, notes=notes,
                               started_at=NOW - timedelta(hours=hours))

    data, cfg = _inventory([run(1, "deferred=cost-limit"), run(5, "legacy failure"), run(9, "", "published", 3)])
    [state] = pool_states(data, cfg, allowlist=None, hidden=set())
    assert state.consecutive_failures == 0 and state.last_attempt == NOW - timedelta(hours=5)
    assert state.last_success == NOW - timedelta(hours=9)
    data, cfg = _inventory([run(1, f"pipeline={PIPELINE}"), run(5, f"pipeline={PIPELINE}")])
    [state] = pool_states(data, cfg, allowlist=None, hidden={"cricket"})
    assert state.consecutive_failures == 2 and state.blocked == "category-hidden"
    assert decode_metrics(encode_notes("x", {"tokens": 5})) == {"tokens": 5}


def test_simulation_favours_recommended_budget():
    from scripts.content_gen.budget_sim import simulate

    small, chosen = simulate(6, 6, 1, runs=12, consume=2.0), simulate(12, 12, 1, runs=12, consume=2.0)
    assert chosen["firstRunCards"] > small["firstRunCards"]
    assert chosen["zeroUnseenPoolHoursPerDay"] < small["zeroUnseenPoolHoursPerDay"]
    assert chosen["maxRuntimeSeconds"] < DEFAULT_BUDGET["maxRuntimeSeconds"]


# ------------------------------------------------------------------ evidence


def _opts(answer=ANSWER, wrong=WRONG[:3]):
    return [{"label": answer, "isCorrect": True}, *({"label": w, "isCorrect": False} for w in wrong)]


def _verify(evidence, prompt=QUESTION, options=None, page=FACT):
    return verify_moment(prompt, options or _opts(), scoring_mode="correct_option", content_format="trivia",
                         evidence=evidence, fetch=lambda _u: page)


def test_strict_evidence_verifies_and_survives_storage():
    result = _verify([{"source": URL, "excerpt": FACT, "grounding": "strict"}])
    assert result.status == "verified"
    details = {"verification": result.to_dict()}
    assert moment_deliverable(QUESTION, _opts(), scoring_mode="correct_option", content_format="trivia", quality_details=details)
    swapped = _opts(WRONG[0], [ANSWER, *WRONG[1:3]])
    assert not moment_deliverable(QUESTION, swapped, scoring_mode="correct_option", content_format="trivia", quality_details=details)


def test_strict_evidence_fails_closed():
    good = {"source": URL, "excerpt": FACT, "grounding": "strict"}
    assert _verify([{**good, "excerpt": FACT.replace("inaugural", "opening")}]).status != "verified"
    assert _verify([good], page=None).status != "verified"
    assert _verify([{**good, "source": "https://example.com/x"}]).status != "verified"
    assert _verify([]).status != "verified"
    # A caller-supplied gloss cannot override the card's own wording.
    assert _verify([{**good, "question": QUESTION}], prompt="Which franchise signed Gautam Gambhir in 2014?").status != "verified"
    assert not moment_deliverable(QUESTION, _opts(), scoring_mode="correct_option",
                                  quality_details={"verification": {"status": "verified", "verifiedAt": NOW.isoformat()}})


def test_hindi_alias_is_checked_and_kept():
    card, issue = build(hindi_raw(), "hi")
    assert issue is None
    evidence = card.evidence("hi")
    assert evidence[0]["alias"] == ANSWER
    result = _verify(evidence, card.prompt, card.options)
    assert result.status == "verified"
    stored = result.to_dict()["evidence"]
    assert _verify(stored, card.prompt, card.options).status == "verified"
    assert _verify([{**evidence[0], "alias": ""}], card.prompt, card.options).status != "verified"
    assert alias_plausible("मुंबई इंडियंस", "Mumbai Indians")
    assert not alias_plausible("चेन्नई", "Kolkata Knight Riders")


def test_evidence_rules():
    assert not contains_phrase("born in 1947", "4")
    check = {"question": QUESTION, "answer": ANSWER, "excerpt": FACT, "source": URL}
    assert strict_evidence_issue(**check) is None
    assert strict_evidence_issue(**{**check, "answer": "Mumbai Indians"}) == "evidence-does-not-support-answer"
    assert strict_evidence_issue(**{**check, "distractors": ["inaugural season"]}) == "distractor-in-evidence"


def test_gambling_check_uses_whole_words():
    assert gambling_word("Which is better between the two? A mistake.") is None
    assert gambling_word("Place your bets") == "bets"


# ------------------------------------------------------------------ generation


def test_excerpt_comes_from_the_source():
    card, issue = build(quiz_raw(excerpt="invented"))
    assert issue is None and card.excerpt == FACT and card.labels[card.correct] == ANSWER


@pytest.mark.parametrize(("over", "reason"), [
    ({"answer": "Sunrisers Hyderabad"}, "evidence-does-not-support-answer"),
    ({"fact": "S9.1"}, "unknown-fact"),
    ({"prompt": "How many runs did Gautam Gambhir score in 2008?"}, "count-question"),
    ({"prompt": "What is Gautam Gambhir known for?"}, "vague-question"),
    ({"prompt": "Which franchise currently has Gautam Gambhir?"}, "volatile-fact"),
    ({"prompt": "In which district did Gautam Gambhir debut?"}, "vague-question"),
    ({"prompt": "Which national team did Gautam Gambhir represent?"}, "trivial-question"),
    ({"prompt": "Which team did Gautam Gambhir win the 2008 World Cup with?"}, "trivial-question"),
    ({"prompt": "Which franchise featured Gautam Gambhir in a leading role?"}, "ambiguous-question"),
    ({"prompt": "In one Gambhir account, which franchise signed him?"}, "vague-question"),
    ({"distractors": WRONG[:2]}, "invalid-options"),
])
def test_bad_candidates_are_rejected(over, reason):
    assert build(quiz_raw(**over))[1] == reason


def test_examples_and_disputed_accounts_rejected():
    raw = quiz_raw(prompt="Which franchise did Gautam Gambhir play for?")
    listed = subject(fact="Gambhir played for several franchises, including the Kolkata Knight Riders.")
    assert build(raw, subj=listed)[1] == "example-from-a-list"
    assert not g.is_example("Kolkata Knight Riders signed Gambhir, including a bonus.", ANSWER)
    disputed = subject(fact="Some narrate that Gambhir joined the Kolkata Knight Riders franchise in 2008.")
    assert build(quiz_raw(), subj=disputed)[1] == "disputed-account"


def test_own_country_and_repeated_debuts():
    assert g.own_country("Australian cricketer (born 1974)", "Which team included Ricky Ponting when it won?", "Australian team")
    assert not g.own_country("Indian cricketer", "Which team did Ashwin face on debut?", "India")
    assert not g.own_country("Indian cricketer", QUESTION, ANSWER)
    assert g.gives_away("Which city was named in honour of Jamsetji Tata?", "Jamshedpur", ["Bhilai", "Rourkela"])
    one, _ = build(quiz_raw())
    two, _ = build(quiz_raw())
    one.prompt_en, two.prompt_en = "When did A debut?", "Which film was B's first film?"
    two.subject, two.concept, two.prompt = subject("Other Player"), "other", "Totally different wording here?"
    assert g._similar_in_batch(two, [one]) == "too-many-debut-questions"


def test_more_weak_questions_and_plain_spelling():
    assert g._text("Viśvāmitra and Pelé") == "Vishvamitra and Pelé"
    assert g.gives_away("Which point does Aditya-L1 orbit?", "Lagrange point 1", ["Lagrange point 2", "Lagrange point 3"])
    assert g._SCOPED_Q.search("Which French club did Alex Morgan join in 2017?")
    for prompt in ("Which team scored first in the 2008 final?", "Which broadcaster did Gautam Gambhir join?",
                   "Which trophy did Gautam Gambhir win before retiring?"):
        assert build(quiz_raw(prompt=prompt))[1] == "ambiguous-question"
    named = subject(fact="In 2008 the Kolkata Knight Riders franchise was named after a film by Gambhir.")
    assert build(quiz_raw(), subj=named)[1] == "ambiguous-question"


def test_versus_cannot_borrow_another_subject():
    a, b, show = subject(), subject("Virender Sehwag", sid="S2", qid="Q2"), subject("Eden Gardens", sid="S3", qid="Q3")
    show.description = "Cricket stadium in Kolkata"
    raw = {"kind": "this_or_that", "subject": "S1", "versus": ["S1", "S2"], "prompt": "Who would you watch open at Eden Gardens?",
           "options": ["Gautam Gambhir", "Virender Sehwag"]}
    subjects = {s.sid: s for s in (a, b, show)}
    assert g.build_card(raw, category="cricket", language="en", subjects=subjects, rng=random.Random(1))[1] == "versus-borrows-context"


def test_language_and_giveaway_checks():
    assert g.language_issue("hi", "कौन जीता?", ["India"]) == "latin-in-hindi"
    assert g.language_issue("en", "Who won कौन?", ["A"]) == "devanagari-in-english"
    assert g.gives_away("Which state is Kolkata biryani from in Bengal?", "West Bengal", ["Kerala", "Goa"])
    fact = "Masala chai is a popular beverage originating from South Asia in the old days."
    subj = subject("Masala chai", fact)
    raw = quiz_raw(prompt="Where did Masala chai originate?", answer="South Asia", distractors=["East Asia", "Europe", "Africa"])
    assert build(raw, category="indian-foods", subj=subj)[1] == "trivial-question"


def test_this_or_that_stays_in_the_mix():
    cards = []
    for fmt in ("poll", "poll", "this_or_that"):
        card, _ = build(POLL)
        card.content_format = fmt
        cards.append(card)
    leads = [g.mix_poll_formats(cards, random.Random(i)) for i in range(50)]
    assert all(len(m) == 3 and "this_or_that" in [c.content_format for c in m[:2]] for m in leads)
    assert 10 < sum(m[0].content_format == "this_or_that" for m in leads) < 30


def test_lazy_polls_rejected():
    assert build({**POLL, "options": ["Yes", "No"]})[1] == "yes-no-poll"
    assert build({**POLL, "prompt": "What is your favourite Gautam Gambhir shot?"})[1] == "lazy-poll"


def test_versus_pairs_like_with_like():
    player, team = subject(), subject("Mumbai Indians", sid="S2", qid="Q2")
    team.description = "Indian Premier League franchise"
    raw = {"kind": "this_or_that", "subject": "S1", "versus": ["S1", "S2"], "prompt": "Who brings more drama to a big match?",
           "options": ["Gautam Gambhir", "Mumbai Indians"]}
    assert g.build_card(raw, category="cricket", language="en", subjects={"S1": player, "S2": team}, rng=random.Random(1))[1] == "mismatched-pairing"


def test_redirects_and_off_category_subjects():
    assert not any("TV series" in a or a == "Squid Game" for a, _ in g.SUBJECTS["kpop"])
    assert not g.redirect_ok("indian-foods", "Siddu", {"title": "Siddaramaiah", "description": "Indian politician"})
    assert not g._fits_category("kpop", {"description": "South Korean actor and model (born 1970)"})
    assert g._fits_category("kpop", {"description": "South Korean girl group"})


def test_article_facts_skip_unsafe_and_volatile():
    raw = f"{FACT}\nHe currently plays for the team and is expected to return soon.\n== Personal life ==\n" \
          "Gambhir married in 2011 and the couple have two daughters together."
    assert [f["text"] for f in g.article_facts(raw, category="cricket")] == [FACT]


def test_verified_quiz_is_kept():
    result, ledger = run_pool(fake_model([quiz_raw()]), polls=0)
    assert len(result.cards) == 1, result.rejections
    assert result.cards[0].verdict["model"] == "passed"
    assert ledger.used == {"generation": 1, "verification": 1}


@pytest.mark.parametrize("verify", [
    RuntimeError("timeout"),
    lambda _m: {"results": []},
    lambda m: verdict_for(m, unique=None),
    lambda m: verdict_for(m, choice=-1),
])
def test_incomplete_verification_drops_quizzes_only(verify):
    result, _ = run_pool(fake_model([quiz_raw()], [POLL], verify=verify))
    assert [c.kind for c in result.cards] == ["poll"], result.rejections
    assert result.counts["verified"] == 0


def test_polls_use_no_verification():
    calls = []
    raw = {"kind": "poll", "subject": "weekend plans", "prompt": "Who cancels weekend plans at the last minute?",
           "options": ["The overplanner", "The night owl"]}
    result, ledger = run_pool(fake_model(polls=[raw], calls=calls), quizzes=0, category="boys-girls")
    assert calls == ["generation"] and ledger.used["verification"] == 0
    assert len(result.cards) == 1, result.rejections


def test_duplicates_rejected_before_verification():
    card, _ = build(quiz_raw())
    history = [PublishedPrompt(QUESTION, "en", None, None, "live")]
    assert g.quality_issue(card, category="cricket", language="en", history=history) == "exact-duplicate"


def test_dropped_connections_are_handled(monkeypatch):
    import http.client
    import urllib.request

    def drop(*_a, **_k):
        raise http.client.IncompleteRead(b"")

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr(urllib.request, "urlopen", drop)
    with pytest.raises(g.ModelError, match="provider-connection-dropped"):
        g.chat_json([], timeout=5, temperature=0)
    assert sources.get_json("https://en.wikipedia.org/w/api.php?dropped=1", attempts=1) is None
    monkeypatch.setattr(gr.time, "sleep", lambda _s: None)
    assert not gr.image_available("https://example.test/a.jpg")


def test_discovery_retries_in_place():
    tries = []

    def flaky(*_a, **_k):
        tries.append(1)
        if len(tries) == 1:
            raise OSError("reset")
        return [subject()]

    ledger = BudgetLedger(Budget(generation_calls=1, verification_calls=1))
    ledger.reserve("cricket:en", "cricket")
    job = {"category": "cricket", "language": "en", "count": 1, "quizTarget": 1, "pollTarget": 0}
    result = g.generate_pool(job, ledger=ledger, history=[], recent_prompts=[], recent_subjects=[],
                             registry=fi.ImageRegistry(), call=fake_model([quiz_raw()]), finder=flaky, sleep=lambda _s: None)
    assert len(tries) == 2 and len(result.cards) == 1 and not result.error


def test_unavailable_model_falls_back(monkeypatch):
    seen = []

    def fake(_m, *, model, **_k):
        seen.append(model)
        if model:
            raise g.ModelError('provider-http-404: {"error": "The model `x` does not exist"}')
        return {}, 1, 1

    monkeypatch.setattr(g, "_chat_json", fake)
    monkeypatch.setattr(g, "_UNAVAILABLE_MODELS", set())
    g.chat_json([], timeout=5, temperature=0, model="x")
    g.chat_json([], timeout=5, temperature=0, model="x")
    assert seen == ["x", "", ""]


@pytest.mark.parametrize("category", ["maths", "math-puzzles", "word-puzzles"])
@pytest.mark.parametrize("language", ["en", "hi"])
def test_puzzles_are_deterministic(category, language):
    result = generate_puzzles({"category": category, "language": language, "count": 3}, history=[], rng=random.Random(3))
    assert len(result.cards) == 3, result.rejections
    for card in result.cards:
        options = card.options
        other = (card.correct + 1) % len(options)
        for i, option in enumerate(options):
            option["isCorrect"] = i == other
        wrong = verify_moment(card.prompt, options, scoring_mode="correct_option", content_format=card.content_format,
                              content_type=card.content_type, fetch=lambda _u: None)
        assert wrong.status != "verified"


# ------------------------------------------------------------------ runner


def jpeg():
    from PIL import Image

    image = Image.effect_mandelbrot((400, 500), (-2, -1.5, 1, 1.5), 40).convert("RGB")
    out = io.BytesIO()
    image.save(out, "JPEG")
    return out.getvalue()


class FakeApi:
    def __init__(self, jobs=None, context=None, history=(), reject=(), plan=None):
        self.jobs = jobs if jobs is not None else [{"runId": "r1", "category": "cricket", "language": "en", "count": 1,
                                                    "reason": "zero-unseen", "quizTarget": 1, "pollTarget": 0}]
        self.context, self.history, self.reject, self.plan = context or {}, list(history), set(reject), plan or {}
        self.calls, self.created, self.transitions, self.finished = [], [], [], []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path.endswith("/history"):
            return {"moments": self.history}
        if path.endswith("/pipeline-context"):
            return self.context
        if path.endswith("/generation-plan"):
            return {"pipeline": PIPELINE, "jobs": self.jobs, "settings": DEFAULT_BUDGET, "unclaimedPools": [], **self.plan}
        if path.endswith("/media"):
            return {"key": body["key"], "url": f"https://cdn.test/{body['key']}"}
        if path.endswith("/finish"):
            self.finished.append(body)
            return {"status": body["status"]}
        if path.endswith("/transition"):
            self.transitions.append((path.split("/")[-2], body["status"]))
            return {"id": path.split("/")[-2], "status": body["status"]}
        if path.endswith("/moments"):
            if body["prompt"] in self.reject:
                raise RuntimeError('POST x -> 422: {"code": "rejected_candidate", "message": "nope"}')
            self.created.append(body)
            media = body["imageMeta"]
            return {"id": f"m{len(self.created)}", "status": "draft",
                    "verification": {"status": "verified", "method": "retrieved", "evidence": body.get("evidence") or [{}]},
                    "media": {"status": "attached" if media.get("prompt") or media.get("options") else "fallback"}}
        return {}


@pytest.fixture
def online_images(monkeypatch):
    data = jpeg()
    monkeypatch.setattr(fi, "download", lambda *_a, **_k: data)


def runner(api, call=None, **kw):
    kw.setdefault("available", lambda _u: True)
    return gr.Runner(api, {"cricket": "c1", "maths": "c2"}, call=call or fake_model([quiz_raw()]), finder=finder,
                     headlines=lambda _c: [], sleep=lambda _s: None, rng=random.Random(4), **kw)


def test_runner_publishes_with_image_and_metrics(online_images):
    api = FakeApi()
    report = runner(api).run()
    assert report["ok"], report
    body = api.created[0]
    assert body["promptImageKey"].startswith("feed/cricket/") and body["imageMeta"]["prompt"]["subject"] == "Gautam Gambhir"
    assert body["evidence"][0]["excerpt"] == FACT and body["pipeline"] == PIPELINE
    assert api.transitions == [("m1", "ready"), ("m1", "live")]
    assert api.finished[0]["modelCalls"] == 2 and api.finished[0]["metrics"]["counts"]["newlyPublished"] == 1
    assert report["images"]["coverage"] == 1.0 and report["images"]["byLanguage"]["en"]["attached"] == 1
    assert report["budget"]["verificationUsed"] == 1
    assert "success" in gr.summary_markdown(report)


def test_broken_image_keeps_content(online_images):
    api = FakeApi()
    report = runner(api, available=lambda _u: False).run()
    assert report["ok"] and "promptImageKey" not in api.created[0]
    assert api.created[0]["imageMeta"]["reason"] == "stored-image-unavailable"
    assert report["images"]["failed"] == 1 and report["images"]["fallback"] == 1 and report["counts"]["failed"] == 0
    assert any("coverage" in w for w in report["warnings"])


def test_required_image_blocks_publication():
    card, _ = build(quiz_raw())
    card.content_type = "image_guess"
    item = gr.illustrate(card, category="cricket", language="en", registry=fi.ImageRegistry(), enabled=False, store=lambda _i: None)
    api = FakeApi()
    r = runner(api)
    run = gr.PoolRun(api.jobs[0], g.PoolResult("cricket", "en", 1))
    r._publish(run, [item])
    assert not api.created and run.result.rejections[0]["reason"].startswith("image-required")


def test_recovered_cards_are_not_new_publications():
    api = FakeApi(context={"recoverable": [{"id": "old", "status": "draft", "categorySlug": "cricket", "contentLang": "en"}]})
    report = runner(api, call=fake_model()).run()
    assert report["counts"]["recovered"] == 1 and report["counts"]["newlyPublished"] == 0
    assert not report["ok"] and api.finished[0]["published"] == 0


def test_failed_pool_preserves_live_content():
    history = [{"id": "exp", "prompt": "Old card", "categorySlug": "cricket", "contentLang": "en", "status": "live",
                "endsAt": "2020-01-01T00:00:00Z"}]
    api = FakeApi(context={"expired": ["exp"]}, history=history)
    api.jobs[0]["rotate"] = ["stale"]
    report = runner(api, call=fake_model()).run()
    assert not report["ok"] and api.transitions == []
    assert report["budget"]["retriedCalls"] == 1


def test_rotation_and_expiry_follow_publication(online_images):
    history = [{"id": i, "prompt": f"Old {i}", "categorySlug": "cricket", "contentLang": "en", "status": "live",
                "endsAt": "2020-01-01T00:00:00Z"} for i in ("exp", "legacy")]
    api = FakeApi(context={"expired": ["exp"]}, history=history)
    api.jobs[0]["rotate"] = ["stale"]
    assert runner(api).run()["retired"] == 2
    assert ("stale", "retired") in api.transitions and ("exp", "retired") in api.transitions
    assert not any(mid == "legacy" for mid, _ in api.transitions)
    api = FakeApi()
    runner(api, retire=False).run()
    assert next(b for _m, p, b in api.calls if p.endswith("generation-plan"))["rotate"] is False


def test_rejected_card_is_replaced_by_spare():
    api = FakeApi(jobs=[{"runId": "r1", "category": "maths", "language": "en", "count": 2, "quizTarget": 2, "pollTarget": 0}])
    report = runner(api, images=False).run()
    assert report["counts"]["newlyPublished"] == 2 and report["budget"]["generationUsed"] == 0

    api = FakeApi(reject={QUESTION})
    r = runner(api, images=False)
    first, _ = build(quiz_raw())
    spare, _ = build(quiz_raw(prompt="Which franchise signed Virender Sehwag in 2008?"),
                     subj=subject("Virender Sehwag", FACT.replace("Gambhir", "Sehwag"), qid="Q2"))
    for card in (first, spare):
        card.verdict["model"] = "passed"
    run = gr.PoolRun(api.jobs[0], g.PoolResult("cricket", "en", 1, spares=[spare]))
    r._publish(run, [gr.Illustrated(first)])
    assert run.result.counts["newlyPublished"] == 1 and run.result.counts["rejected"] == 1


def test_disabled_schedule_is_not_success():
    report = runner(FakeApi(jobs=[], plan={"scheduleDisabled": True}), scheduled=True).run()
    assert not report["ok"]
    assert not runner(FakeApi(jobs=[]), allowlist=[{"category": "cricket", "language": "en"}]).run()["ok"]


def test_crash_closes_claimed_runs():
    api = FakeApi(jobs=[{"runId": "r1", "category": "unknown", "language": "en", "count": 1}])
    report = runner(api).run()
    assert not report["ok"] and api.finished[0]["status"] == "failed"


def test_refresh_script_routes_to_grounded_pipeline(monkeypatch):
    path = Path(__file__).resolve().parents[2] / "scripts" / "refresh_feed_content.py"
    spec = importlib.util.spec_from_file_location("refresh_feed_content_g", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    api = FakeApi(jobs=[{"runId": "r1", "category": "maths", "language": "en", "count": 2, "quizTarget": 2, "pollTarget": 0}])

    def req(method, url, *, headers, body=None):
        path_ = url.replace("http://api", "")
        if "categories" in path_:
            return {"pipeline": PIPELINE, "categories": [{"id": "c2", "slug": "maths"}]}
        if path_.endswith("/runtime-config"):
            return {"config": {"generationBudget": {"pipeline": PIPELINE}}}
        return api(method, path_, body)

    monkeypatch.setattr(module, "req", req)
    monkeypatch.setattr(module, "claim_cms_requests", lambda **_k: [])
    monkeypatch.setattr("sys.argv", ["x", "--api-url", "http://api", "--admin-key", "k", "--pools", "maths:en",
                                     "--no-images", "--max-calls", "6"])
    assert module.main() == 0
    plan = next(b for _m, p, b in api.calls if p.endswith("generation-plan"))
    assert plan["maxCalls"] == 6 and plan["pipeline"] == PIPELINE


@pytest.mark.asyncio
@pytest.mark.skipif(not __import__("os").environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
async def test_rotation_spares_legacy_quizzes_and_handmade_cards():
    import os

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.modules.content.grounded_plan import rotatable_cards

    url = os.environ["TEST_DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        for sql in (
            "CREATE TEMP TABLE categories (id int, slug text)",
            "CREATE TEMP TABLE moments (id text, category_id int, content_lang text, status text, generation_batch_id text,"
            " ends_at timestamptz, starts_at timestamptz, created_at timestamptz, quality_details jsonb, scoring_mode text)",
            "CREATE TEMP TABLE moment_views (moment_id text)",
            "CREATE TEMP TABLE responses (moment_id text)",
            "INSERT INTO categories VALUES (1, 'cricket')",
        ):
            await conn.execute(text(sql))
        rows = [("ours", "b", 9, PIPELINE, "correct_option"), ("poll", "b", 8, "", "none"),
                ("legacy-quiz", "b", 8, "", "correct_option"), ("handmade", None, 8, "", "none"),
                ("recent", "b", 1, PIPELINE, "none"), ("unseen", "b", 8, PIPELINE, "none")]
        for mid, batch, days, pipeline, scoring in rows:
            await conn.execute(text("INSERT INTO moments VALUES (:i, 1, 'en', 'live', :b, NULL, :s, :s, CAST(:q AS jsonb), :m)"),
                               {"i": mid, "b": batch, "s": NOW - timedelta(days=days), "q": json.dumps({"pipeline": pipeline}), "m": scoring})
            if mid != "unseen":
                await conn.execute(text("INSERT INTO moment_views VALUES (:i)"), {"i": mid})
        assert await rotatable_cards(AsyncSession(bind=conn), NOW) == {("cricket", "en"): ["ours", "poll"]}
    await engine.dispose()


def test_places_that_imply_the_answer():
    assert g.implied_answer("Which club did Vinicius face at Anfield in 2023?", "Liverpool", ["Arsenal", "Chelsea"])
    assert g.implied_answer("In which state did Mysore pak originate?", "Karnataka", ["Kerala", "Goa"])
    assert not g.implied_answer("Which final did Old Trafford host in 2003?", "Champions League Final", ["FA Cup Final"])
    assert not g.implied_answer(QUESTION, ANSWER, WRONG)
    fact = "Chamcham is an oval-shaped brownish variety of chomchom from Porabari in Tangail District of modern-day Bangladesh."
    raw = quiz_raw(prompt="Where did the brown variety of Chomchom come from?", answer="Porabari",
                   distractors=["Murshidabad", "Kolkata", "Nadia"])
    assert build(raw, category="indian-foods", subj=subject("Chomchom", fact))[1] == "off-category"


def test_womens_premier_league_is_cricket():
    card, _ = build(quiz_raw())
    card.prompt = card.prompt_en = "Which franchise did Gautam Gambhir coach in the Women's Premier League?"
    assert g.quality_issue(card, category="cricket", language="en", history=[]) != "non-cricket-in-cricket"


def test_opponent_in_a_whole_tournament_is_ambiguous():
    assert g.open_opponent("Which team did Brendon McCullum face in the 2012 ICC World Twenty20?")
    assert g.open_opponent("Against which team did Virat Kohli play in the 2016 Asia Cup?")
    assert not g.open_opponent("Which team did Babar Azam face in the 2017 Champions Trophy final?")
    assert not g.open_opponent("Which team did Shubman Gill face when he scored his first Test century?")
    assert not g.open_opponent(QUESTION)


def test_undated_club_membership_is_rejected():
    now = "She represents Railways in domestic cricket and Gujarat Giants in the Women's Premier League."
    assert g.article_facts(now, category="cricket") == []
    subj = subject("Renuka Singh", fact=now)
    raw = quiz_raw(prompt="Which team did Renuka Singh represent in the Women's Premier League?", answer="Gujarat Giants",
                   distractors=["Royal Challengers Bengaluru", "Delhi Capitals", "Mumbai Indians"])
    assert build(raw, subj=subj)[1] == "volatile-fact"
    assert g.open_membership("Which IPL side did Bhuvneshwar Kumar play for when it won the title?")
    assert g.open_membership("Which club did Thibaut Courtois win a La Liga title with?")
    assert not g.open_membership(QUESTION)
    assert not g.open_membership("Which IPL team did Faf du Plessis help win two titles?")
    assert not g.open_membership("Which team did Axar Patel face on his Test debut?")
    assert not g.open_membership("Which state team did Sanju Samson make his first-class debut for?")


def test_overlapping_compass_regions_are_not_distractors():
    assert g.overlapping_region("southern Siberia", "Eastern Siberia")
    assert g.overlapping_region("eastern Australia", "Southern Australia")
    assert not g.overlapping_region("eastern Australia", "New Zealand")
    assert not g.overlapping_region("Kerala", "Goa")


def test_debut_phrasings():
    for q in ("Which film gave Bobby Deol his first lead role?", "With which film did Farhan Akhtar start directing?",
              "In which film did Ajay Devgn begin his acting career?", "Which was Farhan Akhtar's first directorial venture?"):
        assert g._DEBUT.search(q), q
    assert not g._DEBUT.search(QUESTION)


def test_year_alone_does_not_single_out_an_opponent():
    fact = "The Indian cricket team recorded its first ever Test victory at the venue in a match against England in 1952."
    subj = subject("M. A. Chidambaram Stadium", fact)
    subj.description = "Cricket ground in Chennai, India"
    raw = quiz_raw(prompt="Which opponent faced India at M. A. Chidambaram Stadium in 1952?", answer="England",
                   distractors=["Pakistan", "New Zealand", "West Indies"])
    assert build(raw, subj=subj)[1] == "ambiguous-question"
    kept = {**raw, "prompt": "Which opponent did India beat for its first Test win at M. A. Chidambaram Stadium in 1952?"}
    assert build(kept, subj=subj)[1] is None
    assert g.undated_meeting("Which team did India beat in 1983?")
    assert g.undated_meeting("Who did India face in 1952?")
    for q in ("Which team did The Oval host against England in its first ODI in 1973?",
              "Which team faced Liverpool when Anfield's attendance record was set in 1952?",
              "Which opponent did Pedri score his first professional goal against?",
              "Which club did David Beckham play four seasons for after United?", QUESTION):
        assert not g.undated_meeting(q), q


def test_two_team_series_and_home_grounds_give_the_opponent_away():
    fact = "During the 2024 Border-Gavaskar Trophy series against India, Head scored 448 runs for Australia."
    raw = quiz_raw(prompt="Which team did Travis Head face in the 2024 Border-Gavaskar Trophy?", answer="India",
                   distractors=["England", "New Zealand", "Pakistan"])
    assert build(raw, subj=subject("Travis Head", fact))[1] == "trivial-question"
    assert g.implied_answer("Which team did Irfan Pathan face in Karachi during his 2006 Test hat-trick?", "Pakistan", ["England"])
    assert not g.implied_answer("Which team did India face in the 2003 World Cup final in Johannesburg?", "Australia", ["England"])


def test_recurring_events_need_their_qualifier():
    fact = "In 1974, she became the first Indian playback singer to perform at the Royal Albert Hall in London, England."
    raw = quiz_raw(prompt="Where did Lata Mangeshkar perform in 1974?", answer="London",
                   distractors=["New York", "Sydney", "Paris"])
    assert build(raw, category="bollywood", subj=subject("Lata Mangeshkar", fact))[1] == "ambiguous-question"
    assert g.recurring_event("Which film did Salman Khan star in in 2010?", "bollywood")
    assert g.recurring_event("Which show did Renuka Shahane co-present?", "tv-serials")
    assert g.recurring_event("Which song did Arijit Singh sing in 2014?", "bollywood")
    for q in ("Where did Lata Mangeshkar perform as the first Indian playback singer in 1974?",
              "Which song did Arijit Singh sing in 'Aashiqui 2'?", "Which first single did NewJeans release in 2022?",
              "Which film marked Sridevi's return to acting in 2012?"):
        assert not g.recurring_event(q, "bollywood"), q


def test_food_questions_and_repeated_answers():
    assert g.food_issue("What is Sarson ka saag called in Maithili?", "sariso saag") == "regional-name-question"
    assert g.food_issue("Which state's cuisine is Thepla especially typical of?", "Gujarati") == "answer-does-not-fit-question"
    assert g.food_issue("Which cuisine is Thepla typical of?", "Gujarati") is None
    assert g.food_issue("Which city did Locho originate in?", "Surat") is None
    assert g.same_answer("Gujarati", "Gujarat") and g.same_answer("Gujarati cuisine", "Gujarat")
    assert not g.same_answer("Surat", "Kerala")
    one, _ = build(quiz_raw())
    two, _ = build(quiz_raw())
    two.subject, two.concept, two.prompt = subject("Other Player"), "other", "Totally different wording here?"
    one.prompt_en, two.prompt_en = "Which state's cuisine is Thepla from?", "Which state did Handvo originate in?"
    one.labels_en[one.correct], two.labels_en[two.correct] = "Gujarati", "Gujarat"
    assert g._similar_in_batch(two, [one], strict=False) == "repeated-answer"


def test_same_prize_under_another_name_is_not_a_distractor():
    assert g.renamed_prize("Yashin Award", "Lev Yashin Trophy")
    assert not g.renamed_prize("Arjuna Award", "Dronacharya Award")
    assert not g.renamed_prize("Arjuna Award", "Khel Ratna Trophy")


def test_original_channel_of_a_show_is_allowed():
    fact = "Imlie is an Indian Hindi-language drama television series that aired on StarPlus from 2020 to 2024."
    assert g.channel_settled("Which channel first aired 'Imlie'?", fact, "tv-serials")
    assert not g.channel_settled("Which channel aired 'Imlie'?", fact, "tv-serials")
    assert not g.channel_settled("Which channel first aired 'Imlie'?", fact + " It later moved to Zee TV.", "tv-serials")
    assert not g.channel_settled("Which channel first aired 'Imlie'?", fact, "cricket")


def test_polls_with_a_bolted_on_subject_are_rejected():
    assert build({**POLL, "prompt": "Gautam Gambhir chat: what makes an opener iconic?"})[1] == "forced-subject-poll"
    assert build({**POLL, "prompt": "Whose story inspires you most, Gautam Gambhir or another player?"})[1] == "forced-subject-poll"
    peers = {**POLL, "prompt": "Whose story inspires you most, Gautam Gambhir's?",
             "options": ["Gautam Gambhir's story", "Sehwag's story", "Dravid's story"]}
    assert build(peers)[1] == "forced-subject-poll"
    assert build({**POLL, "options": ["Yes, it does", "No, it fails", "Sometimes"]})[1] == "yes-no-poll"
    assert build(POLL)[1] is None


def test_verifier_must_rule_out_other_answers():
    card, _ = build(quiz_raw())
    card.subject.text = f"{FACT} In 2008, Gambhir was also signed by Mumbai Indians for a charity match. The weather that summer was unusually warm."
    messages = g.verification_messages([card], "cricket", "en")
    item = json.loads(messages[1]["content"])["items"][0]
    assert item["elsewhereInArticle"] == ["In 2008, Gambhir was also signed by Mumbai Indians for a charity match."]
    good = verdict_for(messages)["results"][0]
    assert g.judge(card, good, "en") is None
    assert g.judge(card, {**good, "otherAnswer": "Mumbai Indians"}, "en").startswith("verifier-other-answer")
    assert g.judge(card, {k: v for k, v in good.items() if k != "otherAnswer"}, "en") == "verifier-otherAnswer"
    result, _ = run_pool(fake_model([quiz_raw()], [POLL], verify=lambda m: verdict_for(m, otherAnswer="Mumbai Indians")))
    assert [c.kind for c in result.cards] == ["poll"]


def test_small_wording_guards():
    assert g.language_issue("hi", "याया टूरé का खेल?", ["क"]) == "latin-in-hindi"
    assert not g._RECORD_Q.search("Which record label did Jay Park found?")
    assert g._RECORD_Q.search("Who holds the record?")
    assert g.split_sentences("It hosted the tournament.Prior to that it was smaller.") == [
        "It hosted the tournament.", "Prior to that it was smaller."]
    assert g._TRANSFER_Q.search("Which club did Toni Kroos join in 2014?")
    assert g._PLURAL_Q.search("What distinctive layers do some types of Paratha have?")


def test_bare_interactions_need_a_specific_deed():
    fact = ("On the eve of battle, when Arjuna hesitates to fight his relatives and teachers, "
            "Krishna delivers a discourse on duty and existence, later compiled as the Bhagavad Gita.")
    subj = subject("Kurukshetra War", fact)
    raw = quiz_raw(prompt="In the Mahabharata, who spoke to Arjuna before the Kurukshetra War?", answer="Krishna",
                   distractors=["Bhima", "Drona", "Yudhishthira"])
    assert build(raw, category="mythology", subj=subj)[1] == "ambiguous-question"
    kept = {**raw, "prompt": "Who delivered a discourse on duty to Arjuna before the Kurukshetra War?"}
    assert build(kept, category="mythology", subj=subj)[1] is None
    for q in ("With whom did Sage Durvasa have an encounter?", "Who met Hanuman in the Ramayana?",
              "Before the war, who advised Arjuna?", "Who did Sita speak to in Lanka?", "Who was Arjuna helped by?",
              "Which sage visited Dasharatha?"):
        assert g.open_interaction(q), q
    for q in ("Who told Dhritarashtra about the Kurukshetra War?", "In the Ramayana, whom did Jambavan help realise his potential?",
              "Who advised Arjuna when he hesitated to fight?", "Who helped Rama build the bridge to Lanka?",
              "In the Mahabharata, who was Arjuna's mother?", "Whom did Krishna serve as charioteer during the Kurukshetra War?"):
        assert not g.open_interaction(q), q
    card, _ = build(quiz_raw())
    assert "even when the intended answer is the famous one" in g.verification_messages([card], "cricket", "en")[0]["content"]


def test_self_answering_and_obscure_questions():
    assert g.food_issue("Which flour is used to make Makki ki roti?", "Corn meal") == "answer-hinted-in-question"
    assert g.food_issue("Which state is Makki ki roti associated with?", "Punjab") is None
    assert g.food_issue("On what cooking surface is Chapati cooked?", "Iron griddle") is None
    fact = "In 1777, Johann Christian Daniel von Schreber described the cheetah and gave it the scientific name Felis jubatus."
    raw = quiz_raw(prompt="What scientific name did Schreber give the cheetah?", answer="Felis jubatus",
                   distractors=["Panthera tigris", "Lynx lynx", "Canis lupus"])
    assert build(raw, category="general-knowledge", subj=subject("Cheetah", fact))[1] == "obscure-fact"
    one, _ = build(quiz_raw())
    two, _ = build(quiz_raw())
    two.subject, two.concept, two.prompt = subject("Other Group"), "other", "Totally different wording here?"
    one.prompt_en, two.prompt_en = "Which agency division formed Nmixx?", "Which company formed Babymonster?"
    two.labels_en[two.correct] = "YG Entertainment"
    assert g._similar_in_batch(two, [one]) == "too-many-agency-questions"
    one.prompt_en, two.prompt_en = "Who was Drona's father in the Mahabharata?", "Who was Mahishasura's father?"
    assert g._similar_in_batch(two, [one]) == "repeated-relationship-question"
    assert g._similar_in_batch(two, [one], strict=False) is None


def test_optional_methods_charts_and_garbled_kinship():
    assert g._PLURAL_Q.search("Which fragrant essence is sometimes used in Petha?")
    assert g.food_issue("Which cooking vessel can be used to prepare Seekh kebab?", "A tandoor") == "ambiguous-question"
    assert g.food_issue("Which vessel is Seekh kebab cooked in?", "tandoor",
                        "It is typically cooked on a mangal or barbecue, or in a tandoor.") == "ambiguous-question"
    assert g.food_issue("Which city did Peda originate in?", "Mathura", "Peda originated in Mathura and can be found widely.") is None
    assert g._VAGUE_Q.search("Which twin brother was Nakula in the Mahabharata?")
    assert not g._VAGUE_Q.search("Which brother was the twin of Nakula?")
    assert g._OPEN_ENDED_Q.search("Which tea brand featured in Apink's first television commercial?")
    fact = "Her self-titled English album (2009) became the first record by a K-pop artist to appear on the Billboard 200."
    raw = quiz_raw(prompt="Which chart did BoA's self-titled English album appear on?", answer="Billboard 200",
                   distractors=["Oricon Albums", "Gaon Album Chart", "Rolling Stone 100"])
    assert build(raw, category="kpop", subj=subject("BoA", fact))[1] == "ambiguous-question"
