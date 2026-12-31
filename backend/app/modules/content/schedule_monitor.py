"""Health of the scheduled feed refresh. Standard library only.

A workflow that exits green is not proof that generation worked. Success here
means the run's own report says generation succeeded or found nothing to do.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

DEFAULT_CRON = "0 */4 * * *"
HEALTHY = {"generated", "idle"}
FAILED = {"failed", "partial", "not-started", "incomplete", "unreported"}
_ROLLING = {"consecutive-failures", "no-new-content"}
_ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}


@dataclass(frozen=True)
class Policy:
    # A slot with no run is only called missed once this much time has passed.
    grace: timedelta = timedelta(hours=4)
    # Silence before alerting: a multiple of the usual observed gap, within bounds.
    # GitHub has historically started this workflow about every 6-10 hours.
    gap_multiplier: float = 2.5
    min_silence: timedelta = timedelta(hours=12)
    max_silence: timedelta = timedelta(hours=24)
    # The refresh job times out after 45 minutes.
    max_runtime: timedelta = timedelta(minutes=60)
    failure_threshold: int = 2
    window: timedelta = timedelta(hours=72)
    idle_alert: timedelta = timedelta(hours=72)
    expected_pipeline: str = "grounded-v2"


@dataclass
class Execution:
    id: str
    trigger: str  # scheduled | manual
    created_at: datetime
    started_at: datetime
    finished_at: datetime | None = None
    workflow_status: str = "completed"
    conclusion: str | None = None
    url: str = ""
    report: dict[str, Any] | None = None
    report_known: bool = True  # False when the report was not looked up.
    outcome: str = field(default="", init=False)


def parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z") if value else None


def _minutes(delta: timedelta) -> int:
    return round(delta.total_seconds() / 60)


def _hours(delta: timedelta) -> str:
    return f"{delta.total_seconds() / 3600:.1f}h"


# ------------------------------------------------------------------ cron

def _field(spec: str, low: int, high: int) -> set[int]:
    values: set[int] = set()
    for part in spec.split(","):
        span, _, step = part.partition("/")
        if span == "*":
            start, end = low, high
        elif "-" in span:
            start, end = (int(x) for x in span.split("-", 1))
        else:
            start = int(span)
            end = high if step else start
        if not low <= start <= end <= high or int(step or 1) < 1:
            raise ValueError(f"Invalid cron field {spec!r}")
        values.update(range(start, end + 1, int(step or 1)))
    return values


def daily_slots(cron: str) -> list[int]:
    """Minutes after midnight UTC at which a daily cron fires."""
    fields = cron.split()
    if len(fields) != 5 or fields[2:] != ["*", "*", "*"]:
        raise ValueError(f"Unsupported cron {cron!r}: only daily schedules are supported")
    return sorted(h * 60 + m for h in _field(fields[1], 0, 23) for m in _field(fields[0], 0, 59))


def slots_between(cron: str, start: datetime, end: datetime) -> list[datetime]:
    """Slots in (start, end]."""
    minutes = daily_slots(cron)
    day = start.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    while day <= end:
        out += [s for m in minutes if start < (s := day + timedelta(minutes=m)) <= end]
        day += timedelta(days=1)
    return out


def slot_before(cron: str, moment: datetime) -> datetime:
    return slots_between(cron, moment - timedelta(days=1), moment)[-1]


def slot_after(cron: str, moment: datetime) -> datetime:
    return slots_between(cron, moment, moment + timedelta(days=1))[0]


# ------------------------------------------------------------------ outcomes

def classify(run: Execution, now: datetime, policy: Policy) -> str:
    """The generation outcome of one execution."""
    if run.workflow_status in _ACTIVE:
        return "incomplete" if now - run.started_at > policy.max_runtime else "running"
    report = run.report if isinstance(run.report, dict) else None
    if run.conclusion in {"cancelled", "timed_out"}:
        return "incomplete"
    if report is None:
        if run.conclusion != "success":
            return "failed"
        return "unreported" if run.report_known else "unknown"
    execution = report.get("execution") if isinstance(report.get("execution"), dict) else {}
    if execution.get("state") == "running":
        return "incomplete"
    outcome = report.get("generationOutcome")
    if outcome:
        return str(outcome)
    # Reports written before generationOutcome existed.
    published = int((report.get("counts") or {}).get("newlyPublished") or 0)
    if report.get("dryRun"):
        return "dry-run"
    if report.get("ok"):
        return "generated" if published else "idle"
    return "partial" if published else "failed"


def _problems(run: Execution) -> list[str]:
    report = run.report if isinstance(run.report, dict) else {}
    problems = [str(p)[:200] for p in report.get("problems") or []][:5]
    if not problems and run.outcome == "incomplete":
        problems = ["The run started but did not finish."]
    elif not problems and run.outcome == "unreported":
        problems = ["The workflow succeeded but left no report, so generation cannot be confirmed."]
    elif not problems and run.outcome in FAILED:
        problems = [f"Workflow concluded {run.conclusion or 'without a result'} "
                    + ("and its report gives no reason." if report else "without a report.")]
    return problems


def _view(run: Execution | None, cron: str) -> dict[str, Any] | None:
    if run is None:
        return None
    report = run.report if isinstance(run.report, dict) else {}
    slot = slot_before(cron, run.created_at) if run.trigger == "scheduled" else None
    return {
        "id": run.id, "trigger": run.trigger, "url": run.url, "outcome": run.outcome,
        "workflowConclusion": run.conclusion or run.workflow_status,
        "expectedAt": _iso(slot), "startedAt": _iso(run.started_at), "finishedAt": _iso(run.finished_at),
        "delayMinutes": _minutes(run.started_at - slot) if slot else None,
        "pipeline": report.get("pipeline"),
        "published": int((report.get("counts") or {}).get("newlyPublished") or 0),
        "problems": _problems(run),
    }


def silence_limit(runs: list[Execution], policy: Policy) -> tuple[timedelta, timedelta | None]:
    times = [r.created_at for r in runs][-21:]
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    if len(gaps) < 5:
        return policy.min_silence, None
    usual = timedelta(seconds=statistics.median(g.total_seconds() for g in gaps))
    return min(policy.max_silence, max(policy.min_silence, usual * policy.gap_multiplier)), usual


def _alert(code: str, anchor: str, severity: str, message: str, action: str) -> dict[str, str]:
    return {"code": code, "key": f"{code}:{anchor}", "severity": severity, "message": message, "action": action}


def evaluate(runs: list[Execution], *, now: datetime, cron: str = DEFAULT_CRON, enabled: bool = True,
             enabled_since: datetime | None = None, workflow_state: str = "active",
             policy: Policy = Policy()) -> dict[str, Any]:
    """Assess scheduled executions. `enabled_since` is when scheduling was last turned on."""
    runs = sorted(runs, key=lambda r: r.created_at)
    for run in runs:
        run.outcome = classify(run, now, policy)
    scheduled = [r for r in runs if r.trigger == "scheduled"]
    limit, usual = silence_limit(scheduled, policy)
    # Runs from before scheduling was enabled, or that found it disabled, are not judged.
    judged = [r for r in scheduled if (enabled_since is None or r.created_at >= enabled_since)
              and r.outcome not in {"disabled", "dry-run"}]
    finished = [r for r in judged if r.outcome != "running"]
    last = judged[-1] if judged else None
    last_any = runs[-1] if runs else None
    last_ok = next((r for r in reversed(finished) if r.outcome in HEALTHY), None)
    last_generated = next((r for r in reversed(runs) if r.outcome == "generated"
                           or (r.outcome == "partial" and r.report)), None)

    streak: list[Execution] = []
    for run in reversed(finished):
        if run.outcome not in FAILED:
            break
        streak.append(run)

    begin = now - policy.window
    if enabled_since and enabled_since > begin:
        begin = enabled_since
    elif scheduled and scheduled[0].created_at > begin and enabled_since is None:
        begin = slot_before(cron, scheduled[0].created_at) - timedelta(seconds=1)
    expected = slots_between(cron, begin, now) if enabled else []
    covered = {slot_before(cron, r.created_at) for r in judged}
    open_slots = [s for s in expected if s not in covered]
    missed = [s for s in open_slots if now - s > policy.grace]
    waiting = [s for s in open_slots if now - s <= policy.grace]
    recent = [r for r in judged if r.created_at > begin]
    delays = [_minutes(r.started_at - slot_before(cron, r.created_at)) for r in recent]
    incomplete = [r for r in recent if r.outcome == "incomplete"]

    reference = last.created_at if last else enabled_since
    silence = now - reference if reference else None
    alerts: list[dict[str, str]] = []
    status = "healthy"
    if not enabled:
        status = "disabled"
    else:
        check_runs = "Open the 'Refresh feed content' workflow in GitHub Actions"
        if workflow_state != "active":
            alerts.append(_alert("workflow-disabled", workflow_state, "critical",
                                 f"The refresh workflow is {workflow_state} in GitHub while runtime scheduling is on.",
                                 f"{check_runs} and choose 'Enable workflow'."))
        if silence is None:
            alerts.append(_alert("no-runs", "never", "critical", "No scheduled refresh run was found.",
                                 f"{check_runs} and confirm the schedule exists on the default branch."))
        elif silence > limit:
            anchor = last.id if last else _iso(enabled_since) or ""
            alerts.append(_alert(
                "missed-runs", anchor, "critical",
                f"No scheduled refresh has started for {_hours(silence)} (limit {_hours(limit)}); "
                f"{len([s for s in missed if s > reference])} expected slots passed.",
                f"{check_runs}, confirm it is enabled, check githubstatus.com for Actions incidents, "
                "and start a manual run if inventory is low."))
        elif waiting or (missed and reference and missed[-1] > reference):
            status = "delayed"
        for run in incomplete[-1:]:
            if last_ok is None or run.created_at > last_ok.created_at:
                alerts.append(_alert(
                    "run-incomplete", run.id, "critical",
                    f"Run {run.id} started at {_iso(run.started_at)} and did not complete "
                    f"({run.conclusion or run.workflow_status}).",
                    f"Inspect {run.url or 'the run log'} for a timeout or cancellation. Claimed jobs expire after "
                    "an hour and staged drafts are recovered by the next run."))
        if len(streak) >= policy.failure_threshold:
            reason = (_problems(streak[0]) or ["unknown"])[0]
            alerts.append(_alert(
                "consecutive-failures", streak[-1].id, "critical",
                f"{len(streak)} scheduled runs in a row failed to generate. Latest: {reason}",
                f"Read the step summary or refresh-report artifact of {streak[0].url or 'the latest run'}, "
                "then check the API health, OPENAI_API_KEY and the generation budget."))
        elif streak and streak[0].outcome == "unreported":
            alerts.append(_alert("unreported-success", streak[0].id, "warning",
                                 f"Run {streak[0].id} succeeded without a generation report.",
                                 f"Check the log of {streak[0].url or 'the run'} to see which pipeline ran."))
        elif last_ok and reference:
            idle_for = now - last_ok.created_at
            if streak and idle_for > limit + policy.grace:
                alerts.append(_alert("stale-success", last_ok.id, "critical",
                                     f"The last successful scheduled generation was {_hours(idle_for)} ago.",
                                     f"{check_runs} and inspect the latest run."))
        latest = finished[-1] if finished else None
        pipeline = (latest.report or {}).get("pipeline") if latest else None
        if latest and pipeline and policy.expected_pipeline and pipeline != policy.expected_pipeline:
            alerts.append(_alert("unexpected-pipeline", latest.id, "critical",
                                 f"Run {latest.id} executed pipeline {pipeline}, expected {policy.expected_pipeline}.",
                                 "Compare REFRESH_PIPELINE in the workflow with generationBudget.pipeline in runtime config."))
        if latest and latest.outcome in HEALTHY and latest.conclusion not in {None, "success"}:
            reason = (_problems(latest) or ["see the run log"])[0]
            alerts.append(_alert("workflow-failed-after-generation", "ongoing", "warning",
                                 f"Feed generation succeeded in run {latest.id} but the workflow failed: {reason}",
                                 "Check mini-game replenishment and CMS request results in the run report."))
        idle_runs = [r for r in finished if r.outcome == "idle" and r.created_at >= now - policy.idle_alert]
        if (len(idle_runs) >= 3 and (last_generated is None or now - last_generated.created_at > policy.idle_alert)
                and (enabled_since is None or now - enabled_since > policy.idle_alert)):
            alerts.append(_alert("no-new-content", last_generated.id if last_generated else "none", "warning",
                                 f"Scheduled runs succeed but no new cards were published for over {_hours(policy.idle_alert)}.",
                                 "Review unclaimed pool reasons in the latest report and inventory on the CMS Generation page."))
        if any(a["severity"] == "critical" for a in alerts):
            status = "failing"
        elif alerts or streak:
            status = "degraded"

    return {
        "evaluatedAt": _iso(now),
        "status": status,
        "schedule": {"cron": cron, "enabled": enabled, "enabledSince": _iso(enabled_since),
                     "workflowState": workflow_state, "previousExpectedAt": _iso(slot_before(cron, now)),
                     "nextExpectedAt": _iso(slot_after(cron, now)), "windowStart": _iso(begin),
                     "expectedRuns": len(expected), "observedRuns": len(recent)},
        "lastAttempt": _view(last_any, cron),
        "lastScheduledAttempt": _view(last, cron),
        "lastSuccessfulScheduled": _view(last_ok, cron),
        "lastGeneration": _view(last_generated, cron),
        "delay": {"latestMinutes": delays[-1] if delays else None,
                  "medianMinutes": round(statistics.median(delays)) if delays else None,
                  "maxMinutes": max(delays) if delays else None,
                  "usualGapMinutes": _minutes(usual) if usual else None,
                  "silenceMinutes": _minutes(silence) if silence is not None else None,
                  "alertAfterMinutes": _minutes(limit)},
        "missedIntervals": [_iso(s) for s in missed],
        "awaitingIntervals": [_iso(s) for s in waiting],
        "consecutiveFailures": len(streak),
        "incompleteRuns": [_view(r, cron) for r in incomplete],
        "recentRuns": [_view(r, cron) for r in reversed(recent[-12:])],
        "alerts": alerts,
    }


def dedupe(alerts: list[dict[str, str]], previous: dict[str, str] | None, now: datetime,
           recovered_at: str | None = None) -> dict[str, Any]:
    """Split alerts into new ones and ones already raised. Resolved alerts are forgotten.

    `recovered_at` is the latest successful generation. A long streak whose first run
    left the fetched history stays the same incident unless recovery happened since.
    """
    previous = dict(previous or {})
    recovered = parse_time(recovered_at) if recovered_at else None
    for alert in alerts:
        if alert["code"] in _ROLLING and alert["key"] not in previous:
            moved = next((k for k in previous if k.startswith(alert["code"] + ":")), None)
            raised = parse_time(previous[moved]) if moved else None
            if raised and (recovered is None or recovered < raised):
                previous[alert["key"]] = previous.pop(moved)
    active = {a["key"]: previous.get(a["key"]) or _iso(now) for a in alerts}
    return {"new": [a for a in alerts if a["key"] not in previous],
            "ongoing": [a for a in alerts if a["key"] in previous],
            "resolved": sorted(set(previous) - set(active)),
            "state": active}


def schedule_on(config: dict[str, Any]) -> bool:
    return bool((config.get("generation") or {}).get("scheduleEnabled")) and bool(
        (config.get("flags") or {}).get("generationEnabled", True))


def enabled_since(revisions: list[dict[str, Any]], *, history_limit: int = 20) -> datetime | None:
    """When scheduling was most recently switched on, from runtime config history (newest first)."""
    since = None
    for revision in sorted(revisions, key=lambda r: int(r.get("revision") or 0), reverse=True):
        payload = revision.get("payload") if isinstance(revision.get("payload"), dict) else {}
        if not schedule_on(payload):
            return since
        since = parse_time(revision.get("createdAt")) or since
    # The switch happened before the visible history.
    return None if len(revisions) >= history_limit else since


def _line(label: str, view: dict[str, Any] | None) -> str:
    if not view:
        return f"| {label} | none |"
    name = f"[{view['id']}]({view['url']})" if view["url"] else view["id"]
    return (f"| {label} | {name} at {view['startedAt']} ({view['trigger']}): generation **{view['outcome']}**, "
            f"workflow {view['workflowConclusion']}, {view['published']} new cards |")


def markdown(result: dict[str, Any], changes: dict[str, Any] | None = None) -> str:
    s, d = result["schedule"], result["delay"]

    def mins(value: Any) -> str:
        return "n/a" if value is None else f"{value} min"

    lines = [f"## Feed refresh schedule: {result['status']}", "", "| Check | Value |", "|---|---|",
             f"| Expected schedule | `{s['cron']}` UTC, {'enabled' if s['enabled'] else 'disabled'}; next {s['nextExpectedAt']} |",
             f"| Runs since {s['windowStart']} | {s['observedRuns']} of {s['expectedRuns']} expected |",
             _line("Last successful scheduled run", result["lastSuccessfulScheduled"]),
             _line("Last scheduled attempt", result["lastScheduledAttempt"]),
             _line("Last attempt (any trigger)", result["lastAttempt"]),
             _line("Last run that published", result["lastGeneration"]),
             f"| Start delay | latest {mins(d['latestMinutes'])}, median {mins(d['medianMinutes'])}, max {mins(d['maxMinutes'])} |",
             f"| Time since last scheduled run | {mins(d['silenceMinutes'])} (usual gap {mins(d['usualGapMinutes'])}, "
             f"alert after {mins(d['alertAfterMinutes'])}) |",
             f"| Missed intervals | {len(result['missedIntervals'])} |",
             f"| Consecutive failures | {result['consecutiveFailures']} |",
             f"| Runs that did not complete | {len(result['incompleteRuns'])} |", ""]
    new = {a["key"] for a in (changes or {}).get("new", [])}
    for a in result["alerts"]:
        tag = "NEW " if a["key"] in new else ""
        lines.append(f"- **{tag}{a['severity']}: {a['code']}**. {a['message']} Action: {a['action']}")
    for key in (changes or {}).get("resolved", []):
        lines.append(f"- Resolved: {key}")
    if result["recentRuns"]:
        lines += ["", "| Expected | Started | Delay | Generation | Workflow | Pipeline | New cards | Problem |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in result["recentRuns"]:
            problem = (r["problems"] or [""])[0].replace("|", " ").replace("\n", " ")[:100]
            lines.append(f"| {r['expectedAt']} | {r['startedAt']} | {mins(r['delayMinutes'])} | {r['outcome']} | "
                         f"{r['workflowConclusion']} | {r['pipeline'] or ''} | {r['published']} | {problem} |")
    return "\n".join(lines) + "\n"
