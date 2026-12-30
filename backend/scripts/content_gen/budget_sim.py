"""Compare generation budgets by replaying measured pool outcomes through the planner.

    python -m scripts.content_gen.budget_sim
"""

from __future__ import annotations

import json
import math
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.modules.content.budget import (
    DEFAULT_BUDGET,
    Budget,
    BudgetLedger,
    PoolState,
    decide_pool,
    select_pools,
)

WORKLOAD = Path(__file__).with_name("budget_workload.json")
CONFIGS = [(6, 6, 1), (8, 8, 1), (10, 10, 1), (12, 12, 1), (12, 10, 2), (14, 12, 2), (20, 18, 2)]
WORKERS = 5
PUBLISH_SECONDS_PER_CARD = 2.5


def load() -> dict[str, Any]:
    return json.loads(WORKLOAD.read_text(encoding="utf-8"))


def _wall(durations: list[float]) -> float:
    lanes = [0.0] * WORKERS
    for d in durations:
        lanes.sort()
        lanes[0] += d
    return max(lanes)


def simulate(generation: int, verification: int, reserve: int, *, runs: int = 42, seed: int = 1,
             failure_rate: float = 0.05, consume: float = 1.0, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Replay `runs` four-hourly refreshes. `consume` scales how fast viewers use up unseen cards."""
    data = data or load()
    rng = random.Random(seed)
    cfg = {**DEFAULT_BUDGET, "generationCalls": generation, "verificationCalls": verification, "retryReserve": reserve,
           "inputCostPerMillionUsd": data["inputCostPerMillionUsd"], "outputCostPerMillionUsd": data["outputCostPerMillionUsd"]}
    budget = Budget.from_config(cfg)
    pools = [PoolState(c, lang, available=a, unseen=u, quizzes=q, demand=d) for c, lang, a, u, q, d, _ in data["inventory"]]
    # Cards seen per four hours, scaled from each pool's observed consumption.
    top = max(row[6] for row in data["inventory"]) or 1
    burn = {f"{row[0]}:{row[1]}": consume * (0.6 + 1.4 * row[6] / top) * (1.0 if row[1] == "en" else 0.4) for row in data["inventory"]}
    samples: dict[str, list[dict[str, Any]]] = {}
    for s in data["samples"]:
        samples.setdefault(f"{s['c']}:{s['l']}", []).append(s)
    retries = [s["retry"] for s in data["samples"] if s.get("retry")]

    now = datetime(2026, 12, 30, tzinfo=UTC)
    total = {"cards": 0, "requested": 0, "en": 0, "hi": 0, "quizzes": 0, "gen": 0, "ver": 0, "failed": 0, "retried": 0,
             "tokens": 0, "cost": 0.0, "pools": 0}
    served = {p.key: 0 for p in pools}
    first_served: dict[str, int] = {}
    walls: list[float] = []
    starved_hours = 0
    recovered_at = None
    first_run = 0

    for n in range(runs):
        ledger = BudgetLedger(budget, clock=lambda: 0.0)
        for p in pools:
            p.rotatable = ["x"] * max(0, p.available - p.unseen - 4)
        chosen, _ = select_pools([decide_pool(p, cfg, now=now) for p in pools], budget, cfg, now=now)
        for plan in chosen:
            ledger.reserve(plan.state.key, plan.state.category)
        outcome: dict[str, list[int]] = {}
        durations: list[float] = []

        def spend(key: str, calls: list, retry: bool, ledger=ledger) -> bool:
            for kind, tin, tout, _ok in calls:
                name = "generation" if kind == "g" else "verification"
                if ledger.blocked(name, key, retry=retry):
                    return False
                ledger.acquire(name, key, retry=retry)
                ledger.record(name, key, retry=retry, ok=True, seconds=0, input_tokens=tin, output_tokens=tout)
            return True

        for plan in chosen:
            key = plan.state.key
            sample = rng.choice(samples[key])
            durations.append(sample["wall"])
            if rng.random() < failure_rate:
                ledger.acquire("generation", key)
                ledger.record("generation", key, retry=False, ok=False, seconds=0, error="timeout")
                outcome[key] = [0, 0]
            else:
                spend(key, sample["calls"], False)
                cards = min(plan.count, sample["cards"])
                outcome[key] = [cards, min(cards, plan.quiz_target, sample["quizzes"])]
            ledger.release(key)
        later: list[float] = []
        for plan in sorted(chosen, key=lambda p: outcome[p.state.key][0] - p.count):
            key = plan.state.key
            if outcome[key][0] >= plan.count or ledger.blocked("generation", key, retry=True):
                continue
            sample = rng.choice(samples[key])
            extra = rng.choice(retries)["wall"] if retries else sample["wall"]
            if spend(key, sample["calls"], True):
                later.append(extra)
                gain = min(plan.count - outcome[key][0], sample["cards"])
                outcome[key] = [outcome[key][0] + gain, min(plan.quiz_target, outcome[key][1] + min(gain, sample["quizzes"]))]
        made = 0
        for plan in chosen:
            state = plan.state
            cards, quizzes = outcome[state.key]
            total["requested"] += plan.count
            total["pools"] += 1
            state.last_attempt = now
            if cards:
                served[state.key] += 1
                first_served.setdefault(state.key, n)
                state.available = min(state.maximum, state.available + cards)
                state.unseen += cards
                state.quizzes += quizzes
                state.last_success, state.consecutive_failures = now, 0
                total[state.language] += cards
                total["quizzes"] += quizzes
                made += cards
            else:
                state.consecutive_failures += 1
        summary = ledger.summary()
        total["cards"] += made
        total["gen"] += summary["generationUsed"]
        total["ver"] += summary["verificationUsed"]
        total["failed"] += summary["failedCalls"]
        total["retried"] += summary["retriedCalls"]
        total["tokens"] += summary["inputTokens"] + summary["outputTokens"]
        total["cost"] += summary["costUsd"]
        walls.append(_wall(durations) + _wall(later) + made * PUBLISH_SECONDS_PER_CARD)
        if n == 0:
            first_run = made
        if recovered_at is None and all(p.unseen > 0 and p.available >= p.minimum for p in pools):
            recovered_at = n + 1
        for p in pools:
            used = burn[p.key]
            p.unseen = max(0, p.unseen - int(used) - (rng.random() < used % 1))
            # Answered quizzes and expiring cards leave the pool.
            rate = used * 0.25
            gone = min(p.available, int(rate) + (rng.random() < rate % 1))
            p.available -= gone
            p.quizzes = max(0, min(p.available, p.quizzes - gone))
            p.unseen = min(p.unseen, p.available)
            starved_hours += 4 if p.unseen == 0 else 0
        now += timedelta(hours=4)

    days = runs / 6
    return {
        "config": f"{generation}+{verification} r{reserve}",
        "firstRunCards": first_run,
        "runsToRecover": recovered_at,
        "runsToServeAll": max(first_served.values()) + 1 if len(first_served) == len(pools) else None,
        "cardsPerDay": round(total["cards"] / days, 1),
        "yield": round(total["cards"] / max(1, total["requested"]), 3),
        "callsPerPool": round((total["gen"] + total["ver"]) / max(1, total["pools"]), 2),
        "callsPerRun": round((total["gen"] + total["ver"]) / runs, 1),
        "failedCalls": total["failed"], "retriedCalls": total["retried"],
        "tokensPerCard": round(total["tokens"] / max(1, total["cards"])),
        "enShare": round(total["en"] / max(1, total["cards"]), 2),
        "quizShare": round(total["quizzes"] / max(1, total["cards"]), 2),
        "costPerCard": round(total["cost"] / max(1, total["cards"]), 5),
        "costPerMonth": round(total["cost"] / days * 30, 2),
        "maxRuntimeSeconds": math.ceil(max(walls)),
        "zeroUnseenPoolHoursPerDay": round(starved_hours / days, 1),
        "leastServed": min(served.values()),
    }


def compare(seeds: int = 1, **kwargs: Any) -> list[dict[str, Any]]:
    """Simulate every configuration, averaging over `seeds` replays."""
    data = load()
    out = []
    for config in CONFIGS:
        rows = [simulate(*config, data=data, seed=n + 1, **kwargs) for n in range(seeds)]
        mean = {"config": rows[0]["config"]}
        for key in list(rows[0])[1:]:
            values = [r[key] for r in rows if r[key] is not None]
            mean[key] = round(sum(values) / len(values), 5 if key == "costPerCard" else 2) if values else None
        out.append(mean)
    return out


if __name__ == "__main__":
    for label, rate in (("normal", 1.0), ("heavy", 2.0)):
        print(f"== {label} consumption")
        for row in compare(seeds=10, consume=rate):
            print(json.dumps(row))
