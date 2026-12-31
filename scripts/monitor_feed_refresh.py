"""Check whether scheduled feed refreshes are running and generating content.

Reads GitHub Actions history and each run's refresh report. It never starts
generation and never writes to the API.

Usage:
  GITHUB_TOKEN=... python scripts/monitor_feed_refresh.py --repo owner/name
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.modules.content import schedule_monitor as sm  # noqa: E402

WORKFLOW = "refresh-feed-content.yml"
MONITOR_WORKFLOW = "monitor-feed-refresh.yml"
REPORT_ARTIFACT = "refresh-report"
STATE_ARTIFACT = "refresh-monitor-state"
MAX_REPORTS = 30
MAX_REPORT_BYTES = 20_000_000
RETRY_SECONDS = 10
MONITOR_ERROR = 3


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _get(url: str, headers: dict[str, str], *, opener: Any = None) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "maja-refresh-monitor", **headers})
    with (opener or urllib.request.build_opener()).open(request, timeout=60) as response:
        return response.read(MAX_REPORT_BYTES + 1)


def _compact(report: dict[str, Any]) -> dict[str, Any]:
    """Keep only what monitoring reads, so cached state stays small."""
    keep = ("pipeline", "ok", "feedOk", "dryRun", "generationOutcome", "execution", "counts")
    return {**{k: report[k] for k in keep if k in report}, "problems": [str(p)[:200] for p in (report.get("problems") or [])[:5]]}


class GitHub:
    def __init__(self, repo: str, token: str, api: str = "https://api.github.com") -> None:
        self.base = f"{api.rstrip('/')}/repos/{repo}"
        self.headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"

    def json(self, path: str) -> dict[str, Any]:
        return json.loads(_get(self.base + path, self.headers))

    def runs(self, workflow: str, query: str = "") -> list[dict[str, Any]]:
        return self.json(f"/actions/workflows/{workflow}/runs?per_page=40{query}").get("workflow_runs") or []

    def artifact(self, run_id: Any, name: str) -> dict[str, Any] | None:
        found = self.json(f"/actions/runs/{run_id}/artifacts?name={name}").get("artifacts") or []
        found = [a for a in found if not a.get("expired")]
        if not found:
            return None
        url = f"{self.base}/actions/artifacts/{found[0]['id']}/zip"
        try:
            data = _get(url, self.headers, opener=urllib.request.build_opener(_NoRedirect))
        except urllib.error.HTTPError as exc:
            if exc.code not in {301, 302, 303, 307, 308}:
                raise
            # The signed storage URL must not receive the GitHub token.
            data = _get(exc.headers["Location"], {})
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            member = next((m for m in archive.infolist() if m.filename.endswith(".json")), None)
            if member is None or member.file_size > MAX_REPORT_BYTES:
                return None
            try:
                value = json.loads(archive.read(member))
            except ValueError:
                return None
        return value if isinstance(value, dict) else None


def load_state(gh: GitHub, current: str = "") -> dict[str, Any]:
    try:
        recent = [r for r in gh.runs(MONITOR_WORKFLOW, "&status=completed") if r.get("conclusion") != "skipped"]
        for run in recent[:5]:
            if str(run["id"]) != current:
                state = gh.artifact(run["id"], STATE_ARTIFACT)
                if state is not None:
                    return state
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
    return {}


def collect(gh: GitHub, cache: dict[str, Any], now: datetime) -> tuple[list[sm.Execution], dict[str, Any]]:
    scheduled = gh.runs(WORKFLOW, "&event=schedule")
    manual = gh.runs(WORKFLOW, "&event=workflow_dispatch")[:5]
    kept: dict[str, Any] = {}
    runs: list[sm.Execution] = []
    budget = MAX_REPORTS
    for raw in sorted([*scheduled, *manual], key=lambda r: r["created_at"], reverse=True):
        created = sm.parse_time(raw["created_at"])
        done = raw.get("status") == "completed"
        key = f"{raw['id']}-{raw.get('run_attempt') or 1}"
        report, known = None, False
        if key in cache:
            report, known = cache[key], True
            kept[key] = report
        elif done and budget > 0 and now - created < timedelta(days=13):
            budget -= 1
            full = gh.artifact(raw["id"], REPORT_ARTIFACT)
            report, known = (_compact(full) if full is not None else None), True
            kept[key] = report
        runs.append(sm.Execution(
            id=str(raw["id"]), trigger="scheduled" if raw.get("event") == "schedule" else "manual",
            created_at=created, started_at=sm.parse_time(raw.get("run_started_at")) or created,
            finished_at=sm.parse_time(raw.get("updated_at")) if done else None,
            workflow_status=raw.get("status") or "completed", conclusion=raw.get("conclusion"),
            url=raw.get("html_url") or "", report=report, report_known=known))
    return runs, kept


def runtime_schedule(api_url: str, admin_key: str) -> dict[str, Any]:
    headers = {"X-Admin-Key": admin_key, "Accept": "application/json"}
    base = api_url.rstrip("/") + "/v1/admin/runtime-config"
    body = json.loads(_get(base, headers))
    if (body.get("meta") or {}).get("tablesAvailable") is False:
        raise RuntimeError("the API answered with default settings")
    config = body["config"]
    generation = config["generation"]
    enabled = sm.schedule_on(config)
    since = None
    if enabled:
        since = sm.enabled_since(json.loads(_get(base + "/history", headers)).get("revisions") or [])
    return {"enabled": enabled, "since": since, "cron": generation.get("scheduleCron"),
            "pipeline": (config.get("generationBudget") or {}).get("pipeline")}


def _escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def main(argv: list[str] | None = None, *, gh: GitHub | None = None, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--cron", default=sm.DEFAULT_CRON)
    parser.add_argument("--state", help="Read and write deduplication state in this file")
    parser.add_argument("--output", help="Write the full assessment as JSON")
    parser.add_argument("--notify", action="store_true",
                        help="Exit 1 when a new critical alert appears, so GitHub notifies the workflow owner")
    parser.add_argument("--assume-enabled", action="store_true", help="Skip the runtime config lookup")
    args = parser.parse_args(argv)
    if not args.repo and gh is None:
        parser.error("--repo is required")
    now = now or datetime.now(UTC)
    gh = gh or GitHub(args.repo, os.environ.get("GITHUB_TOKEN", ""), os.environ.get("GITHUB_API_URL", "https://api.github.com"))

    state_path = Path(args.state) if args.state else None
    if state_path and state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
    else:
        state = load_state(gh, os.environ.get("GITHUB_RUN_ID", ""))

    schedule: dict[str, Any] = {"enabled": True, "since": None, "cron": None, "pipeline": None}
    extra: list[dict[str, str]] = []
    api_url, admin_key = os.environ.get("MAJA_API_URL", ""), os.environ.get("MAJA_ADMIN_KEY", "")
    if not args.assume_enabled:
        try:
            if not api_url or not admin_key:
                raise RuntimeError("MAJA_API_URL or MAJA_ADMIN_KEY is not set")
            try:
                schedule = runtime_schedule(api_url, admin_key)
            except (OSError, ValueError):
                time.sleep(RETRY_SECONDS)
                schedule = runtime_schedule(api_url, admin_key)
            last = state.get("schedule") or {}
            if schedule["enabled"] and schedule["since"] is None and last.get("enabled") and last.get("since"):
                schedule["since"] = sm.parse_time(last["since"])
        except Exception as exc:  # noqa: BLE001 - fall back to the last known setting
            last = state.get("schedule") or {}
            schedule = {**schedule, **last, "since": sm.parse_time(last.get("since")) if last.get("since") else None}
            extra.append({"code": "runtime-config-unavailable", "key": "runtime-config-unavailable", "severity": "critical",
                          "message": f"Could not read runtime config ({type(exc).__name__}: {str(exc)[:120]}).",
                          "action": "Check the API /ready endpoint and the MAJA_API_URL and MAJA_ADMIN_KEY secrets."})

    workflow_state = gh.json(f"/actions/workflows/{WORKFLOW}").get("state") or "active"
    runs, cache = collect(gh, state.get("reports") or {}, now)
    policy = sm.Policy(expected_pipeline=schedule.get("pipeline") or sm.Policy.expected_pipeline)
    result = sm.evaluate(runs, now=now, cron=args.cron, enabled=schedule["enabled"], enabled_since=schedule["since"],
                         workflow_state=workflow_state, policy=policy)
    if schedule.get("cron") and schedule["cron"] != args.cron:
        extra.append({"code": "cron-mismatch", "key": f"cron-mismatch:{schedule['cron']}", "severity": "warning",
                      "message": f"Runtime scheduleCron {schedule['cron']!r} differs from the workflow cron {args.cron!r}.",
                      "action": "Align the two settings; the workflow cron decides when runs start."})
    result["alerts"] += extra
    if any(a["severity"] == "critical" for a in extra):
        result["status"] = "failing"
    mode = "enabled" if args.notify else "disabled"
    # Alerts seen while notifications were off are announced once they are turned on.
    previous = {} if args.notify and state.get("notifications") != mode else state.get("alerts")
    recovered = (result["lastSuccessfulScheduled"] or {}).get("startedAt")
    changes = sm.dedupe(result["alerts"], previous, now, recovered)
    result["changes"] = {k: changes[k] for k in ("new", "ongoing", "resolved")}
    result["notifications"] = mode

    text = sm.markdown(result, changes)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(text)
    if os.environ.get("GITHUB_ACTIONS"):
        for alert in changes["new"]:
            level = "error" if args.notify and alert["severity"] == "critical" else "warning"
            print(f"::{level} title=Feed refresh {alert['code']}::{_escape(alert['message'] + ' ' + alert['action'])}")
    if args.output:
        Path(args.output).write_text(json.dumps(result, indent=1), encoding="utf-8")
    if state_path:
        saved = {**schedule, "since": schedule["since"].isoformat() if schedule["since"] else None}
        state_path.write_text(json.dumps({"alerts": changes["state"], "notifications": mode, "reports": cache, "schedule": saved}), encoding="utf-8")
    return 1 if args.notify and any(a["severity"] == "critical" for a in changes["new"]) else 0


def cli(argv: list[str] | None = None, **kwargs: Any) -> int:
    """Run the monitor. A broken monitor exits 3, so it cannot be mistaken for an alert (exit 1)."""
    try:
        return main(argv, **kwargs)
    except Exception as exc:  # noqa: BLE001 - reported as a monitor failure; no state is written
        detail = f"{type(exc).__name__}: {str(exc)[:200]}"
        text = (f"## Feed refresh monitor error\n\nThe monitor could not check the schedule ({detail}). "
                "This says nothing about whether the refresh itself is healthy. Earlier alert state is kept.\n")
        print(text)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
                handle.write(text)
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::error title=Monitor error (not a refresh alert)::{_escape(detail)}")
        return MONITOR_ERROR


if __name__ == "__main__":
    raise SystemExit(cli())
