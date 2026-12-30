"""Safe defaults matching current production behaviour."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.modules.content.budget import DEFAULT_BUDGET
from app.modules.content.demand import (
    CATEGORIES,
    LANGUAGES,
    MAX_BATCH_PER_CALL,
    MAX_MODEL_CALLS_PER_RUN,
)
from app.modules.content.quality import DEFAULT_APPROVE, DEFAULT_REVIEW, DEFAULT_WEIGHTS
from app.modules.feed.availability import DEFAULT_DISABLED_CATEGORIES

DEFAULT_CONFIG: dict[str, Any] = {
    "flags": {
        "feedEnabled": True,
        "gamesEnabled": True,
        "generationEnabled": True,
        "matchmakingEnabled": True,
        "dailyFeaturedEnabled": False,
        "maintenanceMode": False,
    },
    "visibility": {
        "disabledCategories": [part.strip() for part in DEFAULT_DISABLED_CATEGORIES.split(",") if part.strip()],
        "disabledGames": [],
    },
    "feed": {
        "pageSize": 20,
        "maxPageSize": 20,
        "mixCycle": ["quiz", "game", "poll"],
        "prefetchAhead": 8,
        "repeatGap": 20,
        "freshHours": 24,
        "cacheMaxItems": 40,
        "cacheMaxAgeHours": 4,
    },
    "quality": {
        "approveThreshold": DEFAULT_APPROVE,
        "reviewThreshold": DEFAULT_REVIEW,
        "weights": dict(DEFAULT_WEIGHTS),
    },
    "duplicates": {
        "nearSimilarity": 0.55,
        "topicSimilarity": 0.4,
        "gameNearSimilarity": 0.7,
    },
    "generation": {
        "languages": list(LANGUAGES),
        "disabledPools": [],
        "categories": list(CATEGORIES),
        "maxBatchPerCall": MAX_BATCH_PER_CALL,
        "maxModelCallsPerRun": MAX_MODEL_CALLS_PER_RUN,
        "scheduleCron": "0 */4 * * *",
        "scheduleEnabled": False,
        "promptSuffix": "",
        "promptOverrides": {},
    },
    "generationBudget": dict(DEFAULT_BUDGET),
    "publishing": {
        "requireFourTriviaOptions": True,
        "quizOnlyCategories": ["word-puzzles", "math-puzzles", "maths"],
        "allowPolls": True,
        "allowTrivia": True,
    },
    "games": {
        "replenishBelowTarget": True,
        "defaultDifficulty": "normal",
        "difficultyByGame": {},
    },
    "inventory": {
        "minInventory": 6,
        "targetInventory": 12,
        "maxInventory": 24,
        "generationBatchSize": 4,
        "cooldownHours": 4,
    },
    "languages": {
        "supported": list(LANGUAGES),
        "default": "en",
    },
    "freshness": {
        "freshHours": 24,
        "reuseHours": 72,
    },
}


def default_config() -> dict[str, Any]:
    return deepcopy(DEFAULT_CONFIG)
