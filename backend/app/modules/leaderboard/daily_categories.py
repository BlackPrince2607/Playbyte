"""Daily Arena category pools.

Quiz, trivia, and emoji games only. Speed-tap, maze, arcade, and puzzle
runs stay out of Daily Compete. Keep in sync with
apps/mobile/src/screens/battle/categories.ts DAILY_CATEGORIES.
"""

from __future__ import annotations

DAILY_CATEGORY_POOLS: dict[str, tuple[str, ...]] = {
    "trivia": ("fact_fake",),
    "emoji": ("emoji_phrase", "emoji_word"),
    "movies": ("emoji_movie", "emoji_bollywood", "fact_fake_filmy"),
    "music": ("emoji_song",),
    "cricket": ("emoji_cricket", "guess_cricket", "fact_fake_cricket"),
    "football": ("emoji_football", "guess_football", "fact_fake_football"),
    "sports": ("fact_fake_sports",),
    "india": ("fact_fake_india", "guess_indian_state"),
    "science": ("fact_fake_science",),
    "mythology": ("emoji_mythology", "guess_mythology", "fact_fake_mythology"),
    "food": ("guess_food",),
    "world": ("guess_flag", "guess_landmark"),
}

BLOCKED_DAILY_PREFIXES = (
    "tap_",
    "maze_",
    "word_search",
    "spot_",
    "connect_",
    "arrow_",
    "math_",
    "lane_",
    "fruit_",
    "balloon_",
    "odd_",
    "find_pair",
)


def daily_game_keys() -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for pool in DAILY_CATEGORY_POOLS.values():
        for key in pool:
            if key not in seen:
                seen.add(key)
                keys.append(key)
    return keys
