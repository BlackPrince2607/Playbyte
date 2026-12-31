"""Mini-game generation counts each candidate once and names the real reason."""

import copy
import importlib.util
import json
import os
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from app.infrastructure.postgres.models import ContentItem, GenerationRun
from app.modules.content import game_inventory, game_replenish, verification
from app.modules.content import game_metrics as gm
from app.modules.content.game_replenish import gate_game_candidate, prepare_generated_item
from app.modules.content.grounded_plan import decode_metrics, encode_notes
from scripts.content_gen import game_generate
from scripts.content_gen import game_grounded as gg
from scripts.content_gen.refresh_report import ExecutionReport, summary

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "refresh_feed_content.py"
_spec = importlib.util.spec_from_file_location("refresh_feed_content_metrics", SCRIPT)
refresh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refresh)

LEAD = "Anil Kumble is an Indian former international cricketer and captain."
F1 = "In 1999 Kumble dismissed all ten batsmen in a Test innings against Pakistan in Delhi."
F2 = "He was inducted into the ICC Cricket Hall of Fame in 2015."
PAGE = f"{LEAD} {F1} {F2}"
URL = "https://en.wikipedia.org/wiki/Anil_Kumble"
SUBJECT = {"id": "S1", "title": "Anil Kumble", "name": "Anil Kumble", "hindi": "अनिल कुंबले", "about": "Indian cricketer",
           "url": URL, "proof": (LEAD, "Anil Kumble"), "facts": [F1, F2, LEAD]}
RAW = {"subject": "S1", "group": "bowl", "emoji": "🎳🔟", "difficulty": 0.3,
       "hints": [{"fact": "S1.1", "en": "Took all ten wickets in a 1999 Test innings"},
                 {"fact": "S1.2", "en": "Inducted into the ICC Hall of Fame in 2015"}]}
PASS = {"id": 0, "supported": True, "distinctive": True, "fair": True}


def ledger():
    return gm.GameMetrics(run_id="run-1", pack_id="cricketer", locale="en-IN", needed=2, refresh_id="gha-9-1")


def counts(**values):
    return {name: values.get(name, 0) for name in gm.COUNT_NAMES}


def assert_balanced(c):
    assert c["generated"] == sum(c[name] for name in gm.OUTCOMES)
    assert c["published"] + c["held"] <= c["validated"] <= c["generated"]


def model(items=(RAW,), verdicts=(PASS,), fail=()):
    failures = list(fail)

    def call(messages, **_):
        kind = "verification" if "You check clues" in messages[0]["content"] else "generation"
        if failures and failures[0][0] == kind:
            raise gg.g.ModelError(failures.pop(0)[1])
        return ({"results": list(verdicts)} if kind == "verification" else {"items": list(items)}), 100, 50
    return call


def generate(metrics, count=2, budget=None, loader=None, **kw):
    return gg.generate("cricketer", "en-IN", count, [], budget or gg.game_ledger({}), call=model(**kw),
                       loader=loader or (lambda *a: [SUBJECT]), sleep=lambda _s: None, metrics=metrics)


# ------------------------------------------------------------------ categories

@pytest.mark.parametrize(("reason", "category"), [
    ("source-unavailable", gm.SOURCE_UNAVAILABLE),
    ("pending_verification:source-unavailable", gm.SOURCE_UNAVAILABLE),
    ("sources-unavailable", gm.SOURCE_UNAVAILABLE),
    ("reference-pack-unavailable:missing file", gm.SOURCE_UNAVAILABLE),
    ("outdated-verification-rule", gm.OUTDATED_RULE),
    ("duplicate-answer", gm.DUPLICATE),
    ("semantic-duplicate", gm.DUPLICATE),
    ("duplicate id", gm.DUPLICATE),
    ("weak-hint", gm.QUALITY),
    ("meaningless-poll", gm.QUALITY),
    ("verifier-fair", gm.QUALITY),
    ("hint-not-in-evidence", gm.VERIFICATION),
    ("verifier-supported", gm.VERIFICATION),
    ("review_required:fabricated-evidence", gm.VERIFICATION),
    ("review_required:something-new", gm.VERIFICATION),
    ("invalid-group", gm.FORMAT),
    ("cricketer.x: difficulty out of range", gm.FORMAT),
    ("generation-budget-exhausted", gm.BUDGET),
    ("cost-limit", gm.BUDGET),
    ("model-failed: timeout", gm.MODEL),
    ("no-new-subjects", gm.SUPPLY),
    ("not-delivered", gm.PUBLICATION),
    ("publish-failed: boom", gm.PUBLICATION),
])
def test_reason_categories(reason, category):
    assert gm.classify_reason(reason) == category


def test_every_category_has_a_case():
    covered = {case[1] for case in test_reason_categories.pytestmark[0].args[1]}
    assert covered == set(gm.CATEGORIES)


def test_real_gate_reasons_are_classified():
    raw = prepare_generated_item("cricketer", "en-IN", {
        "answer": "Anil Kumble", "hints": ["Leg spinner", "Former captain"], "media": [{"kind": "emoji", "value": "🎳"}],
        "evidence": [{"source": URL, "excerpt": LEAD}]})
    _, reasons = gate_game_candidate(copy.deepcopy(raw), [], fetch=lambda _u: None)
    assert gm.classify_reason(gm.primary_reason(reasons)) == gm.SOURCE_UNAVAILABLE
    _, reasons = gate_game_candidate(copy.deepcopy(raw), [{**raw, "id": "cricketer.other"}], fetch=lambda _u: PAGE)
    assert gm.classify_reason(gm.primary_reason(reasons)) == gm.DUPLICATE
    _, reasons = gate_game_candidate(copy.deepcopy(raw), [], fetch=lambda _u: "An unrelated page about weather.")
    assert gm.classify_reason(gm.primary_reason(reasons)) == gm.VERIFICATION


# ------------------------------------------------------------------ ledger

def test_ledger_counts_each_candidate_once():
    m = ledger()
    m.start_batch()
    a, b, c, d = (m.add(x) for x in "abcd")
    a.validated = b.validated = True
    m.settle(a, "published")
    m.reject(a, "late", "duplicate-id")
    m.settle(b, "held", reasons=["pending_verification:source-unavailable"])
    m.reject(c, "gate", "weak-hint", "duplicate-answer")
    assert_balanced(m.counts())
    m.abandon("aborted: crash")
    data = m.to_dict()
    assert data["counts"] == counts(generated=4, validated=2, published=1, held=1, rejected=1, failed=1)
    assert data["rejectionReasons"] == {"weak-hint": 1, "duplicate-answer": 1}
    assert data["rejectionCategories"] == {gm.DUPLICATE: 1}
    assert data["rejections"][0]["reasons"] == ["weak-hint", "duplicate-answer"]
    assert (data["runId"], data["packId"], data["language"], data["locale"]) == ("run-1", "cricketer", "en", "en-IN")
    assert d.outcome == "failed"


def test_stored_metrics_fit_the_run_record():
    m = ledger()
    m.start_batch()
    for i in range(200):
        m.reject(m.add("x" * 100, f"id{i}"), "gate", f"reason-{i}-" + "y" * 100)
    notes = encode_notes("n" * 500, m.stored({"tokens": 5}))[:8000]
    stored = decode_metrics(notes)
    assert stored["counts"]["rejected"] == 200 and stored["detailsTruncated"] and stored["tokens"] == 5


def test_summary_ignores_repeated_jobs():
    m = ledger()
    m.start_batch()
    m.reject(m.add(), "gate", "weak-hint")
    total = gm.summarize([m.to_dict(), m.to_dict()])
    assert total["jobs"] == 1 and total["counts"]["rejected"] == 1 and total["byLanguage"]["en"]["generated"] == 1


# ------------------------------------------------------------------ generator

def test_generator_tracks_candidates():
    m = ledger()
    bad = {**RAW, "subject": "S9"}
    items, dropped = generate(m, items=[RAW, RAW, bad])
    assert len(items) == 1 and dropped == ["unknown-subject", "unknown-subject"]
    assert m.counts() == counts(generated=3, rejected=2, failed=1)
    assert m.to_dict()["rejectionReasons"] == {"duplicate-subject": 1, "unknown-subject": 1}
    assert m.open_candidates()[0].item_id == items[0]["id"]


def test_generator_records_verifier_rejection():
    m = ledger()
    generate(m, verdicts=[{**PASS, "fair": False}])
    assert m.to_dict()["rejectionCategories"] == {gm.QUALITY: 1}


def test_generator_counts_surplus():
    m = ledger()
    items, _ = generate(m, count=0)
    assert items == [] and m.counts() == counts(generated=1, validated=1, surplus=1)


def test_retried_model_call_does_not_double_count():
    m = ledger()
    generate(m, fail=[("generation", "provider-unreachable: reset"), ("verification", "timeout")])
    assert m.counts()["generated"] == 1 and m.retries == 2 and not m.errors


def test_failed_verification_call_marks_candidates_failed():
    m = ledger()
    items, dropped = generate(m, fail=[("verification", "provider-http-400: bad")])
    assert items == [] and dropped[0].startswith("model-failed")
    assert m.counts() == counts(generated=1, failed=1) and m.errors[0]["category"] == gm.MODEL


def test_job_level_errors_are_not_candidates():
    def down(*_a):
        raise gg.SourcesUnavailable

    m = ledger()
    generate(m, loader=down)
    assert m.counts() == counts() and m.errors == [{"reason": "sources-unavailable", "category": gm.SOURCE_UNAVAILABLE}]
    assert m.retries == 1
    m = ledger()
    generate(m, loader=lambda *a: [])
    assert m.errors[0]["category"] == gm.SUPPLY
    m = ledger()
    generate(m, budget=gg.game_ledger({"gameJobsPerRun": 0}))
    assert m.counts() == counts() and m.errors[0]["category"] == gm.BUDGET


def test_open_generator_reports_discarded_items(monkeypatch):
    monkeypatch.setattr(game_generate, "call_openai", lambda _m: {"items": [{"answer": "A"}, "junk", {"answer": "B"}]})
    batch = game_generate.generate_game_candidates("emoji_movie", "en-IN", 2, [])
    assert len(batch) == 1 and batch.malformed == 1 and batch.surplus == 1


# ------------------------------------------------------------------ replenishment loop

def movie(n, **extra):
    names = ["Alpha Quest", "Bravo Nights", "Charlie Rising", "Delta Harbor", "Echo Valley", "Foxtrot Garden"]
    hints = [["Space adventure", "Robots everywhere"], ["Jazz club drama", "Rainy city"],
             ["Mountain climb", "Underdog wins"], ["Smugglers at sea", "Lighthouse keeper"],
             ["Haunted farm", "Whispering woods"], ["Spy comedy", "Stolen roses"]]
    return prepare_generated_item("emoji_movie", "en-IN", {
        "answer": names[n], "hints": hints[n], "categories": ["movies"],
        "media": [{"kind": "emoji", "value": "🎬🎲🚀🎷🌋🦊"[n] * 2}], **extra})


class Api:
    def __init__(self, pack="emoji_movie", needed=2, batches=(2,)):
        self.job = {"runId": "run-7", "packId": pack, "locale": "en-IN", "needed": needed, "available": 5,
                    "batches": list(batches), "reason": "below-minimum"}
        self.items: list[dict] = []
        self.rejections, self.finished = [], []
        self.refuse, self.hold, self.hide = set(), set(), set()
        self.fail_write_after_store = self.fail_read_after_write = False
        self.finish_failures = 0
        self.writes = 0
        self.pipeline = "grounded-v2"

    def __call__(self, method, url, *, headers, body=None):
        parts = urlsplit(url)
        path = parts.path
        if path.endswith("/game-replenishment-plan"):
            return {"jobs": [self.job], "budget": {"pipeline": self.pipeline, "gameJobsPerRun": 2}}
        if path.startswith("/v1/content/packs/"):
            if self.writes and self.fail_read_after_write:
                raise RuntimeError(f"GET {url} timed out")
            locale = parse_qs(parts.query)["locale"][0]
            return {"items": [i for i in self.items if i["locale"] == locale]}
        if path.endswith("/rejections"):
            self.rejections.append(body)
            return {"ok": True}
        if path.endswith("/content/items"):
            assert body["reportOutcomes"] is True
            self.writes += 1
            rejected, outcomes = [], []
            for item in body["items"]:
                if item["answer"] in self.refuse:
                    rejected.append(f"{item['id']}: poor-language-quality")
                elif item["answer"] in self.hold:
                    outcomes.append({"id": item["id"], "status": "draft", "reason": "pending_verification:source-unavailable"})
                else:
                    outcomes.append({"id": item["id"], "status": "approved", "reason": None})
                    if item["answer"] not in self.hide:
                        self.items.append(item)
            if self.fail_write_after_store:
                raise RuntimeError(f"POST {url} timed out")
            return {"upserted": len(outcomes), "rejected": rejected, "outcomes": outcomes}
        if path.endswith("/finish"):
            self.finished.append(body)
            if self.finish_failures:
                self.finish_failures -= 1
                raise RuntimeError(f"POST {url} timed out")
            return {"status": body["status"]}
        raise AssertionError(path)


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr(refresh.time, "sleep", lambda _s: None)

    def go(api, batches=(), pipeline="grounded-v2"):
        queue = list(batches)

        def fake(*_a):
            value = queue.pop(0)
            if isinstance(value, Exception):
                raise value
            return copy.deepcopy(value)

        monkeypatch.setattr(refresh, "req", api)
        monkeypatch.setattr(game_generate, "generate_game_candidates", fake)
        outcome = refresh.RefreshOutcome()
        outcome.pipeline, outcome.refresh_id = pipeline, "gha-9-1"
        refresh.replenish_game_jobs(SimpleNamespace(dry_run=False), api_url="http://api", headers={}, outcome=outcome)
        for job in outcome.games:
            assert_balanced(job["counts"])
        return outcome

    return go


def test_grounded_job_records_separate_counts(run, monkeypatch):
    real = gg.generate
    monkeypatch.setattr(gg, "generate", partial(real, call=model(items=[RAW, {**RAW, "subject": "S9"}]),
                                                loader=lambda *a: [SUBJECT], sleep=lambda _s: None))
    monkeypatch.setattr(game_replenish, "gate_game_candidate", partial(gate_game_candidate, fetch=lambda _u: PAGE))
    api = Api("cricketer", needed=1, batches=(1,))
    outcome = run(api)
    assert outcome.errors == []
    body = api.finished[0]
    assert body["status"] == "published" and body["candidates"] == 2 and body["published"] == 1 and body["rejected"] == 1
    metrics = body["metrics"]
    assert metrics["counts"] == counts(generated=2, validated=1, published=1, rejected=1)
    assert metrics["runId"] == "run-7" and metrics["refreshId"] == "gha-9-1" and metrics["generator"] == "grounded"
    assert metrics["packId"] == "cricketer" and metrics["language"] == "en" and metrics["tokens"] == 300
    assert api.rejections[0]["generationBatchId"] == "run-7" and api.rejections[0]["reason"] == "unknown-subject"


def test_job_level_failure_records_zero_candidates(run, monkeypatch):
    monkeypatch.setattr(gg, "generate", partial(gg.generate, loader=lambda *a: [], sleep=lambda _s: None))
    api = Api("cricketer")
    outcome = run(api)
    body = api.finished[0]
    assert body["candidates"] == 0 and body["rejected"] == 0 and "error=no-new-subjects" in body["notes"]
    assert body["metrics"]["errors"] == [{"reason": "no-new-subjects", "category": gm.SUPPLY}]
    assert "no-new-subjects" in outcome.errors[0]


def test_publication_outcomes_are_attributed_per_item(run):
    api = Api(needed=6, batches=(6,))
    api.items.append({**movie(5), "id": "emoji_movie.existing"})
    api.refuse, api.hold, api.hide = {"Bravo Nights"}, {"Charlie Rising"}, {"Delta Harbor"}
    run(api, [[movie(i) for i in range(6)]])
    metrics = api.finished[0]["metrics"]
    assert metrics["counts"] == counts(generated=6, validated=5, published=2, rejected=3, held=1)
    by_label = {r["label"]: r for r in metrics["rejections"]}
    assert by_label["Bravo Nights"]["reasons"] == ["poor-language-quality"]
    assert by_label["Delta Harbor"]["reasons"] == ["not-delivered"]
    assert by_label["Foxtrot Garden"]["category"] == gm.DUPLICATE
    assert metrics["holds"][0]["category"] == gm.SOURCE_UNAVAILABLE
    assert {r["details"]["category"] for r in api.rejections} == {gm.QUALITY, gm.PUBLICATION, gm.DUPLICATE}


def test_multiple_batches_accumulate(run):
    api = Api(needed=3, batches=(2, 1))
    api.pipeline = "legacy"
    api.refuse = {"Bravo Nights"}
    run(api, [[movie(0), movie(1)], [movie(2)]], pipeline="legacy")
    metrics = api.finished[0]["metrics"]
    assert metrics["batches"] == 2 and metrics["counts"] == counts(generated=3, validated=3, published=2, rejected=1)


def test_later_batch_failure_keeps_earlier_counts(run):
    api = Api(needed=3, batches=(2, 1))
    api.pipeline = "legacy"
    run(api, [[movie(0), movie(1)], TimeoutError("model slow")], pipeline="legacy")
    body = api.finished[0]
    assert body["status"] == "failed" and body["modelCalls"] == 2
    assert body["metrics"]["counts"] == counts(generated=2, validated=2, published=2)
    assert body["metrics"]["batches"] == 2 and body["metrics"]["errors"][0]["category"] == gm.MODEL


def test_timed_out_write_counts_what_was_stored(run):
    api = Api()
    api.fail_write_after_store, api.hide = True, {"Bravo Nights"}
    outcome = run(api, [[movie(0), movie(1)]])
    body = api.finished[0]
    assert body["status"] == "failed" and body["published"] == 1
    assert body["metrics"]["counts"] == counts(generated=2, validated=2, published=1, failed=1)
    assert body["metrics"]["failures"][0]["category"] == gm.PUBLICATION and outcome.errors


def test_unreadable_pack_after_write_is_not_a_rejection(run):
    api = Api()
    api.fail_read_after_write = True
    run(api, [[movie(0), movie(1)]])
    body = api.finished[0]
    assert body["status"] == "failed" and body["metrics"]["counts"] == counts(generated=2, validated=2, failed=2)
    assert api.rejections == [] and body["metrics"]["errors"][0]["category"] == gm.PUBLICATION


def test_finish_retry_resends_identical_metrics(run):
    api = Api()
    api.finish_failures = 1
    outcome = run(api, [[movie(0), movie(1)]])
    assert outcome.errors == [] and len(api.finished) == 2 and api.finished[0] == api.finished[1]
    assert len(outcome.games) == 1


def test_mismatched_game_pipeline_generates_nothing(run):
    api = Api()
    outcome = run(api, [], pipeline="legacy")
    assert "expected legacy" in outcome.errors[0] and api.finished[0]["status"] == "failed" and api.writes == 0


def test_report_includes_game_runs(run, tmp_path):
    outcome = run(Api(), [[movie(0), movie(1)]])
    report = ExecutionReport(str(tmp_path / "r.json"), required="grounded-v2", scheduled=True, dry_run=False)
    report.games(outcome.games)
    report.finish(True)
    saved = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert saved["games"]["counts"]["published"] == 2 and saved["games"]["runs"][0]["runId"] == "run-7"
    assert "| run-7 | emoji_movie | en-IN | published |" in summary(saved)


# ------------------------------------------------------------------ inventory diagnosis

def stored_item(**changes):
    item = prepare_generated_item("cricketer", "en-IN", {
        "answer": "Anil Kumble", "hints": ["Leg spinner", "Former captain"], "media": [{"kind": "emoji", "value": "🎳"}],
        "evidence": [{"source": URL, "excerpt": LEAD}]})
    item["source"]["verification"] = {**verification.verify_game_item(item, fetch=lambda _u: PAGE).to_dict(), **changes}
    return item


def test_outdated_rule_is_not_reported_as_unavailable_source():
    item = stored_item(ruleVersion="maja-verification-2026-12-01")
    before = copy.deepcopy(item)
    assert not verification.game_item_deliverable(item)
    diagnosis = gm.diagnose_hidden_item(item)
    assert diagnosis == {"status": "verified", "reason": gm.OUTDATED_RULE, "category": gm.OUTDATED_RULE,
                         "storedRuleVersion": "maja-verification-2026-12-01",
                         "currentRuleVersion": verification.RULE_VERSION}
    assert item == before and not verification.game_item_deliverable(item)


@pytest.mark.parametrize(("changes", "reason", "category"), [
    ({"status": "pending_verification", "reason": "source-unavailable", "method": "submitted-evidence"},
     "source-unavailable", gm.SOURCE_UNAVAILABLE),
    ({"status": "review_required", "reason": "fabricated-evidence"}, "fabricated-evidence", gm.VERIFICATION),
    ({"status": "rejected", "reason": "contradicted-by-evidence"}, "contradicted-by-evidence", gm.VERIFICATION),
    ({"evidence": []}, "stored-verification-missing-evidence", gm.VERIFICATION),
    ({"method": "fact-or-fake"}, "stored-verification-method-unsupported:fact-or-fake", gm.VERIFICATION),
])
def test_hidden_items_report_their_stored_reason(changes, reason, category):
    item = stored_item(**changes)
    assert not verification.game_item_deliverable(item)
    diagnosis = gm.diagnose_hidden_item(item)
    assert (diagnosis["reason"], diagnosis["category"]) == (reason, category)


def test_hidden_item_without_record_or_with_quality_issue():
    item = stored_item()
    del item["source"]["verification"]
    assert gm.diagnose_hidden_item(item)["reason"] == "missing-stored-verification"
    broken = {**movie(0), "media": []}
    assert gm.diagnose_hidden_item(broken)["category"] == gm.FORMAT
    weak = {**movie(0), "locale": "hi-IN", "media": []}
    assert gm.diagnose_hidden_item(weak)["category"] == gm.QUALITY


def row(item):
    return ContentItem(id=item["id"], type=item["type"], schema_version=1, locale=item["locale"], categories=[],
                       tags=[], difficulty=0.5, popularity=0.5, answer=item["answer"], aliases=[], attributes={},
                       media=item["media"], facts=[], hints=item["hints"], source=item["source"], status="approved",
                       version=1)


class Session:
    def __init__(self, *results):
        self.results = list(results)

    async def scalars(self, _stmt):
        return self.results.pop(0)

    async def execute(self, _stmt):
        return []


async def test_inventory_report_exposes_diagnosis_and_metrics():
    m = ledger()
    m.start_batch()
    a = m.add("A", "a")
    a.validated = True
    m.settle(a, "published")
    m.reject(m.add("B"), "gate", "duplicate-answer")
    now = datetime.now(UTC)
    measured = GenerationRun(id=uuid4(), status="failed", started_at=now, candidates=2, published=1, rejected=1,
                             notes=encode_notes("boom", m.stored()), category="game:cricketer", language="en-IN")
    old = GenerationRun(id=uuid4(), status="published", started_at=now - timedelta(hours=1), candidates=4,
                        published=3, rejected=1, notes="published=3", category="game:cricketer", language="hi-IN")
    rejection = SimpleNamespace(category="game:cricketer", language="en-IN", reason="duplicate-answer", details=None)
    session = Session([row(stored_item(ruleVersion="old-rules"))], [measured, old], [rejection])
    report = await game_inventory.game_inventory_report(session)
    en, hi = (report["packs"]["cricketer"]["locales"][k] for k in ("en-IN", "hi-IN"))
    assert en["verificationFailures"] == {gm.OUTDATED_RULE: 1} and en["deliverable"] == 0
    assert report["hiddenByCategory"] == {gm.OUTDATED_RULE: 1}
    assert report["rejected"][0]["storedRuleVersion"] == "old-rules"
    assert en["lastGenerationRunId"] == str(measured.id) and en["validatedGenerated"] == 1 and en["heldGenerated"] == 0
    assert en["generationFailure"] == "boom" and en["rejectionCategories"] == {gm.DUPLICATE: 1}
    assert hi["candidatesGenerated"] == 4 and hi["validatedGenerated"] is None
    assert report["generation24h"]["jobs"] == 1 and report["generation24h"]["counts"]["generated"] == 2


async def test_finish_route_stores_measured_zero():
    from app.api.v1 import admin

    record = GenerationRun(id=uuid4(), status="running", candidates=8, category="game:cricketer")

    class S:
        async def get(self, *_a):
            return record

        async def flush(self):
            pass

    body = admin.GenerationRunIn(status="failed", candidates=0, notes="x", metrics=ledger().stored())
    await admin.finish_generation_run_route(record.id, body, session=S(), _=None)
    assert record.candidates == 0 and decode_metrics(record.notes)["runId"] == "run-1"


@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")
async def test_upsert_reports_held_items(monkeypatch):
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.modules.content.service import upsert_items
    from app.modules.content.validation import validate_item

    monkeypatch.setattr(verification, "_fetch", lambda *_a, **_k: None)

    async def no_prefetch(*_a):
        return None

    monkeypatch.setattr(verification, "prefetch_evidence", no_prefetch)
    url = os.environ["TEST_DATABASE_URL"].replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        await conn.execute(text("CREATE SCHEMA game_metrics_test"))
        await conn.execute(text("SET search_path TO game_metrics_test"))
        await conn.run_sync(lambda c: ContentItem.__table__.create(c))
        outcomes: list[dict] = []
        held, ok = validate_item(stored_item()), validate_item(movie(0))
        assert await upsert_items(AsyncSession(bind=conn), [held, ok], outcomes=outcomes) == 2
        assert outcomes == [{"id": held["id"], "status": "draft", "reason": "pending_verification:source-unavailable"},
                            {"id": ok["id"], "status": "approved", "reason": None}]
        await conn.rollback()
    await engine.dispose()
