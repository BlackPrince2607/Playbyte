"""Aggregate demand and per-language inventory decisions for shared content generation.

Individual category selections decide feed eligibility. These aggregates only decide
how much shared content to generate for a category and language.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

CATEGORIES = (
    "bollywood",
    "mythology",
    "tv-serials",
    "cricket",
    "indian-foods",
    "football",
    "general-knowledge",
    "kpop",
    "boys-girls",
    "math-puzzles",
    "memory-games",
    "word-puzzles",
    "maths",
)
LANGUAGES = ("en", "hi")
QUIZ_ONLY = frozenset({"word-puzzles", "math-puzzles", "maths"})

# Approximate gpt-4o-mini cost for one category/language generation call.
ESTIMATED_COST_PER_CALL_USD = 0.01
# Rotate across 26 category/language pools while limiting spend per refresh.
MAX_MODEL_CALLS_PER_RUN = 12


def split_model_call_budget(model_call_budget: int) -> tuple[int, int]:
    """Split one run budget into explicit generation and verification caps.

    A knowledge pool needs one generation call and may need one fact-check call.
    The two caps are independent so verification cannot consume a later pool's
    generation slot, and generation retries cannot consume verification capacity.
    """
    budget = max(0, int(model_call_budget))
    if budget <= 1:
        return budget, 0
    generation = budget // 2
    return generation, budget - generation


def generation_job_slots(model_call_budget: int) -> int:
    """Claim only as many pools as both budgets can serve."""
    generation, verification = split_model_call_budget(model_call_budget)
    if verification <= 0:
        return generation
    return min(generation, verification)


# Keep each generation request small so quality checks can reject weak candidates safely.
MAX_BATCH_PER_CALL = 4


@dataclass(frozen=True)
class InventoryPolicy:
    min_inventory: int = 6
    target_inventory: int = 12
    max_inventory: int = 24
    generation_batch_size: int = 4
    category_priority: float = 1.0
    cooldown_hours: int = 4


@dataclass
class InventorySnapshot:
    category: str
    language: str
    active_eligible: int = 0
    expired: int = 0
    exposed: int = 0
    unseen: int = 0
    answered_trivia: int = 0
    active_polls: int = 0
    evergreen: int = 0
    fresh: int = 0
    game_items: int = 0
    game_exposed: int = 0
    live: int = 0
    unexpired: int = 0
    drafts: int = 0
    review_holds: int = 0
    consumed: int = 0


@dataclass
class DemandSignals:
    category: str
    selected_users: int = 0
    active_users: int = 0
    selection_share: float = 0.0
    consumption_rate: float = 0.0
    poll_participation: float = 0.0
    trivia_completion: float = 0.0
    game_completion: float = 0.0
    recent_skips: int = 0
    engagement: float = 0.0
    fresh_trends: int = 0
    new_trends: int = 0
    stale_topics: int = 0


@dataclass
class GenerationDecision:
    category: str
    language: str
    generate: bool
    count: int
    priority: float
    demand_score: float
    reason: str
    quiz_only: bool
    estimated_cost_usd: float = 0.0
    inventory: dict = field(default_factory=dict)


def available_inventory(snapshot: InventorySnapshot) -> int:
    """Cards that can still serve as new content.

    Answered trivia is excluded. Active polls remain available, including for result viewing.
    """
    return max(0, snapshot.active_eligible - snapshot.answered_trivia)


def demand_score(signals: DemandSignals, snapshot: InventorySnapshot, policy: InventoryPolicy) -> float:
    available = available_inventory(snapshot)
    shortage = 0.0
    if policy.target_inventory > 0:
        shortage = max(0.0, (policy.target_inventory - available) / policy.target_inventory)
    unseen_shortage = 0.0
    if snapshot.active_eligible > 0:
        unseen_shortage = max(0.0, 1.0 - snapshot.unseen / snapshot.active_eligible)
    trend = min(1.0, signals.fresh_trends / 4) if signals.fresh_trends else 0.0
    score = (
        0.25 * min(1.0, signals.selection_share)
        + 0.30 * shortage
        + 0.15 * min(1.0, signals.consumption_rate)
        + 0.10 * min(1.0, signals.engagement)
        + 0.10 * trend
        + 0.10 * unseen_shortage
    )
    return round(score * max(policy.category_priority, 0.0), 4)


def decide_generation(
    signals: DemandSignals,
    snapshot: InventorySnapshot,
    policy: InventoryPolicy,
    *,
    now: datetime,
    last_generated_at: datetime | None = None,
    inventory_at_last_generation: int | None = None,
    generation_in_progress: bool = False,
    last_run_unproductive: bool = False,
    ignore_cooldown: bool = False,
    max_batch_per_call: int | None = None,
) -> GenerationDecision:
    available = available_inventory(snapshot)
    score = demand_score(signals, snapshot, policy)
    quiz_only = snapshot.category in QUIZ_ONLY
    base = dict(
        category=snapshot.category,
        language=snapshot.language,
        priority=score,
        demand_score=score,
        quiz_only=quiz_only,
        inventory={
            "available": available,
            "activeEligible": snapshot.active_eligible,
            "unseen": snapshot.unseen,
            "answeredTrivia": snapshot.answered_trivia,
        },
    )

    def skip(reason: str) -> GenerationDecision:
        return GenerationDecision(generate=False, count=0, reason=reason, **base)

    if generation_in_progress:
        return skip("generation-in-progress")
    if available >= policy.max_inventory:
        return skip("inventory-at-maximum")

    reason = ""
    if available < policy.min_inventory:
        reason = "below-minimum"
    elif signals.new_trends > 0 and available < policy.target_inventory:
        reason = "new-trend"
    elif signals.stale_topics > 0 and available < policy.target_inventory:
        reason = "stale-topic"
    elif snapshot.expired > 0 and available < policy.target_inventory and available <= policy.min_inventory + 1:
        reason = "expired-inventory"
    elif signals.selection_share >= 0.4 and score >= 0.45 and available < policy.target_inventory:
        reason = "demand-increase"
    elif snapshot.unseen < max(1, policy.min_inventory // 2) and available < policy.target_inventory:
        reason = "insufficient-unseen"
    elif available < policy.target_inventory:
        # Refill toward the target before the pool falls to its minimum.
        reason = "below-target"

    if not reason:
        if available >= policy.min_inventory:
            return skip("inventory-healthy")
        reason = "below-minimum"

    below_minimum = available < policy.min_inventory
    # Empty and critically underfilled pools must recover immediately. Cooldowns
    # still apply once a pool has reached its minimum inventory.
    skip_cooldown = ignore_cooldown or below_minimum

    if not skip_cooldown and last_generated_at is not None and last_run_unproductive:
        # The previous attempt published nothing, usually because candidates failed
        # verification or quality checks. Wait for the next four-hour refresh instead
        # of paying for another attempt that is likely to fail the same way.
        last = last_generated_at if last_generated_at.tzinfo else last_generated_at.replace(tzinfo=UTC)
        if now - last < timedelta(minutes=230):
            return skip("cooldown-after-unproductive-run")

    if not skip_cooldown and last_generated_at is not None and reason not in {"below-minimum", "new-trend"}:
        last = last_generated_at if last_generated_at.tzinfo else last_generated_at.replace(tzinfo=UTC)
        wait = policy.cooldown_hours
        if reason == "below-target":
            # Refill below target on the next four-hour refresh.
            wait = min(wait, 4)
        if now - last < timedelta(hours=wait) - timedelta(minutes=10):
            unchanged = inventory_at_last_generation is None or abs(available - inventory_at_last_generation) <= 1
            if unchanged:
                return skip("cooldown")

    gap = max(0, policy.target_inventory - available)
    batch_cap = MAX_BATCH_PER_CALL if max_batch_per_call is None else max(1, int(max_batch_per_call))
    batch = min(batch_cap, max(policy.generation_batch_size, min(batch_cap, gap)))
    count = min(batch, gap, max(0, policy.max_inventory - available), batch_cap)
    if available < policy.min_inventory:
        count = max(count, min(batch, policy.min_inventory - available, batch_cap))
    if count <= 0:
        return skip("inventory-healthy")
    if reason == "demand-increase" and signals.selection_share >= 0.4:
        count = min(policy.max_inventory - available, batch_cap, max(count, policy.generation_batch_size))
    return GenerationDecision(
        generate=True,
        count=count,
        reason=reason,
        estimated_cost_usd=ESTIMATED_COST_PER_CALL_USD,
        **base,
    )


def withhold_hidden_generation(
    decisions: list[GenerationDecision],
    hidden_categories: set[str] | frozenset[str],
    *,
    allow_hidden: bool = False,
) -> list[GenerationDecision]:
    """Keep hidden categories out of the default generation budget.

    Empty hidden pools otherwise sort as below-minimum and occupy every run.
    An explicit pool allowlist can still request them.
    """
    if allow_hidden or not hidden_categories:
        return decisions
    withheld: list[GenerationDecision] = []
    for decision in decisions:
        if decision.category in hidden_categories and decision.generate:
            decision.generate = False
            decision.count = 0
            decision.reason = "category-hidden"
            decision.estimated_cost_usd = 0.0
        withheld.append(decision)
    return withheld


def select_fair_jobs(decisions: list[GenerationDecision], max_calls: int) -> list[GenerationDecision]:
    """Give each category one call before any category receives a second language slot."""
    remaining = [decision for decision in decisions if decision.generate]
    planned: list[GenerationDecision] = []
    seen_categories: set[str] = set()
    limit = max(0, max_calls)
    while remaining and len(planned) < limit:
        index = next((i for i, decision in enumerate(remaining) if decision.category not in seen_categories), None)
        if index is None:
            seen_categories.clear()
            index = 0
        pick = remaining.pop(index)
        planned.append(pick)
        seen_categories.add(pick.category)
    return planned


def plan_generation(
    decisions: list[GenerationDecision],
    *,
    max_calls: int = MAX_MODEL_CALLS_PER_RUN,
    include_hidden: bool = False,
) -> list[GenerationDecision]:
    """Bound model usage. Categories below minimum are kept ahead of optional demand work."""
    from app.modules.feed.availability import disabled_category_slugs

    withhold_hidden_generation(decisions, disabled_category_slugs(), allow_hidden=include_hidden)
    wanted = [decision for decision in decisions if decision.generate]
    wanted.sort(
        key=lambda decision: (
            0 if decision.reason == "below-minimum" else 1,
            -decision.priority,
            decision.category,
            decision.language,
        )
    )
    return select_fair_jobs(wanted, generation_job_slots(max_calls))


def normalize_pool_allowlist(pools: Any) -> frozenset[tuple[str, str]] | None:
    """Return a category/language allowlist, or None when every eligible pool may be claimed."""
    if pools is None:
        return None
    if isinstance(pools, str):
        items: list[Any] = [part.strip() for part in pools.split(",") if part.strip()]
    elif isinstance(pools, list):
        items = pools
    else:
        raise ValueError("pools must be a list of category/language pairs")
    if not items:
        raise ValueError("pools allowlist cannot be empty")
    allowlist: set[tuple[str, str]] = set()
    for item in items:
        if isinstance(item, str):
            raw = item.replace("/", ":")
            if raw.count(":") != 1:
                raise ValueError(f"Invalid generation pool: {item}")
            category, language = raw.split(":", 1)
        elif isinstance(item, dict):
            category = str(item.get("category") or "")
            language = str(item.get("language") or "")
        else:
            raise ValueError(f"Invalid generation pool: {item}")
        category = category.strip()
        language = language.strip().lower()
        if category not in CATEGORIES or language not in LANGUAGES:
            raise ValueError(f"Unknown generation pool: {category}/{language}")
        allowlist.add((category, language))
    return frozenset(allowlist)


def validate_generation_count(
    *,
    available: int,
    count: int,
    policy: InventoryPolicy,
    max_batch_per_call: int | None = None,
) -> None:
    """Reject a claimed count that inventory policy cannot accept."""
    if type(count) is not int or count < 1:
        raise ValueError("Generation count must be a positive integer")
    batch_cap = MAX_BATCH_PER_CALL if max_batch_per_call is None else max(1, int(max_batch_per_call))
    if count > batch_cap:
        raise ValueError(f"Generation count cannot exceed {batch_cap}")
    if available < 0:
        raise ValueError("Available inventory cannot be negative")
    if available >= policy.max_inventory:
        raise ValueError("Pool is already at maximum inventory")
    if available + count > policy.max_inventory:
        raise ValueError("Requested count would exceed maximum inventory")
    if available >= policy.target_inventory and count > policy.generation_batch_size:
        raise ValueError("Requested count exceeds the policy batch for a pool already at target")


def category_has_baseline(decisions: list[GenerationDecision], snapshots: list[InventorySnapshot], minimums: dict[str, int]) -> bool:
    """True when every category and language is either stocked to its minimum or scheduled."""
    scheduled = {(decision.category, decision.language) for decision in decisions if decision.generate}
    for snapshot in snapshots:
        minimum = minimums.get(snapshot.category, 6)
        if available_inventory(snapshot) >= minimum:
            continue
        if (snapshot.category, snapshot.language) not in scheduled:
            return False
    return True
