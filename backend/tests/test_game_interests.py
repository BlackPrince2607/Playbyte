from app.modules.feed.game_interests import game_matches_interests


def test_cricket_pick_keeps_cricket_games_and_arcade() -> None:
    slugs = {"cricket"}
    assert game_matches_interests("guess_cricket", "guess", slugs)
    assert game_matches_interests("emoji_cricket", "emoji_guess", slugs)
    assert game_matches_interests("fact_fake_cricket", "fact_fake", slugs)
    assert game_matches_interests("tap_rush", "tap", slugs)


def test_cricket_pick_drops_other_category_question_games() -> None:
    slugs = {"cricket"}
    assert not game_matches_interests("guess_mythology", "guess", slugs)
    assert not game_matches_interests("fact_fake_football", "fact_fake", slugs)
    assert not game_matches_interests("emoji_bollywood", "emoji_guess", slugs)
    assert not game_matches_interests("guess_food", "guess", slugs)
    assert not game_matches_interests("math_rush", "math_rush", slugs)
    assert not game_matches_interests("word_search", "word_search", slugs)
