"""The report every refresh execution leaves behind, including executions that stop early."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.modules.content.game_metrics import COUNT_NAMES, summarize

REPORT_VERSION = 2


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def generation_outcome(report: dict[str, Any]) -> str:
    """What happened to feed generation, independent of the workflow's exit status."""
    if report.get("generationOutcome") in {"disabled", "not-started"}:
        return report["generationOutcome"]
    published = int((report.get("counts") or {}).get("newlyPublished") or 0)
    feed_ok = bool(report.get("feedOk", report.get("ok")))
    if report.get("dryRun"):
        return "dry-run"
    if feed_ok:
        return "generated" if published else "idle"
    return "partial" if published else "failed"


class ExecutionReport:
    def __init__(self, path: str | None, *, required: str, scheduled: bool, dry_run: bool) -> None:
        self.path = path
        workflow_run = os.environ.get("GITHUB_RUN_ID", "").strip()
        attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1").strip() or "1"
        server, repo = os.environ.get("GITHUB_SERVER_URL", ""), os.environ.get("GITHUB_REPOSITORY", "")
        self.refresh_id = f"gha-{workflow_run}-{attempt}" if workflow_run else f"local-{uuid4()}"
        self.data: dict[str, Any] = {
            "reportVersion": REPORT_VERSION,
            "pipeline": None,
            "ok": False,
            "feedOk": False,
            "dryRun": dry_run,
            "generationOutcome": "not-started",
            "problems": [],
            "warnings": [],
            "requested": 0,
            "retired": 0,
            "pools": [],
            "counts": {"newlyPublished": 0, "recovered": 0, "rejected": 0, "held": 0},
            "execution": {
                "refreshId": self.refresh_id,
                "trigger": "scheduled" if scheduled else "manual",
                "state": "running",
                "startedAt": _now(),
                "finishedAt": None,
                "workflowRunId": workflow_run or None,
                "workflowAttempt": attempt if workflow_run else None,
                "workflowUrl": f"{server}/{repo}/actions/runs/{workflow_run}" if workflow_run and repo else None,
                "cron": os.environ.get("REFRESH_WORKFLOW_CRON", "").strip() or None,
                "commit": os.environ.get("GITHUB_SHA", "").strip() or None,
            },
            "pipelineSelection": {
                "required": required, "advertised": None, "configured": None, "selected": None,
                "executed": None, "planPipeline": None, "verified": False, "catalogueAttempts": 0,
                "catalogueErrors": [], "error": None,
            },
        }

    @property
    def selection(self) -> dict[str, Any]:
        return self.data["pipelineSelection"]

    def executed(self, pipeline: str) -> None:
        self.data["pipeline"] = self.selection["executed"] = pipeline
        self.data["generationOutcome"] = ""

    def merge(self, report: dict[str, Any]) -> None:
        keep = {k: self.data[k] for k in ("reportVersion", "execution", "pipelineSelection", "pipeline", "dryRun")}
        self.data.update(report)
        self.data.update(keep)
        self.data["feedOk"] = bool(report.get("ok"))
        self.selection["planPipeline"] = report.get("planPipeline")

    def games(self, jobs: list[dict[str, Any]], *, skipped: str | None = None) -> None:
        self.data["games"] = {"skipped": skipped, **summarize(jobs), "runs": jobs}

    def save(self) -> None:
        if not self.path:
            return
        tmp = f"{self.path}.tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(self.data, handle, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def finish(self, ok: bool, errors: list[str] | None = None) -> None:
        self.data["ok"] = ok
        self.data["problems"] = [*(self.data.get("problems") or []), *(errors or [])]
        self.data["generationOutcome"] = generation_outcome(self.data)
        self.data["execution"].update(state="finished", finishedAt=_now())
        self.save()
        print(f"Pipeline report: required={self.selection['required']} executed={self.selection['executed'] or 'none'} "
              f"verified={self.selection['verified']} generation={self.data['generationOutcome']} "
              f"refreshId={self.refresh_id}", flush=True)
        target = os.environ.get("GITHUB_STEP_SUMMARY")
        if target:
            with open(target, "a", encoding="utf-8") as handle:
                handle.write(summary(self.data))


def _cell(value: Any) -> str:
    return str(value if value is not None else "").replace("|", " ").replace("\n", " ")[:120]


def summary(report: dict[str, Any]) -> str:
    sel, run = report["pipelineSelection"], report["execution"]
    lines = [f"## Refresh execution: {'success' if report['ok'] else 'incomplete'}", "",
             f"Pipeline executed: **{sel['executed'] or 'none'}** (required {sel['required']}, "
             f"advertised {sel['advertised'] or 'unknown'}, configured {sel['configured'] or 'unknown'}, "
             f"verified {'yes' if sel['verified'] else 'no'}).", "",
             f"Generation outcome: **{report['generationOutcome']}**. Refresh ID `{run['refreshId']}`, "
             f"{run['trigger']} trigger, catalogue attempts {sel['catalogueAttempts']}.", ""]
    lines += [f"- Catalogue retry: {_cell(e)}" for e in sel["catalogueErrors"] if sel["selected"]]
    if "budget" in report and "images" in report:
        from scripts.content_gen.grounded_run import summary_markdown

        lines += ["", summary_markdown({**report, "ok": report["feedOk"]})]
    else:
        c = report["counts"]
        lines.append(f"New cards **{c.get('newlyPublished', 0)}** of {report.get('requested', 0)} requested, "
                     f"recovered {c.get('recovered', 0)}, held {c.get('held', 0)}, rejected {c.get('rejected', 0)}.")
        lines += ["", *(f"- Problem: {p}" for p in report.get("problems") or [])]
    games = report.get("games")
    if games:
        lines += ["", "### Mini-games", ""]
        if games.get("skipped"):
            lines.append(f"Skipped: {games['skipped']}.")
        elif not games["runs"]:
            lines.append("No mini-game generation jobs ran.")
        else:
            lines += ["| Run | Pack | Locale | Status | " + " | ".join(COUNT_NAMES) + " | Reasons |",
                      "|" + "---|" * (5 + len(COUNT_NAMES))]
            for job in games["runs"]:
                notes = [f"{k} x{v}" for k, v in job["rejectionReasons"].items()] + [e["reason"] for e in job["errors"]]
                lines.append(f"| {job['runId']} | {job['packId']} | {job['locale']} | {job.get('status')} | "
                             + " | ".join(str(job["counts"][n]) for n in COUNT_NAMES) + f" | {_cell(', '.join(notes))} |")
    return "\n".join(lines) + "\n"
