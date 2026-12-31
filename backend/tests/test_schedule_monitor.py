"""Monitoring of scheduled refreshes: delays, gaps, failures and duplicate alerts."""

import importlib.util
import io
import json
import re
import threading
import urllib.error
import zipfile
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from app.modules.content import schedule_monitor as sm
from scripts.content_gen.refresh_report import ExecutionReport

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("monitor_feed_refresh", ROOT / "scripts" / "monitor_feed_refresh.py")
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)

T0 = datetime(2026, 12, 20, tzinfo=UTC)


def h(hours):
    return T0 + timedelta(hours=hours)


def report(outcome="generated", published=None, pipeline="grounded-v2", problems=()):
    published = (4 if outcome == "generated" else 0) if published is None else published
    return {"pipeline": pipeline, "generationOutcome": outcome, "counts": {"newlyPublished": published},
            "execution": {"state": "finished"}, "problems": list(problems)}


def run(hours, outcome="generated", *, trigger="scheduled", conclusion=None, status="completed", rep="default"):
    if rep == "default":
        rep = report(outcome, problems=["boom"] if outcome == "failed" else ())
    conclusion = conclusion or ("success" if outcome in {"generated", "idle"} else "failure")
    return sm.Execution(id=f"r{hours}", trigger=trigger, created_at=h(hours), started_at=h(hours),
                        finished_at=h(hours + 0.5) if status == "completed" else None, workflow_status=status,
                        conclusion=conclusion if status == "completed" else None, url=f"https://gh/r{hours}", report=rep)


def series(count=12, every=4, delay=0.25, start=0):
    return [run(start + i * every + delay) for i in range(count)]


def codes(result):
    return [a["code"] for a in result["alerts"]]


def test_cron_parsing():
    assert sm.daily_slots("0 */4 * * *") == [0, 240, 480, 720, 960, 1200]
    assert sm.daily_slots("15 1,3-5 * * *") == [75, 195, 255, 315]
    assert sm.slot_before("0 */4 * * *", h(5)) == h(4)
    assert sm.slot_after("0 */4 * * *", h(22)) == h(24)
    for bad in ("0 0 1 * *", "nonsense", "61 * * * *", "*/0 * * * *"):
        with pytest.raises(ValueError):
            sm.daily_slots(bad)


def test_healthy_schedule_reports_every_field():
    result = sm.evaluate([*series(), run(45, trigger="manual")], now=h(46), enabled_since=h(-1))
    assert result["status"] == "healthy" and result["alerts"] == []
    assert result["schedule"]["cron"] == "0 */4 * * *"
    assert result["schedule"]["nextExpectedAt"] == "2026-12-22T00:00:00Z"
    assert result["schedule"]["expectedRuns"] == result["schedule"]["observedRuns"] == 12
    assert result["lastSuccessfulScheduled"]["id"] == "r44.25"
    assert result["lastScheduledAttempt"]["id"] == "r44.25"
    assert result["lastAttempt"]["trigger"] == "manual" and result["lastAttempt"]["delayMinutes"] is None
    assert result["delay"]["latestMinutes"] == result["delay"]["maxMinutes"] == 15
    assert result["missedIntervals"] == [] and result["consecutiveFailures"] == 0 and result["incompleteRuns"] == []


def test_ordinary_github_delay_does_not_alert():
    result = sm.evaluate(series(), now=h(51))
    assert result["status"] == "delayed" and result["alerts"] == []
    assert result["awaitingIntervals"] == ["2026-12-22T00:00:00Z"] and result["missedIntervals"] == []


def test_historically_sparse_schedule_tolerates_long_gaps():
    runs = series(10, every=8, delay=3)
    last = 9 * 8 + 3
    result = sm.evaluate(runs, now=h(last + 16))
    assert result["alerts"] == [] and result["missedIntervals"]
    assert result["delay"]["usualGapMinutes"] == 480 and result["delay"]["alertAfterMinutes"] == 1200
    late = sm.evaluate(runs, now=h(last + 21))
    assert codes(late) == ["missed-runs"] and late["status"] == "failing"
    assert "githubstatus.com" in late["alerts"][0]["action"]


def test_silence_limit_is_bounded():
    assert sm.silence_limit(series(10, every=30), sm.Policy())[0] == timedelta(hours=24)
    assert sm.silence_limit(series(3), sm.Policy()) == (timedelta(hours=12), None)


def test_missed_runs_alert_once_and_resolve():
    runs = series()
    first = sm.evaluate(runs, now=h(61))
    assert codes(first) == ["missed-runs"] and len(first["missedIntervals"]) == 3
    one = sm.dedupe(first["alerts"], {}, h(60))
    two = sm.dedupe(sm.evaluate(runs, now=h(66))["alerts"], one["state"], h(66))
    assert len(one["new"]) == 1 and two["new"] == [] and len(two["ongoing"]) == 1
    three = sm.dedupe(sm.evaluate([*runs, run(68.1)], now=h(69))["alerts"], two["state"], h(69))
    assert three["resolved"] == ["missed-runs:r44.25"] and three["state"] == {}
    again = sm.dedupe(sm.evaluate([*runs, run(68.1)], now=h(90))["alerts"], one["state"], h(90))
    assert len(again["new"]) == 1


def test_no_runs_after_enabling():
    assert sm.evaluate([], now=h(6), enabled_since=h(0))["alerts"] == []
    assert codes(sm.evaluate([], now=h(13), enabled_since=h(0))) == ["missed-runs"]
    assert codes(sm.evaluate([], now=h(13))) == ["no-runs"]


def test_disabled_schedule_and_disabled_workflow():
    off = sm.evaluate(series(), now=h(200), enabled=False)
    assert off["status"] == "disabled" and off["alerts"] == [] and off["missedIntervals"] == []
    assert codes(sm.evaluate(series(), now=h(46), workflow_state="disabled_inactivity")) == ["workflow-disabled"]


def test_consecutive_failures():
    one = sm.evaluate([*series(), run(48.2, "failed")], now=h(50))
    assert one["consecutiveFailures"] == 1 and one["alerts"] == [] and one["status"] == "degraded"
    runs = [*series(), run(48.2, "failed"), run(52.2, "failed")]
    two = sm.evaluate(runs, now=h(54))
    assert two["consecutiveFailures"] == 2 and codes(two) == ["consecutive-failures"]
    assert "boom" in two["alerts"][0]["message"]
    assert two["lastSuccessfulScheduled"]["id"] == "r44.25"
    state = sm.dedupe(two["alerts"], {}, h(54))["state"]
    three = sm.evaluate([*runs, run(56.2, "failed")], now=h(58))
    assert sm.dedupe(three["alerts"], state, h(58))["new"] == []
    # The start of a long streak can scroll out of history without a second alert.
    shifted = sm.evaluate([run(52.2, "failed"), run(56.2, "failed")], now=h(58))
    assert sm.dedupe(shifted["alerts"], state, h(58))["new"] == []
    fresh = sm.evaluate([*runs, run(56.2), run(60.2, "failed"), run(64.2, "failed")], now=h(66))
    assert len(sm.dedupe(fresh["alerts"], state, h(66), fresh["lastSuccessfulScheduled"]["startedAt"])["new"]) == 1


def test_green_workflow_is_not_proof_of_generation():
    silent = run(48.2, conclusion="success", rep=None)
    result = sm.evaluate([*series(), silent], now=h(50))
    assert result["lastScheduledAttempt"]["outcome"] == "unreported"
    assert result["lastSuccessfulScheduled"]["id"] == "r44.25" and codes(result) == ["unreported-success"]
    lying = run(48.2, "failed", conclusion="success")
    assert sm.evaluate([*series(), lying], now=h(50))["consecutiveFailures"] == 1
    unknown = run(48.2, conclusion="success", rep=None)
    unknown.report_known = False
    assert sm.classify(unknown, h(50), sm.Policy()) == "unknown"


def test_workflow_failure_after_generation_is_only_a_warning():
    result = sm.evaluate([*series(), run(48.2, conclusion="failure", rep=report(problems=["Game replenishment: x"]))],
                         now=h(50))
    assert codes(result) == ["workflow-failed-after-generation"] and result["status"] == "degraded"
    assert result["lastSuccessfulScheduled"]["id"] == "r48.2"


@pytest.mark.parametrize("broken", [
    run(48, status="in_progress", rep=None),
    run(48, conclusion="cancelled", rep=None),
    run(48, conclusion="timed_out", rep=None),
    run(48, conclusion="failure", rep={"generationOutcome": "", "execution": {"state": "running"}}),
])
def test_runs_that_start_but_do_not_complete(broken):
    result = sm.evaluate([*series(), broken], now=h(50))
    assert [r["id"] for r in result["incompleteRuns"]] == ["r48"] and codes(result) == ["run-incomplete"]
    assert codes(sm.evaluate([*series(), broken, run(52.1)], now=h(53))) == []


def test_running_job_is_not_judged():
    result = sm.evaluate([*series(), run(48, status="in_progress", rep=None)], now=h(48.5))
    assert result["alerts"] == [] and result["lastScheduledAttempt"]["outcome"] == "running"


def test_other_alerts():
    assert codes(sm.evaluate([*series(), run(48.2, rep=report(pipeline="legacy"))], now=h(50))) == ["unexpected-pipeline"]
    assert codes(sm.evaluate([*series(), run(62, "failed")], now=h(63))) == ["stale-success"]
    idle = [run(i * 4 + 0.2, "idle") for i in range(20)]
    assert codes(sm.evaluate(idle, now=h(78))) == ["no-new-content"]
    assert codes(sm.evaluate([*idle, run(70, trigger="manual")], now=h(78))) == []


def test_runs_before_enabling_are_ignored():
    old = [run(i * 4 + 0.2, "failed") for i in range(10)]
    result = sm.evaluate([*old, run(40.2, "disabled"), run(44.2)], now=h(46), enabled_since=h(39))
    assert result["consecutiveFailures"] == 0 and result["alerts"] == []


def test_enabled_since_from_history():
    def rev(n, on, **flags):
        return {"revision": n, "createdAt": h(n).isoformat(),
                "payload": {"generation": {"scheduleEnabled": on}, "flags": flags}}

    assert sm.enabled_since([rev(7, True), rev(6, True), rev(5, False), rev(4, True)]) == h(6)
    assert sm.enabled_since([rev(7, True), rev(6, True, generationEnabled=False)]) == h(7)
    assert sm.enabled_since([rev(7, False)]) is None
    assert sm.enabled_since([rev(n, True) for n in range(1, 21)]) is None


@pytest.mark.parametrize(("legacy", "outcome"), [
    ({"ok": True, "counts": {"newlyPublished": 3}}, "generated"),
    ({"ok": True, "counts": {"newlyPublished": 0}}, "idle"),
    ({"ok": False, "counts": {"newlyPublished": 3}}, "partial"),
    ({"ok": False}, "failed"),
    ({"ok": True, "dryRun": True}, "dry-run"),
])
def test_older_reports(legacy, outcome):
    assert sm.classify(run(0, rep=legacy), h(1), sm.Policy()) == outcome


def test_reads_real_execution_reports(tmp_path):
    path = tmp_path / "r.json"
    execution = ExecutionReport(str(path), required="grounded-v2", scheduled=True, dry_run=False)
    execution.save()
    assert sm.classify(run(0, rep=json.loads(path.read_text())), h(1), sm.Policy()) == "incomplete"
    execution.finish(False, ["Generation pipeline selection failed"])
    assert sm.classify(run(0, rep=json.loads(path.read_text())), h(1), sm.Policy()) == "not-started"
    execution = ExecutionReport(str(path), required="grounded-v2", scheduled=True, dry_run=False)
    execution.executed("grounded-v2")
    execution.merge({"ok": True, "counts": {"newlyPublished": 5}})
    execution.finish(False, ["Game replenishment: x"])
    compact = monitor._compact(json.loads(path.read_text()))
    assert sm.classify(run(0, rep=compact), h(1), sm.Policy()) == "generated"
    assert compact["pipeline"] == "grounded-v2" and compact["problems"] == ["Game replenishment: x"]


# ------------------------------------------------------------------ command line

class FakeGitHub:
    def __init__(self, runs):
        self.history, self.reports, self.monitor_runs, self.downloads = [], {}, [], 0
        self.state = "active"
        for index, (hours, outcome) in enumerate(runs):
            self.add(index + 1, hours, outcome)

    def add(self, rid, hours, outcome, event="schedule"):
        stamp = h(hours).isoformat()
        self.history.insert(0, {"id": rid, "event": event, "created_at": stamp, "run_started_at": stamp,
                                "updated_at": stamp, "status": "completed", "html_url": f"https://gh/{rid}",
                                "conclusion": "success" if outcome == "generated" else "failure"})
        self.reports[(rid, "refresh-report")] = report(outcome, problems=["boom"] if outcome == "failed" else ())

    def json(self, path):
        return {"state": self.state}

    def runs(self, workflow, query=""):
        if workflow == monitor.MONITOR_WORKFLOW:
            if not self.monitor_runs:
                raise urllib.error.HTTPError("u", 404, "missing", {}, None)
            return self.monitor_runs
        return [r for r in self.history if f"event={r['event']}" in query]

    def artifact(self, run_id, name):
        self.downloads += name == "refresh-report"
        return self.reports.get((run_id, name))

    def remember(self, path):
        rid = 1000 + len(self.monitor_runs)
        self.monitor_runs.insert(0, {"id": rid, "conclusion": "success"})
        self.reports[(rid, monitor.STATE_ARTIFACT)] = json.loads(path.read_text())
        path.unlink()


@pytest.fixture
def cli(tmp_path, monkeypatch):
    for name in ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY", "GITHUB_RUN_ID", "MAJA_API_URL", "MAJA_ADMIN_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(monitor, "RETRY_SECONDS", 0)
    state, out = tmp_path / "state.json", tmp_path / "out.json"

    def call(gh, hours, *flags):
        code = monitor.main(["--state", str(state), "--output", str(out), *flags], gh=gh, now=h(hours))
        gh.remember(state)
        return code, json.loads(out.read_text())

    return call


def failing():
    return FakeGitHub([(0.2, "generated"), (4.2, "failed"), (8.2, "failed")])


def test_cli_is_silent_by_default_and_notifies_once(cli):
    gh = failing()
    code, result = cli(gh, 10, "--assume-enabled")
    assert code == 0 and result["notifications"] == "disabled" and codes(result) == ["consecutive-failures"]
    assert gh.downloads == 3
    assert cli(gh, 11, "--assume-enabled", "--notify")[0] == 1
    code, result = cli(gh, 12, "--assume-enabled", "--notify")
    assert code == 0 and len(result["changes"]["ongoing"]) == 1 and gh.downloads == 3
    gh.add(4, 12.2, "generated")
    code, result = cli(gh, 13, "--assume-enabled", "--notify")
    assert code == 0 and result["changes"]["resolved"] == ["consecutive-failures:2"]


def test_cli_writes_summary_and_annotations(cli, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    cli(failing(), 10, "--assume-enabled", "--notify")
    assert "## Feed refresh schedule: failing" in (tmp_path / "summary.md").read_text()
    assert "::error title=Feed refresh consecutive-failures::" in capsys.readouterr().out


def test_monitor_failure_is_distinct_from_an_alert(cli, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    gh = failing()
    state = tmp_path / "kept.json"
    argv = ["--state", str(state), "--assume-enabled", "--notify"]
    assert monitor.cli(argv, gh=gh, now=h(10)) == 1
    state.unlink()

    def down(*_a):
        raise urllib.error.HTTPError("u", 502, "Bad Gateway", {}, None)

    monkeypatch.setattr(gh, "json", down)
    assert monitor.cli(argv, gh=gh, now=h(11)) == monitor.MONITOR_ERROR == 3
    assert not state.exists()
    assert "## Feed refresh monitor error" in (tmp_path / "summary.md").read_text()
    assert "::error title=Monitor error (not a refresh alert)::HTTPError" in capsys.readouterr().out


def fake_api(monkeypatch, enabled=True, cron="0 */4 * * *", meta=None):
    calls = []
    config = {"generation": {"scheduleEnabled": enabled, "scheduleCron": cron}, "flags": {"generationEnabled": True},
              "generationBudget": {"pipeline": "grounded-v2"}}

    def get(url, headers, **_):
        calls.append((url, headers["X-Admin-Key"]))
        if url.endswith("/history"):
            return json.dumps({"revisions": [{"revision": 7, "payload": config, "createdAt": h(0).isoformat()}]})
        return json.dumps({"meta": meta or {"tablesAvailable": True}, "config": config})

    monkeypatch.setenv("MAJA_API_URL", "https://api.test/")
    monkeypatch.setenv("MAJA_ADMIN_KEY", "k")
    monkeypatch.setattr(monitor, "_get", get)
    return calls


def test_cli_respects_runtime_config(cli, monkeypatch):
    calls = fake_api(monkeypatch, enabled=False)
    code, result = cli(failing(), 10, "--notify")
    assert code == 0 and result["status"] == "disabled"
    assert calls == [("https://api.test/v1/admin/runtime-config", "k")]
    fake_api(monkeypatch, cron="0 */6 * * *")
    _, result = cli(FakeGitHub([(0.2, "generated")]), 2)
    assert result["schedule"]["enabledSince"] == "2026-12-20T00:00:00Z" and codes(result) == ["cron-mismatch"]


def test_cli_reports_unreachable_api_and_keeps_last_setting(cli, monkeypatch):
    gh = FakeGitHub([(0.2, "generated")])
    fake_api(monkeypatch)
    cli(gh, 2)
    attempts = []

    def down(url, headers, **_):
        attempts.append(url)
        raise TimeoutError("timed out")

    monkeypatch.setattr(monitor, "_get", down)
    code, result = cli(gh, 3, "--notify")
    assert code == 1 and len(attempts) == 2 and codes(result) == ["runtime-config-unavailable"]
    assert result["schedule"]["enabledSince"] == "2026-12-20T00:00:00Z"
    fake_api(monkeypatch, enabled=False, meta={"tablesAvailable": False})
    assert codes(cli(gh, 3.5)[1]) == ["runtime-config-unavailable"]


def test_artifact_download_does_not_forward_token():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("refresh-report.json", json.dumps(report()))
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, body):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            seen[self.path.split("?")[0]] = self.headers.get("Authorization")
            if self.path.endswith("/zip"):
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/blob")
                self.end_headers()
            elif self.path == "/blob":
                self.reply(buffer.getvalue())
            elif "/runs/2/" in self.path:
                self.reply(b'{"artifacts": [{"id": 9, "expired": true}]}')
            else:
                self.reply(b'{"artifacts": [{"id": 9, "expired": false}]}')

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        gh = monitor.GitHub("o/r", "secret", f"http://127.0.0.1:{server.server_port}")
        assert gh.artifact(1, "refresh-report") == report()
        assert gh.artifact(2, "refresh-report") is None
    finally:
        server.shutdown()
        server.server_close()
    assert seen["/repos/o/r/actions/artifacts/9/zip"] == "Bearer secret" and seen["/blob"] is None


def test_monitor_workflow_matches_refresh_workflow():
    workflows = ROOT / ".github" / "workflows"
    refresh = (workflows / monitor.WORKFLOW).read_text(encoding="utf-8")
    watch = (workflows / monitor.MONITOR_WORKFLOW).read_text(encoding="utf-8")
    cron = re.search(r'cron: "([^"]+)"', refresh).group(1)
    assert f'--cron "{cron}"' in watch and cron == sm.DEFAULT_CRON
    assert f"REFRESH_PIPELINE: {sm.Policy.expected_pipeline}" in refresh
    assert f"name: {monitor.REPORT_ARTIFACT}" in refresh and f"name: {monitor.STATE_ARTIFACT}" in watch
    assert int(re.search(r"timeout-minutes: (\d+)", refresh).group(1)) < sm.Policy().max_runtime.total_seconds() / 60
    assert ": write" not in watch and "vars.REFRESH_MONITOR_ALERTS == 'true' && '--notify'" in watch
    for path in re.findall(r"^\s+((?:scripts|backend)/\S+\.py)$", watch, re.M):
        assert (ROOT / path).exists()
