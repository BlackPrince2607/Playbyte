"""Configurable model budget and fair pool planning for the grounded pipeline.

Generation and verification have independent hard caps. Every claimed pool owns
one first-pass generation call, and every pool that needs factual verification
owns one first-pass verification call. Retries may use only the calls left after
those reservations, so a retry can never take another pool's first attempt.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

PIPELINE = "grounded-v2"
HARD_MAX_CALLS = 30

POLL_ONLY = frozenset({"boys-girls"})
DETERMINISTIC = frozenset({"maths", "math-puzzles", "word-puzzles"})
# Memory and spot-the-difference content is supplied as game packs, not text cards.
UNSUPPORTED = {"memory-games": "requires-game-pack-images"}

DEFAULT_BUDGET: dict[str, Any] = {
    "pipeline": PIPELINE,
    # Chosen by replaying measured runs (scripts/content_gen/budget_sim.py).
    # An empty generationModel means the worker's OPENAI_MODEL; an empty verificationModel follows it.
    "generationModel": "gpt-6-luna",
    "verificationModel": "",
    "generationCalls": 12,
    "verificationCalls": 12,
    "retryReserve": 1,
    "maxRetriesPerPool": 1,
    "retryBackoffSeconds": 2.0,
    "callTimeoutSeconds": 75,
    "maxRuntimeSeconds": 1200,
    "maxCostUsd": 0.10,
    "inputCostPerMillionUsd": 0.10,
    "outputCostPerMillionUsd": 0.50,
    "candidatesPerPool": 8,
    "minUnseen": 4,
    "minQuizzesPerPool": 3,
    "quizShare": 0.6,
    "maxCooldownHours": 12,
    "starvationHours": 24,
    "successRatio": 0.5,
    "cardLifetimeDays": 21,
    "rotateSeenCards": True,
    "imagesEnabled": True,
    "imageTimeoutSeconds": 20,
    "maxImagesPerRun": 80,
    "minImageCoverage": 0.9,
    # Mini-game packs topped up per run, on their own budget of two calls each.
    "gameJobsPerRun": 6,
}


def needs_verification(category: str) -> bool:
    return category not in POLL_ONLY and category not in DETERMINISTIC


def needs_generation(category: str) -> bool:
    return category not in DETERMINISTIC


@dataclass(frozen=True)
class Budget:
    generation_calls: int = 12
    verification_calls: int = 12
    retry_reserve: int = 1
    max_retries_per_pool: int = 1
    retry_backoff_seconds: float = 2.0
    call_timeout_seconds: int = 75
    max_runtime_seconds: int = 1200
    max_cost_usd: float = 0.10
    input_cost_per_million: float = 0.10
    output_cost_per_million: float = 0.50
    candidates_per_pool: int = 8
    generation_model: str = ""
    verification_model: str = ""

    @classmethod
    def from_config(cls, cfg: dict[str, Any] | None, *, max_calls: int | None = None) -> Budget:
        merged = {**DEFAULT_BUDGET, **(cfg or {})}
        generation = min(HARD_MAX_CALLS, max(0, int(merged["generationCalls"])))
        verification = min(HARD_MAX_CALLS, max(0, int(merged["verificationCalls"])))
        if max_calls is not None and max_calls < generation + verification:
            total = generation + verification
            scaled = round(generation * max_calls / total) if total else 0
            generation = max(1, scaled) if max_calls > 0 and generation else 0
            generation = min(generation, max_calls)
            verification = min(verification, max_calls - generation)
        return cls(
            generation_calls=generation,
            verification_calls=verification,
            retry_reserve=max(0, int(merged["retryReserve"])),
            max_retries_per_pool=max(0, int(merged["maxRetriesPerPool"])),
            retry_backoff_seconds=float(merged["retryBackoffSeconds"]),
            call_timeout_seconds=int(merged["callTimeoutSeconds"]),
            max_runtime_seconds=int(merged["maxRuntimeSeconds"]),
            max_cost_usd=float(merged["maxCostUsd"]),
            input_cost_per_million=float(merged["inputCostPerMillionUsd"]),
            output_cost_per_million=float(merged["outputCostPerMillionUsd"]),
            candidates_per_pool=int(merged["candidatesPerPool"]),
            generation_model=str(merged["generationModel"] or ""),
            verification_model=str(merged["verificationModel"] or merged["generationModel"] or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "generationCalls": self.generation_calls,
            "verificationCalls": self.verification_calls,
            "retryReserve": self.retry_reserve,
            "maxRetriesPerPool": self.max_retries_per_pool,
            "retryBackoffSeconds": self.retry_backoff_seconds,
            "callTimeoutSeconds": self.call_timeout_seconds,
            "maxRuntimeSeconds": self.max_runtime_seconds,
            "maxCostUsd": self.max_cost_usd,
            "inputCostPerMillionUsd": self.input_cost_per_million,
            "outputCostPerMillionUsd": self.output_cost_per_million,
            "candidatesPerPool": self.candidates_per_pool,
            "generationModel": self.generation_model,
            "verificationModel": self.verification_model,
        }

    def first_pass_slots(self, cap: int) -> int:
        """Calls available for first attempts. Small budgets keep no reserve."""
        reserve = self.retry_reserve if self.max_retries_per_pool and cap > self.retry_reserve + 1 else 0
        return max(0, cap - reserve)

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_cost_per_million + output_tokens * self.output_cost_per_million) / 1_000_000


class BudgetExhausted(RuntimeError):
    pass


@dataclass
class CallRecord:
    kind: str
    pool: str
    retry: bool
    ok: bool
    seconds: float
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    error: str = ""


@dataclass
class BudgetLedger:
    """Run-time accounting with reserved first attempts and hard caps."""

    budget: Budget
    clock: Callable[[], float] = time.monotonic
    records: list[CallRecord] = field(default_factory=list)
    reserved: dict[str, set[str]] = field(default_factory=lambda: {"generation": set(), "verification": set()})
    used: dict[str, int] = field(default_factory=lambda: {"generation": 0, "verification": 0})
    retries: dict[tuple[str, str], int] = field(default_factory=dict)
    started: float = 0.0
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self) -> None:
        self.started = self.clock()

    def cap(self, kind: str) -> int:
        return self.budget.generation_calls if kind == "generation" else self.budget.verification_calls

    def reserve(self, pool: str, category: str) -> None:
        if needs_generation(category):
            self.reserved["generation"].add(pool)
        if needs_verification(category):
            self.reserved["verification"].add(pool)

    def release(self, pool: str, kind: str | None = None) -> None:
        with self._lock:
            for name, pools in self.reserved.items():
                if kind is None or kind == name:
                    pools.discard(pool)

    @property
    def elapsed(self) -> float:
        return self.clock() - self.started

    @property
    def spent(self) -> float:
        return sum(record.cost_usd for record in list(self.records))

    def limit_reason(self) -> str | None:
        if self.elapsed >= self.budget.max_runtime_seconds:
            return "runtime-limit"
        records = list(self.records)
        projected = max((record.cost_usd for record in records), default=0.0)
        in_flight = max(0, sum(self.used.values()) - len(records))
        if self.spent + projected * (in_flight + 1) > self.budget.max_cost_usd or self.spent >= self.budget.max_cost_usd:
            return "cost-limit"
        return None

    def blocked(self, kind: str, pool: str, *, retry: bool = False) -> str | None:
        reason = self.limit_reason()
        if reason:
            return reason
        remaining = self.cap(kind) - self.used[kind]
        if remaining <= 0:
            return f"{kind}-budget-exhausted"
        if retry or pool not in self.reserved[kind]:
            if self.retries.get((kind, pool), 0) >= self.budget.max_retries_per_pool:
                return "retry-limit"
            if remaining - len(self.reserved[kind] - {pool}) <= 0:
                return f"{kind}-reserved-for-first-pass"
        return None

    def acquire(self, kind: str, pool: str, *, retry: bool = False) -> None:
        with self._lock:
            self._acquire(kind, pool, retry)

    def _acquire(self, kind: str, pool: str, retry: bool) -> None:
        reason = self.blocked(kind, pool, retry=retry)
        if reason:
            raise BudgetExhausted(reason)
        if retry or pool not in self.reserved[kind]:
            self.retries[(kind, pool)] = self.retries.get((kind, pool), 0) + 1
        self.reserved[kind].discard(pool)
        self.used[kind] += 1

    def record(self, kind: str, pool: str, *, retry: bool, ok: bool, seconds: float,
               input_tokens: int = 0, output_tokens: int = 0, error: str = "") -> None:
        self.records.append(CallRecord(kind, pool, retry, ok, round(seconds, 2), input_tokens, output_tokens,
                                       self.budget.cost(input_tokens, output_tokens), error[:200]))

    def summary(self) -> dict[str, Any]:
        per_pool: dict[str, dict[str, Any]] = {}
        for record in self.records:
            row = per_pool.setdefault(record.pool, {"generation": 0, "verification": 0, "tokens": 0, "costUsd": 0.0, "seconds": 0.0})
            row[record.kind] += 1
            row["tokens"] += record.input_tokens + record.output_tokens
            row["costUsd"] = round(row["costUsd"] + record.cost_usd, 6)
            row["seconds"] = round(row["seconds"] + record.seconds, 2)
        return {
            "generationCap": self.budget.generation_calls,
            "verificationCap": self.budget.verification_calls,
            "generationUsed": self.used["generation"],
            "verificationUsed": self.used["verification"],
            "failedCalls": sum(1 for r in self.records if not r.ok),
            "retriedCalls": sum(1 for r in self.records if r.retry),
            "timeouts": sum(1 for r in self.records if "timeout" in r.error.lower() or "timed out" in r.error.lower()),
            "inputTokens": sum(r.input_tokens for r in self.records),
            "outputTokens": sum(r.output_tokens for r in self.records),
            "costUsd": round(self.spent, 6),
            "runtimeSeconds": round(self.elapsed, 1),
            "perPool": per_pool,
            "calls": [asdict(r) for r in self.records],
        }


# ---------------------------------------------------------------- planning


@dataclass
class PoolState:
    category: str
    language: str
    available: int = 0
    unseen: int = 0
    quizzes: int = 0
    minimum: int = 6
    target: int = 12
    maximum: int = 24
    demand: float = 0.0
    last_attempt: datetime | None = None
    last_success: datetime | None = None
    consecutive_failures: int = 0
    in_progress: bool = False
    blocked: str | None = None
    # Oldest already-seen cards that may make way for fresh ones.
    rotatable: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.category}:{self.language}"


@dataclass
class PlannedPool:
    state: PoolState
    generate: bool
    reason: str
    count: int = 0
    quiz_target: int = 0
    poll_target: int = 0
    tier: int = 9
    rotate: list[str] = field(default_factory=list)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def mix_for(state: PoolState, count: int, cfg: dict[str, Any]) -> tuple[int, int]:
    if state.category in POLL_ONLY:
        return 0, count
    if state.category in DETERMINISTIC or state.category == "general-knowledge":
        return count, 0
    share = float(cfg["quizShare"])
    if state.category == "mythology":
        share = max(share, 0.75)
    quizzes = round(count * share)
    missing = max(0, int(cfg["minQuizzesPerPool"]) - state.quizzes)
    quizzes = max(quizzes, min(count, missing))
    if count >= 3:
        quizzes = min(max(quizzes, 1), count - 1 if state.category != "mythology" or missing < count else count)
    return quizzes, count - quizzes


def cooldown_for(failures: int, base_hours: float, cfg: dict[str, Any]) -> timedelta:
    """Backoff after unproductive runs, capped so a pool is never starved."""
    if failures <= 0:
        return timedelta(0)
    hours = min(float(cfg["maxCooldownHours"]), max(1.0, base_hours) * (2 ** (failures - 1)))
    return timedelta(hours=hours) - timedelta(minutes=10)


def decide_pool(state: PoolState, cfg: dict[str, Any], *, now: datetime, batch: int = 4,
                cooldown_hours: float = 4, ignore_cooldown: bool = False, forced: bool = False) -> PlannedPool:
    cfg = {**DEFAULT_BUDGET, **cfg}
    if state.blocked:
        return PlannedPool(state, False, state.blocked)
    if state.category in UNSUPPORTED:
        return PlannedPool(state, False, UNSUPPORTED[state.category])
    if state.in_progress:
        return PlannedPool(state, False, "generation-in-progress")
    room = state.maximum - state.available
    min_unseen = int(cfg["minUnseen"])
    # A full pool of already-seen cards would otherwise never refresh again.
    spare = len(state.rotatable) if state.unseen < min_unseen and cfg.get("rotateSeenCards", True) else 0
    if room + spare <= 0:
        return PlannedPool(state, False, "inventory-at-maximum")
    wants_quiz = needs_verification(state.category) and state.quizzes < int(cfg["minQuizzesPerPool"])
    gap = max(0, state.target - state.available)
    if state.available < state.minimum:
        reason, tier = "below-minimum", 0
    elif state.unseen == 0:
        reason, tier = "zero-unseen", 0
    elif state.unseen < min_unseen:
        reason, tier = "insufficient-unseen", 1
    elif gap > 0:
        reason, tier = "below-target", 2
    elif wants_quiz:
        reason, tier = "missing-verified-quizzes", 2
    elif forced:
        reason, tier = "manual-refresh", 3
    else:
        return PlannedPool(state, False, "inventory-healthy")

    last = _aware(state.last_attempt)
    if not ignore_cooldown and last is not None:
        wait = cooldown_for(state.consecutive_failures, cooldown_hours, cfg)
        if state.consecutive_failures == 0 and tier >= 2:
            wait = timedelta(hours=min(cooldown_hours, 4)) - timedelta(minutes=10)
        if wait > timedelta(0) and now - last < wait:
            return PlannedPool(state, False, "cooldown-after-unproductive-run" if state.consecutive_failures else "cooldown")

    # A model call costs about the same for one card or four, so fill the batch.
    count = min(batch, room + spare)
    rotate = state.rotatable[: max(0, count - max(0, room))]
    quizzes, polls = mix_for(state, count, cfg)
    if reason == "missing-verified-quizzes":
        quizzes, polls = count, 0
    return PlannedPool(state, True, reason, count, quizzes, polls, tier, rotate)


def _hours_since(value: datetime | None, now: datetime) -> float:
    value = _aware(value)
    return 1e6 if value is None else max(0.0, (now - value).total_seconds() / 3600)


def select_pools(plans: list[PlannedPool], budget: Budget, cfg: dict[str, Any], *, now: datetime,
                 ) -> tuple[list[PlannedPool], list[dict[str, str]]]:
    """Choose pools within both budgets, balancing urgency, rotation and language."""
    cfg = {**DEFAULT_BUDGET, **cfg}
    starvation = float(cfg["starvationHours"])
    newest = min((_hours_since(plan.state.last_attempt, now) for plan in plans), default=0.0)

    def order(plan: PlannedPool) -> tuple:
        waited = _hours_since(plan.state.last_attempt, now)
        since_success = _hours_since(plan.state.last_success, now)
        # A pool passed over while others were served moves ahead of fresher urgent pools.
        starved = waited - newest >= starvation and plan.tier <= 2
        tier = -1 if starved else plan.tier
        if plan.state.consecutive_failures >= 3:
            tier += 2
        return (tier, -min(waited, 24 * 30) // 4, -min(since_success, 24 * 30) // 4, -plan.state.demand, plan.state.key)

    remaining = sorted((plan for plan in plans if plan.generate), key=order)
    gen_slots = budget.first_pass_slots(budget.generation_calls)
    ver_slots = budget.first_pass_slots(budget.verification_calls)
    chosen: list[PlannedPool] = []
    unclaimed: list[dict[str, str]] = []
    per_language: dict[str, int] = {}
    seen_categories: set[str] = set()

    def shortage(plan: PlannedPool) -> str | None:
        if needs_generation(plan.state.category) and gen_slots <= 0:
            return "generation-budget"
        if needs_verification(plan.state.category) and plan.quiz_target and ver_slots <= 0:
            return "verification-budget"
        return None

    while remaining:
        eligible = [plan for plan in remaining if shortage(plan) is None]
        if not eligible:
            break
        best_tier = order(eligible[0])[0]
        # Within nearby urgency, alternate languages and spread across categories.
        window = [plan for plan in eligible if order(plan)[0] <= max(best_tier, 0) + 1] or eligible
        pick = min(window, key=lambda plan: (
            per_language.get(plan.state.language, 0),
            plan.state.category in seen_categories,
            order(plan),
        ))
        remaining.remove(pick)
        chosen.append(pick)
        seen_categories.add(pick.state.category)
        per_language[pick.state.language] = per_language.get(pick.state.language, 0) + 1
        gen_slots -= 1 if needs_generation(pick.state.category) else 0
        ver_slots -= 1 if needs_verification(pick.state.category) and pick.quiz_target else 0

    for plan in remaining:
        unclaimed.append({"category": plan.state.category, "language": plan.state.language,
                          "reason": shortage(plan) or "model-budget", "need": plan.reason})
    for plan in plans:
        if not plan.generate:
            unclaimed.append({"category": plan.state.category, "language": plan.state.language, "reason": plan.reason})
    return chosen, unclaimed
