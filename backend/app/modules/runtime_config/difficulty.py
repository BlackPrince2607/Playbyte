"""Map runtime easy/normal/hard labels onto game definition start levels."""

from __future__ import annotations

from typing import Any

DIFFICULTY_START = {"easy": 0.2, "normal": 0.4, "hard": 0.7}


def runtime_game_difficulty(game_key: str) -> str:
    from app.modules.runtime_config.store import current_config

    games = current_config()["games"]
    by_game = games.get("difficultyByGame") or {}
    label = by_game.get(game_key) or games.get("defaultDifficulty") or "normal"
    return label if label in DIFFICULTY_START else "normal"


def apply_runtime_game_config(game_key: str, config: dict[str, Any] | None) -> dict[str, Any]:
    """Overlay remote difficulty onto a game config the current clients already parse."""
    cfg = dict(config or {})
    label = runtime_game_difficulty(game_key)
    raw = cfg.get("difficulty")
    difficulty = dict(raw) if isinstance(raw, dict) else {}
    difficulty["start"] = DIFFICULTY_START[label]
    cfg["difficulty"] = difficulty
    cfg["runtimeDifficulty"] = label
    return cfg
