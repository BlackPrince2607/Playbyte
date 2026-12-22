"""Map feed mini-games onto the interest categories a viewer can pick."""

from __future__ import annotations

# Games with no interest slug stay in every feed (arcade / reflex). Everything else
# is shown only when the viewer picked at least one of its categories.
GAME_INTERESTS: dict[str, frozenset[str]] = {
    "guess_flag": frozenset({"general-knowledge"}),
    "guess_indian_state": frozenset({"general-knowledge"}),
    "guess_food": frozenset({"indian-foods"}),
    "guess_landmark": frozenset({"general-knowledge"}),
    "guess_cricket": frozenset({"cricket"}),
    "guess_football": frozenset({"football"}),
    "guess_mythology": frozenset({"mythology"}),
    "emoji_movie": frozenset({"bollywood"}),
    "emoji_bollywood": frozenset({"bollywood"}),
    "emoji_phrase": frozenset({"word-puzzles"}),
    "emoji_word": frozenset({"word-puzzles"}),
    "emoji_song": frozenset({"bollywood", "kpop"}),
    "emoji_cricket": frozenset({"cricket"}),
    "emoji_football": frozenset({"football"}),
    "emoji_mythology": frozenset({"mythology"}),
    "odd_words": frozenset({"word-puzzles"}),
    "odd_emoji": frozenset({"word-puzzles", "memory-games"}),
    "odd_numbers": frozenset({"maths", "math-puzzles"}),
    "odd_lookalike": frozenset({"memory-games"}),
    "word_search": frozenset({"word-puzzles"}),
    "word_search_india": frozenset({"word-puzzles", "general-knowledge"}),
    "word_search_blitz": frozenset({"word-puzzles"}),
    "word_search_mystery": frozenset({"word-puzzles"}),
    "spot_shapes": frozenset({"memory-games"}),
    "spot_city": frozenset({"memory-games"}),
    "spot_garden": frozenset({"memory-games"}),
    "spot_space": frozenset({"memory-games"}),
    "fact_fake": frozenset({"general-knowledge"}),
    "fact_fake_india": frozenset({"general-knowledge"}),
    "fact_fake_science": frozenset({"general-knowledge"}),
    "fact_fake_sports": frozenset({"cricket", "football"}),
    "fact_fake_filmy": frozenset({"bollywood"}),
    "fact_fake_cricket": frozenset({"cricket"}),
    "fact_fake_football": frozenset({"football"}),
    "fact_fake_mythology": frozenset({"mythology"}),
    "this_or_that": frozenset({"boys-girls"}),
    "food_fight": frozenset({"indian-foods"}),
    "desi_debates": frozenset({"boys-girls", "general-knowledge"}),
    "read_the_crowd": frozenset({"boys-girls"}),
    "this_or_that_cricket": frozenset({"cricket"}),
    "this_or_that_football": frozenset({"football"}),
    "this_or_that_mythology": frozenset({"mythology"}),
    "maze_runner": frozenset({"memory-games"}),
    "maze_gems": frozenset({"memory-games"}),
    "maze_fog": frozenset({"memory-games"}),
    "maze_sprint": frozenset({"memory-games"}),
    "connect_dots": frozenset({"memory-games", "math-puzzles"}),
    "connect_blitz": frozenset({"memory-games", "math-puzzles"}),
    "connect_xl": frozenset({"memory-games", "math-puzzles"}),
    "arrow_rush": frozenset({"math-puzzles"}),
    "arrow_rush_25": frozenset({"math-puzzles"}),
    "math_rush": frozenset({"maths", "math-puzzles"}),
    "math_check": frozenset({"maths", "math-puzzles"}),
    "math_blitz": frozenset({"maths", "math-puzzles"}),
    "find_pair": frozenset({"memory-games"}),
}

UNSCOPED_ENGINES = frozenset({"tap", "tap_dont_tap", "lane_dash"})


def game_matches_interests(key: str, engine: str | None, interest_slugs: set[str]) -> bool:
    """True when this game belongs in a feed scoped to interest_slugs."""
    if not interest_slugs:
        return True
    mapped = GAME_INTERESTS.get(key)
    if mapped is not None:
        return bool(mapped & interest_slugs)
    return (engine or "") in UNSCOPED_ENGINES
