from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.modules.content.demand import (
    CATEGORIES,
    LANGUAGES,
    QUIZ_ONLY,
    DemandSignals,
    InventoryPolicy,
    InventorySnapshot,
    available_inventory,
    category_has_baseline,
    decide_generation,
    generation_job_slots,
    normalize_pool_allowlist,
    plan_generation,
    select_fair_jobs,
    split_model_call_budget,
    validate_generation_count,
)
from app.modules.feed.game_interests import game_matches_interests

NOW = datetime(2026, 12, 20, 7, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]


def snap(category: str, language: str, available: int, **kwargs) -> InventorySnapshot:
    return InventorySnapshot(
        category=category,
        language=language,
        active_eligible=available,
        unseen=kwargs.pop("unseen", available),
        **kwargs,
    )


def decide(category: str, language: str, available: int, signals: DemandSignals | None = None, **kwargs):
    return decide_generation(
        signals or DemandSignals(category=category),
        snap(category, language, available, **{k: v for k, v in kwargs.items() if k in {"unseen", "expired", "answered_trivia"}}),
        InventoryPolicy(),
        now=NOW,
        **{k: v for k, v in kwargs.items() if k not in {"unseen", "expired", "answered_trivia"}},
    )


def test_all_13_categories_keep_a_minimum_in_both_languages() -> None:
    assert len(CATEGORIES) == 13
    snapshots = [snap(category, language, 0) for category in CATEGORIES for language in LANGUAGES]
    decisions = [
        decide_generation(DemandSignals(category=item.category), item, InventoryPolicy(), now=NOW)
        for item in snapshots
    ]
    assert all(decision.generate and decision.reason == "below-minimum" for decision in decisions)
    planned = plan_generation(decisions, max_calls=40)
    hidden = {"maths", "math-puzzles", "word-puzzles"}
    visible = [item for item in snapshots if item.category not in hidden]
    assert category_has_baseline(planned, visible, {category: 6 for category in CATEGORIES})
    assert not any(decision.category in hidden for decision in planned)


def test_english_and_hindi_inventory_are_independent() -> None:
    english = decide("cricket", "en", 12)
    hindi = decide("cricket", "hi", 1)
    assert not english.generate
    assert hindi.generate
    assert hindi.language == "hi"


def test_high_demand_category_gets_higher_priority() -> None:
    high = decide("cricket", "en", 8, DemandSignals(category="cricket", selection_share=0.8, consumption_rate=0.8, engagement=0.8))
    low = decide("mythology", "en", 8, DemandSignals(category="mythology", selection_share=0.05))
    assert high.demand_score > low.demand_score


def test_low_demand_category_below_minimum_is_replenished() -> None:
    decision = decide("mythology", "hi", 1, DemandSignals(category="mythology", selection_share=0.0))
    assert decision.generate
    assert decision.reason == "below-minimum"
    planned = plan_generation([decision], max_calls=1)
    assert planned == [decision]


def test_healthy_inventory_skips_generation() -> None:
    decision = decide("cricket", "en", 12, unseen=10)
    assert not decision.generate
    assert decision.reason == "inventory-healthy"


def test_expired_inventory_triggers_replenishment() -> None:
    decision = decide("football", "en", 7, expired=8, unseen=6)
    assert decision.generate
    assert decision.reason == "expired-inventory"


def test_new_trend_can_trigger_generation() -> None:
    decision = decide(
        "bollywood",
        "en",
        8,
        DemandSignals(category="bollywood", new_trends=1, fresh_trends=2),
        unseen=8,
    )
    assert decision.generate
    assert decision.reason == "new-trend"


def test_answered_trivia_is_not_counted_as_available_inventory() -> None:
    snapshot = snap("general-knowledge", "en", 8, answered_trivia=6)
    assert available_inventory(snapshot) == 2
    decision = decide_generation(
        DemandSignals(category="general-knowledge"),
        snapshot,
        InventoryPolicy(),
        now=NOW,
    )
    assert decision.generate
    assert decision.reason == "below-minimum"


def test_selected_categories_remain_feed_eligibility() -> None:
    source = (ROOT / "backend" / "app" / "modules" / "feed" / "service.py").read_text(encoding="utf-8")
    assert "moment.category_id in interests" in source
    assert "moments = loaded" in source
    assert "demand_score" not in source


def test_aggregate_demand_does_not_change_game_interest_filter() -> None:
    assert game_matches_interests("guess_cricket", "quiz", {"cricket"})
    assert not game_matches_interests("guess_mythology", "quiz", {"cricket"})


def test_quiz_only_categories_stay_quiz_only() -> None:
    assert QUIZ_ONLY == {"word-puzzles", "math-puzzles", "maths"}
    for category in QUIZ_ONLY:
        assert decide(category, "en", 0).quiz_only
    publication = (ROOT / "backend" / "app" / "modules" / "content" / "publication.py").read_text(encoding="utf-8")
    assert "This category accepts quiz content only." in publication


def test_generation_failure_does_not_retire_live_content() -> None:
    source = (ROOT / "scripts" / "refresh_feed_content.py").read_text(encoding="utf-8")
    assert "acknowledged_pools = {" in source
    assert "key in acknowledged_pools" in source
    assert "def finish_records(" in source


def test_generation_plan_reserves_a_fact_check_call_for_each_claimed_pool() -> None:
    assert split_model_call_budget(12) == (6, 6)
    assert split_model_call_budget(3) == (1, 2)
    assert split_model_call_budget(1) == (1, 0)
    assert generation_job_slots(12) == 6
    assert generation_job_slots(1) == 1
    assert generation_job_slots(0) == 0
    source = (ROOT / "backend" / "app" / "modules" / "content" / "inventory.py").read_text(encoding="utf-8")
    assert "select_fair_jobs(ordered, generation_job_slots(budget))" in source
    assert '"generationCallBudget": generation_budget' in source
    assert '"verificationCallBudget": verification_budget' in source
    assert '"unclaimedPools"' in source


def test_generation_limit_and_cooldown() -> None:
    decisions = [decide(category, language, 0) for category in CATEGORIES for language in LANGUAGES]
    assert len(plan_generation(decisions, max_calls=5)) == 2
    assert len(plan_generation(decisions, max_calls=12)) == 6
    cooled = decide(
        "kpop",
        "en",
        8,
        DemandSignals(category="kpop", new_trends=0, stale_topics=1),
        unseen=8,
        last_generated_at=NOW - timedelta(hours=1),
        inventory_at_last_generation=8,
    )
    assert not cooled.generate
    assert cooled.reason == "cooldown"
    released = decide(
        "kpop",
        "en",
        8,
        DemandSignals(category="kpop", new_trends=0, stale_topics=1),
        unseen=8,
        last_generated_at=NOW - timedelta(hours=1),
        inventory_at_last_generation=8,
        ignore_cooldown=True,
    )
    assert released.generate


def test_concurrent_generation_is_skipped_while_a_job_is_running() -> None:
    decision = decide("cricket", "en", 0, generation_in_progress=True)
    assert not decision.generate
    assert decision.reason == "generation-in-progress"
    migration = (ROOT / "supabase" / "migrations" / "0020_demand_inventory.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS min_inventory" in migration
    assert "DROP TABLE" not in migration.upper()


def test_refresh_runs_every_four_hours() -> None:
    workflow = (ROOT / ".github" / "workflows" / "refresh-feed-content.yml").read_text(encoding="utf-8")
    active = "\n".join(line for line in workflow.splitlines() if not line.lstrip().startswith("#"))
    assert "schedule:" in active
    assert 'cron: "0 */4 * * *"' in active
    assert "extra+=(--scheduled)" in active
    assert "workflow_dispatch:" in active
    assert "pools:" in active
    assert "ignore_cooldown:" in active
    assert "uv sync --project backend" in workflow
    assert "uv run --project backend python -u scripts/refresh_feed_content.py" in workflow
    refresh = (ROOT / "scripts" / "refresh_feed_content.py").read_text(encoding="utf-8")
    assert 'plan_body: dict[str, Any] = {"maxCalls": min(min(limits), MAX_MODEL_CALLS_PER_RUN)} if limits else {}' in refresh
    assert "allowlistApplied" in refresh


def test_pool_allowlist_and_count_policy() -> None:
    allowlist = normalize_pool_allowlist("maths:en,kpop:hi")
    assert allowlist == frozenset({("maths", "en"), ("kpop", "hi")})
    eight = normalize_pool_allowlist(
        "mythology:en,kpop:hi,math-puzzles:en,math-puzzles:hi,"
        "word-puzzles:en,word-puzzles:hi,maths:en,maths:hi"
    )
    assert eight is not None and len(eight) == 8
    try:
        normalize_pool_allowlist("cricket:en,not-a-category:en")
        raise AssertionError("unknown pool accepted")
    except ValueError:
        pass
    crowded = [decide(category, language, 0) for category in CATEGORIES for language in LANGUAGES]
    fair = select_fair_jobs([decision for decision in crowded if decision.category not in {"maths", "math-puzzles", "word-puzzles"}], 12)
    assert len({decision.category for decision in fair}) == 10
    validate_generation_count(available=0, count=4, policy=InventoryPolicy())
    try:
        validate_generation_count(available=0, count=5, policy=InventoryPolicy())
        raise AssertionError("oversized batch accepted")
    except ValueError:
        pass
    try:
        validate_generation_count(available=20, count=5, policy=InventoryPolicy())
        raise AssertionError("count above max inventory accepted")
    except ValueError:
        pass
