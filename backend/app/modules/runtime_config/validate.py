"""Validate and normalise a runtime config document."""

from __future__ import annotations

import re
from typing import Any

from app.modules.runtime_config.defaults import default_config

ALLOWED_MIX = ("quiz", "game", "poll")
ALLOWED_LANG = ("en", "hi")
ALLOWED_DIFFICULTY = ("easy", "normal", "hard")


class RuntimeConfigError(ValueError):
    """Raised when a config document cannot be applied."""


def _bool(value: Any, label: str) -> bool:
    if isinstance(value, bool):
        return value
    raise RuntimeConfigError(f"{label} must be true or false")


def _int(value: Any, label: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeConfigError(f"{label} must be an integer")
    if value < minimum or value > maximum:
        raise RuntimeConfigError(f"{label} must be between {minimum} and {maximum}")
    return value


def _capped_int(value: Any, label: str, *, minimum: int, maximum: int) -> int:
    """Apply a hard safety cap while remaining compatible with older stored configs."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeConfigError(f"{label} must be an integer")
    if value < minimum:
        raise RuntimeConfigError(f"{label} must be at least {minimum}")
    return min(value, maximum)


def _float(value: Any, label: str, *, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RuntimeConfigError(f"{label} must be a number")
    number = float(value)
    if number < minimum or number > maximum:
        raise RuntimeConfigError(f"{label} must be between {minimum} and {maximum}")
    return number


def _str_list(value: Any, label: str, *, allowed: tuple[str, ...] | None = None) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise RuntimeConfigError(f"{label} must be a list of strings")
    cleaned = [item.strip() for item in value if item.strip()]
    if allowed is not None:
        unknown = [item for item in cleaned if item not in allowed]
        if unknown:
            raise RuntimeConfigError(f"{label} contains unknown values: {', '.join(unknown)}")
    return cleaned


def _merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def validate_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise RuntimeConfigError("Config must be an object")
    unknown = set(raw) - set(default_config())
    if unknown:
        raise RuntimeConfigError(f"Unknown config sections: {', '.join(sorted(unknown))}")
    cfg = _merge(default_config(), raw)

    flags = cfg["flags"]
    for key in default_config()["flags"]:
        flags[key] = _bool(flags.get(key), f"flags.{key}")

    vis = cfg["visibility"]
    vis["disabledCategories"] = _str_list(vis.get("disabledCategories"), "visibility.disabledCategories")
    vis["disabledGames"] = _str_list(vis.get("disabledGames"), "visibility.disabledGames")

    feed = cfg["feed"]
    feed["pageSize"] = _int(feed.get("pageSize"), "feed.pageSize", minimum=1, maximum=20)
    feed["maxPageSize"] = _int(feed.get("maxPageSize"), "feed.maxPageSize", minimum=1, maximum=20)
    if feed["pageSize"] > feed["maxPageSize"]:
        raise RuntimeConfigError("feed.pageSize cannot exceed feed.maxPageSize")
    cycle = _str_list(feed.get("mixCycle"), "feed.mixCycle", allowed=ALLOWED_MIX)
    if set(cycle) != set(ALLOWED_MIX) or len(cycle) != 3:
        raise RuntimeConfigError("feed.mixCycle must contain quiz, game and poll once each")
    feed["mixCycle"] = cycle
    feed["prefetchAhead"] = _int(feed.get("prefetchAhead"), "feed.prefetchAhead", minimum=1, maximum=20)
    feed["repeatGap"] = _int(feed.get("repeatGap"), "feed.repeatGap", minimum=1, maximum=100)
    feed["freshHours"] = _int(feed.get("freshHours"), "feed.freshHours", minimum=1, maximum=168)
    feed["cacheMaxItems"] = _int(feed.get("cacheMaxItems"), "feed.cacheMaxItems", minimum=5, maximum=80)
    feed["cacheMaxAgeHours"] = _int(feed.get("cacheMaxAgeHours"), "feed.cacheMaxAgeHours", minimum=1, maximum=48)

    quality = cfg["quality"]
    quality["approveThreshold"] = _float(quality.get("approveThreshold"), "quality.approveThreshold", minimum=1, maximum=100)
    quality["reviewThreshold"] = _float(quality.get("reviewThreshold"), "quality.reviewThreshold", minimum=1, maximum=100)
    if quality["reviewThreshold"] > quality["approveThreshold"]:
        raise RuntimeConfigError("quality.reviewThreshold cannot exceed quality.approveThreshold")
    weights = quality.get("weights")
    if not isinstance(weights, dict):
        raise RuntimeConfigError("quality.weights must be an object")
    cleaned_weights: dict[str, float] = {}
    for key in default_config()["quality"]["weights"]:
        cleaned_weights[key] = _float(weights.get(key, default_config()["quality"]["weights"][key]), f"quality.weights.{key}", minimum=0, maximum=1)
    if sum(cleaned_weights.values()) <= 0:
        raise RuntimeConfigError("quality.weights must sum to more than 0")
    quality["weights"] = cleaned_weights

    dup = cfg["duplicates"]
    dup["nearSimilarity"] = _float(dup.get("nearSimilarity"), "duplicates.nearSimilarity", minimum=0.1, maximum=1)
    dup["topicSimilarity"] = _float(dup.get("topicSimilarity"), "duplicates.topicSimilarity", minimum=0.1, maximum=1)
    dup["gameNearSimilarity"] = _float(dup.get("gameNearSimilarity"), "duplicates.gameNearSimilarity", minimum=0.1, maximum=1)

    gen = cfg["generation"]
    gen["languages"] = _str_list(gen.get("languages"), "generation.languages", allowed=ALLOWED_LANG)
    if not gen["languages"]:
        raise RuntimeConfigError("generation.languages cannot be empty")
    gen["categories"] = _str_list(gen.get("categories"), "generation.categories")
    if not gen["categories"]:
        raise RuntimeConfigError("generation.categories cannot be empty")
    gen["disabledPools"] = _str_list(gen.get("disabledPools"), "generation.disabledPools")
    if gen["disabledPools"]:
        from app.modules.content.demand import normalize_pool_allowlist

        try:
            disabled = normalize_pool_allowlist(gen["disabledPools"])
        except ValueError as exc:
            raise RuntimeConfigError(f"generation.disabledPools: {exc}") from exc
        gen["disabledPools"] = [
            f"{category}:{language}" for category, language in sorted(disabled or ())
        ]
    gen["maxBatchPerCall"] = _capped_int(gen.get("maxBatchPerCall"), "generation.maxBatchPerCall", minimum=1, maximum=4)
    gen["maxModelCallsPerRun"] = _capped_int(gen.get("maxModelCallsPerRun"), "generation.maxModelCallsPerRun", minimum=1, maximum=12)
    if not isinstance(gen.get("scheduleCron"), str) or not gen["scheduleCron"].strip():
        raise RuntimeConfigError("generation.scheduleCron must be a cron string")
    gen["scheduleCron"] = gen["scheduleCron"].strip()
    if len(gen["scheduleCron"].split()) != 5:
        raise RuntimeConfigError("generation.scheduleCron must have five cron fields")
    gen["scheduleEnabled"] = _bool(gen.get("scheduleEnabled"), "generation.scheduleEnabled")
    if not isinstance(gen.get("promptSuffix"), str):
        raise RuntimeConfigError("generation.promptSuffix must be a string")
    overrides = gen.get("promptOverrides")
    if not isinstance(overrides, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in overrides.items()):
        raise RuntimeConfigError("generation.promptOverrides must be an object of strings")
    gen["promptOverrides"] = dict(overrides)

    from app.modules.content.budget import DEFAULT_BUDGET, HARD_MAX_CALLS, PIPELINE

    budget = cfg["generationBudget"]
    if not isinstance(budget, dict):
        raise RuntimeConfigError("generationBudget must be an object")
    unknown_budget = set(budget) - set(DEFAULT_BUDGET)
    if unknown_budget:
        raise RuntimeConfigError(f"Unknown generationBudget keys: {', '.join(sorted(unknown_budget))}")
    if budget.get("pipeline") not in {PIPELINE, "legacy"}:
        raise RuntimeConfigError(f"generationBudget.pipeline must be {PIPELINE} or legacy")
    for key in ("generationModel", "verificationModel"):
        value = budget.get(key)
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{0,80}", value):
            raise RuntimeConfigError(f"generationBudget.{key} must be a model name")
    budget["imagesEnabled"] = _bool(budget.get("imagesEnabled"), "generationBudget.imagesEnabled")
    budget["rotateSeenCards"] = _bool(budget.get("rotateSeenCards"), "generationBudget.rotateSeenCards")
    for key, (low, high) in {
        "generationCalls": (0, HARD_MAX_CALLS), "verificationCalls": (0, HARD_MAX_CALLS), "retryReserve": (0, 6),
        "maxRetriesPerPool": (0, 3), "callTimeoutSeconds": (10, 180), "maxRuntimeSeconds": (60, 2400),
        "candidatesPerPool": (4, 14), "minUnseen": (0, 24), "minQuizzesPerPool": (0, 24),
        "maxCooldownHours": (1, 48), "starvationHours": (4, 168), "cardLifetimeDays": (1, 90),
        "imageTimeoutSeconds": (3, 60), "maxImagesPerRun": (0, 300), "gameJobsPerRun": (0, 12),
    }.items():
        budget[key] = _int(budget.get(key), f"generationBudget.{key}", minimum=low, maximum=high)
    for key, (low_f, high_f) in {
        "retryBackoffSeconds": (0, 30), "maxCostUsd": (0.001, 5), "inputCostPerMillionUsd": (0, 100),
        "outputCostPerMillionUsd": (0, 300), "quizShare": (0, 1), "successRatio": (0.1, 1),
        "minImageCoverage": (0, 1),
    }.items():
        budget[key] = _float(budget.get(key), f"generationBudget.{key}", minimum=low_f, maximum=high_f)

    publishing = cfg["publishing"]
    publishing["requireFourTriviaOptions"] = _bool(publishing.get("requireFourTriviaOptions"), "publishing.requireFourTriviaOptions")
    publishing["quizOnlyCategories"] = _str_list(publishing.get("quizOnlyCategories"), "publishing.quizOnlyCategories")
    publishing["allowPolls"] = _bool(publishing.get("allowPolls"), "publishing.allowPolls")
    publishing["allowTrivia"] = _bool(publishing.get("allowTrivia"), "publishing.allowTrivia")

    games = cfg["games"]
    games["replenishBelowTarget"] = _bool(games.get("replenishBelowTarget"), "games.replenishBelowTarget")
    if games.get("defaultDifficulty") not in ALLOWED_DIFFICULTY:
        raise RuntimeConfigError("games.defaultDifficulty must be easy, normal or hard")
    by_game = games.get("difficultyByGame")
    if not isinstance(by_game, dict):
        raise RuntimeConfigError("games.difficultyByGame must be an object")
    cleaned_diff: dict[str, str] = {}
    for key, value in by_game.items():
        if not isinstance(key, str) or value not in ALLOWED_DIFFICULTY:
            raise RuntimeConfigError("games.difficultyByGame values must be easy, normal or hard")
        cleaned_diff[key] = value
    games["difficultyByGame"] = cleaned_diff

    inventory = cfg["inventory"]
    inventory["minInventory"] = _int(inventory.get("minInventory"), "inventory.minInventory", minimum=0, maximum=100)
    inventory["targetInventory"] = _int(inventory.get("targetInventory"), "inventory.targetInventory", minimum=1, maximum=100)
    inventory["maxInventory"] = _int(inventory.get("maxInventory"), "inventory.maxInventory", minimum=1, maximum=200)
    if not inventory["minInventory"] <= inventory["targetInventory"] <= inventory["maxInventory"]:
        raise RuntimeConfigError("inventory requires min <= target <= max")
    inventory["generationBatchSize"] = _capped_int(inventory.get("generationBatchSize"), "inventory.generationBatchSize", minimum=1, maximum=4)
    inventory["cooldownHours"] = _int(inventory.get("cooldownHours"), "inventory.cooldownHours", minimum=0, maximum=72)

    languages = cfg["languages"]
    languages["supported"] = _str_list(languages.get("supported"), "languages.supported", allowed=ALLOWED_LANG)
    if not languages["supported"]:
        raise RuntimeConfigError("languages.supported cannot be empty")
    if languages.get("default") not in languages["supported"]:
        raise RuntimeConfigError("languages.default must be one of languages.supported")

    freshness = cfg["freshness"]
    freshness["freshHours"] = _int(freshness.get("freshHours"), "freshness.freshHours", minimum=1, maximum=168)
    freshness["reuseHours"] = _int(freshness.get("reuseHours"), "freshness.reuseHours", minimum=1, maximum=336)
    return cfg
