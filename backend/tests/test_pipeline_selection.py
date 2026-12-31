"""The refresh script runs only the pipeline it was told to run, and says which one ran."""

import importlib.util
import io
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from app.common.errors import AppError
from app.modules.content.budget import DEFAULT_BUDGET, PIPELINE

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "refresh_feed_content.py"
CATALOGUE = "/v1/admin/content/generation-categories"
PLAN = "/v1/admin/content/generation-plan"


def load_script():
    spec = importlib.util.spec_from_file_location("refresh_feed_content_selection", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


refresh = load_script()
real_refresh = refresh.refresh


def catalogue(pipeline=PIPELINE, slugs=("maths",), **extra):
    return {"pipeline": pipeline, "categories": [{"id": f"id-{s}", "slug": s} for s in slugs], **extra}


class Response(io.BytesIO):
    status = 200


class Api:
    """Serves the admin API through urllib, so the script's real request handling runs."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict | None]] = []
        self.catalogues: list = [catalogue()]
        self.configured = PIPELINE
        self.schedule = True
        self.plan_pipeline = PIPELINE
        self.failures: dict[str, Exception | int] = {}
        self.created: list[dict] = []

    def paths(self):
        return [path for _, path, _ in self.calls]

    def plans(self):
        return [body for _, path, body in self.calls if path == PLAN]

    def __call__(self, request, timeout=None):
        path, method = urlsplit(request.full_url).path, request.get_method()
        body = json.loads(request.data) if request.data else None
        self.calls.append((method, path, body))
        reply = self.failures.get(path) or self.route(path, body)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, int):
            raise urllib.error.HTTPError(request.full_url, reply, "error", None, io.BytesIO(b'{"code":"x"}'))
        return Response(reply if isinstance(reply, bytes) else json.dumps(reply).encode())

    def route(self, path, body):
        if path == CATALOGUE:
            return self.catalogues.pop(0) if len(self.catalogues) > 1 else self.catalogues[0]
        if path == "/v1/admin/runtime-config":
            config = {"generation": {"scheduleEnabled": self.schedule, "scheduleCron": "0 */4 * * *"}}
            if self.configured:
                config["generationBudget"] = {**DEFAULT_BUDGET, "pipeline": self.configured}
            return {"config": config}
        if path.endswith("/requests/claim"):
            return {"available": True, "requests": [{"id": "q1", "kind": "refresh", "details": {}}]}
        if path.endswith("/moments/history"):
            return {"moments": []}
        if path.endswith("/pipeline-context"):
            return {"subjects": [], "images": [], "recoverable": [], "expired": []}
        if path == PLAN:
            job = {"runId": "r1", "category": "maths", "language": "en", "count": 2, "quizTarget": 2, "pollTarget": 0}
            return {"pipeline": self.plan_pipeline, "jobs": [job], "settings": DEFAULT_BUDGET, "unclaimedPools": []}
        if path.endswith("/finish"):
            return {"status": body["status"]}
        if path.endswith("/transition"):
            return {"id": path.split("/")[-2], "status": body["status"]}
        if path == "/v1/admin/moments":
            self.created.append(body)
            return {"id": f"m{len(self.created)}", "status": "draft",
                    "verification": {"status": "verified", "method": "deterministic", "evidence": [{}]}}
        raise AssertionError(f"Unexpected call {path}")


@pytest.fixture
def api(monkeypatch, tmp_path):
    fake = Api()
    fake.legacy_runs, fake.game_runs = [], []
    fake.report_path, fake.summary_path = tmp_path / "report.json", tmp_path / "summary.md"
    monkeypatch.setattr(refresh.urllib.request, "urlopen", fake)
    monkeypatch.setattr(refresh.time, "sleep", lambda _s: None)
    monkeypatch.setattr(refresh, "refresh", lambda *a, **k: fake.legacy_runs.append(k))
    monkeypatch.setattr(refresh, "refresh_games", lambda *a, **k: fake.game_runs.append(k["outcome"].pipeline))
    for name in ("REFRESH_PIPELINE", "REFRESH_WORKFLOW_CRON", "GITHUB_RUN_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(fake.summary_path))

    def run(*extra):
        monkeypatch.setattr("sys.argv", ["x", "--api-url", "http://api.test", "--admin-key", "k", "--no-images",
                                         "--report", str(fake.report_path), *extra])
        return refresh.main()

    fake.run = run
    fake.report = lambda: json.loads(fake.report_path.read_text(encoding="utf-8"))
    return fake


def assert_nothing_ran(api):
    report = api.report()
    assert api.legacy_runs == [] and api.game_runs == [] and api.plans() == [] and api.created == []
    assert all(method == "GET" for method, _, _ in api.calls)
    assert report["ok"] is False and report["pipeline"] is None
    assert report["pipelineSelection"]["executed"] is None and report["pipelineSelection"]["verified"] is False
    assert report["generationOutcome"] == "not-started" and report["problems"]
    assert report["execution"]["state"] == "finished"
    return report


def timeout():
    return TimeoutError("The read operation timed out")


def test_normal_run_executes_and_reports_the_required_pipeline(api, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    assert api.run("--scheduled") == 0
    report = api.report()
    assert report["pipeline"] == PIPELINE and report["ok"] and report["feedOk"]
    assert report["generationOutcome"] == "generated" and report["counts"]["newlyPublished"] == 2
    selection = report["pipelineSelection"]
    assert selection["required"] == selection["advertised"] == selection["configured"] == PIPELINE
    assert selection["selected"] == selection["executed"] == selection["planPipeline"] == PIPELINE
    assert selection["verified"] and selection["catalogueAttempts"] == 1
    assert report["execution"]["refreshId"] == "gha-123-1" and report["execution"]["trigger"] == "scheduled"
    assert api.plans() == [{"pipeline": PIPELINE, "trigger": "scheduled"}]
    assert all(card["pipeline"] == PIPELINE for card in api.created)
    assert api.legacy_runs == [] and api.game_runs == [PIPELINE]
    assert f"pipeline={PIPELINE}" in capsys.readouterr().out
    assert f"Pipeline executed: **{PIPELINE}**" in api.summary_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("failure", [timeout(), urllib.error.URLError(timeout())], ids=["read", "connect"])
def test_initial_timeout_never_runs_the_legacy_pipeline(api, failure):
    """The original defect: a first timeout was swallowed and the retry fed the legacy pipeline."""
    api.catalogues = [failure, catalogue(slugs=sorted(refresh.LIVE_CATEGORIES))]
    assert api.run() == 0
    assert api.legacy_runs == []
    assert [plan.get("pipeline") for plan in api.plans()] == [PIPELINE]
    selection = api.report()["pipelineSelection"]
    assert selection["executed"] == PIPELINE and selection["catalogueAttempts"] == 2
    assert "timed out" in selection["catalogueErrors"][0]


def test_initial_timeout_followed_by_legacy_catalogue_fails(api):
    api.catalogues = [timeout(), catalogue("legacy", sorted(refresh.LIVE_CATEGORIES))]
    api.configured = "legacy"
    assert api.run() == 1
    assert "advertises legacy" in assert_nothing_ran(api)["pipelineSelection"]["error"]


@pytest.mark.parametrize("failure", [503, ConnectionResetError("reset"), b'{"categories": ['],
                         ids=["503", "reset", "truncated-json"])
def test_transient_failure_then_success(api, failure):
    api.catalogues = [failure, catalogue()]
    assert api.run() == 0
    assert api.report()["pipeline"] == PIPELINE and api.legacy_runs == []


@pytest.mark.parametrize(("failure", "calls"), [(timeout(), 2), (503, 3), (401, 1), (404, 1)],
                         ids=["timeout", "503", "401", "404"])
def test_repeated_failure_stops_the_run(api, capsys, failure, calls):
    api.catalogues = [failure]
    assert api.run() == 1
    report = assert_nothing_ran(api)
    assert api.paths().count(CATALOGUE) == calls
    assert "Could not load the generation catalogue" in report["pipelineSelection"]["error"]
    out = capsys.readouterr().out
    assert "FAIL refresh: Generation pipeline selection failed" in out and "pipeline=none" in out
    assert "Pipeline executed: **none**" in api.summary_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("payload", [
    {},
    [],
    {"pipeline": PIPELINE},
    {"pipeline": PIPELINE, "categories": []},
    {"categories": [{"id": "1", "slug": "maths"}]},
    catalogue(pipeline=""),
    {"pipeline": PIPELINE, "categories": [{"id": "1", "slug": "maths"}, {"slug": "cricket"}]},
    {"pipeline": PIPELINE, "categories": [{"id": "1", "slug": "maths"}, "cricket"]},
    catalogue(slugs=("maths", "maths")),
    catalogue(categoryCount=14),
], ids=["empty", "list", "no-categories", "no-rows", "no-pipeline", "blank-pipeline", "row-without-id",
        "bad-row", "duplicate", "short-list"])
def test_partial_catalogue_is_rejected(api, payload):
    api.catalogues = [json.dumps(payload).encode()]
    assert api.run() == 1
    assert assert_nothing_ran(api)["pipelineSelection"]["catalogueAttempts"] == 2


def test_catalogue_missing_a_requested_category_is_rejected(api):
    assert api.run("--pools", "cricket:en") == 1
    assert "cricket" in assert_nothing_ran(api)["pipelineSelection"]["error"]


@pytest.mark.parametrize(("advertised", "configured", "message"), [
    ("legacy", "legacy", "unavailable"),
    ("grounded-v9", PIPELINE, "unknown generation pipeline"),
    (PIPELINE, "legacy", "does not match runtime config"),
    (PIPELINE, None, "does not match runtime config"),
])
def test_unavailable_pipeline_fails_before_any_work(api, advertised, configured, message):
    api.catalogues, api.configured = [catalogue(advertised)], configured
    assert api.run() == 1
    assert message in assert_nothing_ran(api)["pipelineSelection"]["error"]


def test_unknown_required_pipeline_and_unreadable_config(api):
    assert api.run("--pipeline", "auto") == 1
    assert_nothing_ran(api)
    api.failures["/v1/admin/runtime-config"] = timeout()
    assert api.run() == 1
    assert "Could not verify" in assert_nothing_ran(api)["pipelineSelection"]["error"]


def test_pipeline_code_that_cannot_load_fails(api, monkeypatch):
    import sys

    import scripts.content_gen as package

    monkeypatch.delattr(package, "grounded_run", raising=False)
    monkeypatch.setitem(sys.modules, "scripts.content_gen.grounded_run", None)
    assert api.run() == 1
    assert "cannot be loaded" in assert_nothing_ran(api)["pipelineSelection"]["error"]


@pytest.mark.parametrize("broken", ["context", "plan"])
def test_pipeline_that_cannot_start_fails_without_fallback(api, broken):
    if broken == "context":
        api.failures["/v1/admin/content/pipeline-context"] = 404
    else:
        api.plan_pipeline = None
    assert api.run() == 1
    report = api.report()
    assert api.legacy_runs == [] and api.game_runs == [] and api.created == []
    assert all(plan.get("pipeline") == PIPELINE for plan in api.plans())
    assert not report["ok"] and report["generationOutcome"] == "failed" and report["problems"]
    assert report["games"]["skipped"]


def test_legacy_runs_only_when_requested_and_confirmed(api):
    api.catalogues, api.configured = [catalogue("legacy", sorted(refresh.LIVE_CATEGORIES))], "legacy"
    assert api.run("--pipeline", "legacy") == 0
    assert len(api.legacy_runs) == 1 and api.game_runs == ["legacy"]
    assert api.report()["pipeline"] == "legacy" and api.report()["generationOutcome"] == "idle"


def test_legacy_entry_points_refuse_unselected_runs():
    module = load_script()
    outcome = module.RefreshOutcome()
    with pytest.raises(module.PipelineError):
        module.refresh(SimpleNamespace(), api_url="http://api.test", headers={}, outcome=outcome)
    with pytest.raises(module.PipelineError):
        module.replenish_game_jobs(SimpleNamespace(dry_run=False), api_url="http://api.test", headers={}, outcome=outcome)


def test_disabled_schedule_is_reported(api):
    api.schedule = False
    assert api.run("--scheduled") == 1
    assert api.report()["generationOutcome"] == "disabled" and CATALOGUE not in api.paths()


@pytest.mark.parametrize("payload", [
    b"{}",
    b"[]",
    b'{"config": {}}',
    b'{"config": "broken"}',
    b'{"config": {"generation": ["on"]}}',
    b'{"config": {"generation": {"scheduleEnabled": "false"}}}',
    b'{"meta": {"tablesAvailable": false}, "config": {"generation": {"scheduleEnabled": false}}}',
], ids=["empty", "list", "no-generation", "bad-config", "bad-generation", "not-boolean", "defaults-only"])
def test_unusable_runtime_config_is_a_failure_not_a_disabled_schedule(api, payload):
    api.failures["/v1/admin/runtime-config"] = payload
    assert api.run("--scheduled") == 1
    assert "Runtime config" in assert_nothing_ran(api)["problems"][0]


@pytest.mark.parametrize(("plan", "reason"), [
    ({"scheduleDisabled": True}, "scheduled generation is disabled"),
    ({"settings": {**DEFAULT_BUDGET, "pipeline": "legacy"}}, "settings name pipeline"),
], ids=["schedule-off", "settings-mismatch"])
def test_refused_plan_also_stops_mini_game_generation(api, plan, reason):
    api.failures[PLAN] = {"pipeline": PIPELINE, "jobs": [], "settings": DEFAULT_BUDGET, "unclaimedPools": [], **plan}
    assert api.run("--scheduled") == 1
    report = api.report()
    assert api.game_runs == [] and api.created == []
    assert report["generationOutcome"] == "failed" and reason in report["games"]["skipped"]


@pytest.mark.parametrize(("flag", "games"), [("generationDisabled", ["legacy"]), ("scheduleDisabled", [])])
def test_refused_legacy_plan_is_not_an_idle_success(api, monkeypatch, flag, games):
    from scripts.content_gen import news_trends

    monkeypatch.setattr(refresh, "refresh", real_refresh)
    monkeypatch.setattr(refresh, "ingest_topics", lambda **_k: None)
    monkeypatch.setattr(news_trends, "refresh_live_trends", lambda: {})
    api.catalogues, api.configured = [catalogue("legacy", sorted(refresh.LIVE_CATEGORIES))], "legacy"
    api.failures[PLAN] = {"jobs": [], flag: True}
    assert api.run("--scheduled", "--pipeline", "legacy") == 1
    report = api.report()
    assert report["generationOutcome"] == "failed" and "disabled by runtime config" in report["problems"][0]
    assert api.game_runs == games


def test_game_failure_keeps_feed_outcome_separate(api, monkeypatch):
    monkeypatch.setattr(refresh, "refresh_games", lambda *a, **k: k["outcome"].errors.append("games broke"))
    assert api.run() == 1
    report = api.report()
    assert not report["ok"] and report["feedOk"] and report["generationOutcome"] == "generated"
    assert "games broke" in report["problems"]


def test_workflow_pins_the_pipeline():
    workflow = (ROOT / ".github" / "workflows" / "refresh-feed-content.yml").read_text(encoding="utf-8")
    assert f"REFRESH_PIPELINE: {PIPELINE}" in workflow


@pytest.mark.parametrize(("active", "requested"), [(PIPELINE, None), ("legacy", PIPELINE)])
async def test_api_refuses_plans_for_an_inactive_pipeline(monkeypatch, active, requested):
    from app.api.v1 import admin
    from app.modules.runtime_config import store

    async def config(_session=None, **_k):
        return {"generationBudget": {"pipeline": active}}

    monkeypatch.setattr(store, "refresh_runtime_config", config)
    with pytest.raises(AppError) as caught:
        await admin.post_generation_plan(admin.GenerationPlanIn(pipeline=requested), session=None, _=None)
    assert caught.value.code == "pipeline_mismatch" and caught.value.status_code == 409
