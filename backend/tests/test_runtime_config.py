from app.modules.feed.availability import category_available, game_available
from app.modules.runtime_config.defaults import default_config
from app.modules.runtime_config.store import (
    current_config,
    public_config,
    reset_runtime_config_cache,
)
from app.modules.runtime_config.validate import RuntimeConfigError, validate_config


def setup_function() -> None:
    reset_runtime_config_cache()


def test_defaults_match_current_public_hides() -> None:
    cfg = current_config()
    assert set(cfg["visibility"]["disabledCategories"]) == {"maths", "math-puzzles", "word-puzzles"}
    assert cfg["flags"]["feedEnabled"] is True
    assert cfg["flags"]["dailyFeaturedEnabled"] is False
    assert cfg["generation"]["scheduleEnabled"] is False
    assert public_config()["feed"]["prefetchAhead"] == 8


def test_validate_rejects_unknown_sections_and_bad_inventory() -> None:
    try:
        validate_config({"unknown": {}})
        raise AssertionError("expected RuntimeConfigError")
    except RuntimeConfigError:
        pass
    bad = default_config()
    bad["inventory"]["minInventory"] = 20
    bad["inventory"]["targetInventory"] = 12
    try:
        validate_config(bad)
        raise AssertionError("expected RuntimeConfigError")
    except RuntimeConfigError:
        pass


def test_validate_accepts_partial_overlay() -> None:
    cfg = validate_config({"flags": {"dailyFeaturedEnabled": True}, "visibility": {"disabledGames": ["maze_garden"]}})
    assert cfg["flags"]["dailyFeaturedEnabled"] is True
    assert cfg["visibility"]["disabledGames"] == ["maze_garden"]
    assert cfg["quality"]["approveThreshold"] == 90


def test_game_disable_list_hides_a_single_game() -> None:
    from app.modules.runtime_config import store

    reset_runtime_config_cache()
    store._cache = validate_config({"visibility": {"disabledCategories": [], "disabledGames": ["guess_cricket"]}})
    store._cache_source = "database"
    store._cache_loaded_at = 10**9
    assert game_available("guess_cricket", "guess") is False
    assert game_available("tap_rush", "tap") is True
    assert category_available("cricket") is True
    reset_runtime_config_cache()


def test_max_batch_per_call_caps_generation_count() -> None:
    from datetime import UTC, datetime

    from app.modules.content.demand import (
        DemandSignals,
        InventoryPolicy,
        InventorySnapshot,
        decide_generation,
    )
    from app.modules.runtime_config import store

    reset_runtime_config_cache()
    cfg = default_config()
    cfg["generation"]["maxBatchPerCall"] = 3
    store._cache = validate_config(cfg)
    store._cache_source = "database"
    store._cache_loaded_at = 10**9
    decision = decide_generation(
        DemandSignals(category="maths"),
        InventorySnapshot(category="maths", language="en", active_eligible=0),
        InventoryPolicy(),
        now=datetime(2026, 12, 25, tzinfo=UTC),
        max_batch_per_call=current_config()["generation"]["maxBatchPerCall"],
    )
    assert decision.generate
    assert decision.count == 3
    reset_runtime_config_cache()


def test_runtime_difficulty_overlays_game_start_level() -> None:
    from types import SimpleNamespace

    from app.modules.feed.service import serialize_game
    from app.modules.games.service import catalog_entry
    from app.modules.runtime_config import store
    from app.modules.runtime_config.difficulty import apply_runtime_game_config

    reset_runtime_config_cache()
    cfg = default_config()
    cfg["games"]["defaultDifficulty"] = "easy"
    cfg["games"]["difficultyByGame"] = {"guess_flag": "hard"}
    store._cache = validate_config(cfg)
    store._cache_source = "database"
    store._cache_loaded_at = 10**9
    overlaid = apply_runtime_game_config("guess_flag", {"engine": "guess"})
    assert overlaid["runtimeDifficulty"] == "hard"
    assert overlaid["difficulty"]["start"] == 0.7
    game = SimpleNamespace(
        key="tap_rush",
        title="t",
        blurb="b",
        config={},
        engine="tap",
        variation="classic",
        config_version=1,
        score_direction="higher_is_better",
    )
    assert catalog_entry(game)["config"]["difficulty"]["start"] == 0.2
    assert serialize_game(game)["config"]["runtimeDifficulty"] == "easy"
    reset_runtime_config_cache()


def test_quality_threshold_and_duplicate_similarity_follow_runtime_config() -> None:
    from app.modules.content.duplicates import PublishedPrompt, duplicate_reason
    from app.modules.content.quality import Candidate, evaluate_candidate
    from app.modules.runtime_config import store

    reset_runtime_config_cache()
    cfg = default_config()
    cfg["quality"]["approveThreshold"] = 99
    cfg["quality"]["reviewThreshold"] = 98
    cfg["duplicates"]["nearSimilarity"] = 0.2
    store._cache = validate_config(cfg)
    store._cache_source = "database"
    store._cache_loaded_at = 10**9
    candidate = Candidate(
        prompt="If the last metro left without you, what would you do?",
        options=[
            {"label": "Book a cab and go home", "isCorrect": False},
            {"label": "Call a friend nearby", "isCorrect": False},
        ],
        category="boys-girls",
        content_format="poll",
        tags=["poll"],
    )
    from app.modules.content.quality import configured_thresholds
    from app.modules.feed.ranking import mix_cycle

    result = evaluate_candidate(candidate)
    assert configured_thresholds().approve == 99
    if result.overall_score < 99:
        assert result.outcome != "approved"
    reason = duplicate_reason(
        prompt="metro left without you tonight?",
        language="en",
        concept=None,
        topic_id=None,
        history=[
            PublishedPrompt(
                prompt="If the last metro left without you, what would you do?",
                language="en",
            )
        ],
    )
    assert reason in {"near-duplicate", "exact-duplicate", "topic-duplicate"}
    cfg["feed"]["mixCycle"] = ["poll", "quiz", "game"]
    store._cache = validate_config(cfg)
    assert mix_cycle() == ("poll", "quiz", "game")
    reset_runtime_config_cache()


def test_runtime_inventory_targets_drive_planner_policy() -> None:
    from types import SimpleNamespace

    from app.modules.content.inventory import _policy
    from app.modules.runtime_config import store

    reset_runtime_config_cache()
    cfg = default_config()
    cfg["inventory"]["minInventory"] = 8
    cfg["inventory"]["targetInventory"] = 16
    cfg["inventory"]["maxInventory"] = 24
    store._cache = validate_config(cfg)
    store._cache_source = "database"
    store._cache_loaded_at = 10**9
    policy = _policy(
        SimpleNamespace(
            min_inventory=6,
            target_inventory=12,
            max_inventory=24,
            generation_batch_size=4,
            category_priority=1.5,
            cooldown_hours=4,
        )
    )
    assert (policy.min_inventory, policy.target_inventory, policy.max_inventory) == (8, 16, 24)
    assert policy.category_priority == 1.5
    reset_runtime_config_cache()


def test_runtime_config_can_pause_one_category_language_pool() -> None:
    cfg = validate_config({
        "generation": {"disabledPools": ["word-puzzles:hi", "maths:en"]}
    })
    assert cfg["generation"]["disabledPools"] == ["maths:en", "word-puzzles:hi"]


def test_runtime_config_rejects_unknown_disabled_generation_pool() -> None:
    try:
        validate_config({"generation": {"disabledPools": ["not-a-category:fr"]}})
        raise AssertionError("expected RuntimeConfigError")
    except RuntimeConfigError:
        pass


def test_generation_budget_and_schedule_defaults_match_feed_policy() -> None:
    cfg = default_config()
    assert cfg["generation"]["maxBatchPerCall"] == 4
    assert cfg["generation"]["maxModelCallsPerRun"] == 12
    assert cfg["generation"]["scheduleCron"] == "0 */4 * * *"


def test_generation_budget_clamps_legacy_values_to_feed_policy() -> None:
    cfg = default_config()
    cfg["generation"]["maxBatchPerCall"] = 8
    cfg["generation"]["maxModelCallsPerRun"] = 24
    cfg["inventory"]["generationBatchSize"] = 10

    validated = validate_config(cfg)

    assert validated["generation"]["maxBatchPerCall"] == 4
    assert validated["generation"]["maxModelCallsPerRun"] == 12
    assert validated["inventory"]["generationBatchSize"] == 4


def test_generation_budget_still_rejects_invalid_types_and_values_below_minimum() -> None:
    for section, key, value in (
        ("generation", "maxBatchPerCall", 0),
        ("generation", "maxModelCallsPerRun", -1),
        ("inventory", "generationBatchSize", 0),
        ("generation", "maxBatchPerCall", True),
        ("generation", "maxModelCallsPerRun", "12"),
    ):
        cfg = default_config()
        cfg[section][key] = value
        try:
            validate_config(cfg)
            raise AssertionError(f"expected RuntimeConfigError for {section}.{key}")
        except RuntimeConfigError:
            pass

def test_schedule_cron_must_have_five_fields() -> None:
    cfg = default_config()
    cfg["generation"]["scheduleCron"] = "hourly"
    try:
        validate_config(cfg)
        raise AssertionError("expected RuntimeConfigError")
    except RuntimeConfigError:
        pass
    assert default_config()["generation"]["scheduleEnabled"] is False
