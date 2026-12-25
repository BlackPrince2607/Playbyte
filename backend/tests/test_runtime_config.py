from app.modules.feed.availability import category_available, game_available
from app.modules.runtime_config.defaults import default_config
from app.modules.runtime_config.store import current_config, public_config, reset_runtime_config_cache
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
