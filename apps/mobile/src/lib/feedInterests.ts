import type { FeedGame, FeedItem } from "../api";

/** Keep in sync with backend/app/modules/feed/game_interests.py */
export const GAME_INTERESTS: Record<string, readonly string[]> = {
  guess_flag: ["general-knowledge"],
  guess_indian_state: ["general-knowledge"],
  guess_food: ["indian-foods"],
  guess_landmark: ["general-knowledge"],
  guess_cricket: ["cricket"],
  guess_football: ["football"],
  guess_mythology: ["mythology"],
  emoji_movie: ["bollywood"],
  emoji_bollywood: ["bollywood"],
  emoji_phrase: ["word-puzzles"],
  emoji_word: ["word-puzzles"],
  emoji_song: ["bollywood", "kpop"],
  emoji_cricket: ["cricket"],
  emoji_football: ["football"],
  emoji_mythology: ["mythology"],
  odd_words: ["word-puzzles"],
  odd_emoji: ["word-puzzles", "memory-games"],
  odd_numbers: ["maths", "math-puzzles"],
  odd_lookalike: ["memory-games"],
  word_search: ["word-puzzles"],
  word_search_india: ["word-puzzles", "general-knowledge"],
  word_search_blitz: ["word-puzzles"],
  word_search_mystery: ["word-puzzles"],
  spot_shapes: ["memory-games"],
  spot_city: ["memory-games"],
  spot_garden: ["memory-games"],
  spot_space: ["memory-games"],
  fact_fake: ["general-knowledge"],
  fact_fake_india: ["general-knowledge"],
  fact_fake_science: ["general-knowledge"],
  fact_fake_sports: ["cricket", "football"],
  fact_fake_filmy: ["bollywood"],
  fact_fake_cricket: ["cricket"],
  fact_fake_football: ["football"],
  fact_fake_mythology: ["mythology"],
  this_or_that: ["boys-girls"],
  food_fight: ["indian-foods"],
  desi_debates: ["boys-girls", "general-knowledge"],
  read_the_crowd: ["boys-girls"],
  this_or_that_cricket: ["cricket"],
  this_or_that_football: ["football"],
  this_or_that_mythology: ["mythology"],
  maze_runner: ["memory-games"],
  maze_gems: ["memory-games"],
  maze_fog: ["memory-games"],
  maze_sprint: ["memory-games"],
  connect_dots: ["memory-games", "math-puzzles"],
  connect_blitz: ["memory-games", "math-puzzles"],
  connect_xl: ["memory-games", "math-puzzles"],
  arrow_rush: ["math-puzzles"],
  arrow_rush_25: ["math-puzzles"],
  math_rush: ["maths", "math-puzzles"],
  math_check: ["maths", "math-puzzles"],
  math_blitz: ["maths", "math-puzzles"],
  find_pair: ["memory-games"],
};

const UNSCOPED_ENGINES = new Set(["tap", "tap_dont_tap", "lane_dash"]);

export function gameMatchesInterests(game: Pick<FeedGame, "key" | "engine">, interestSlugs: ReadonlySet<string>): boolean {
  if (!interestSlugs.size) return true;
  const mapped = GAME_INTERESTS[game.key];
  if (mapped) return mapped.some((slug) => interestSlugs.has(slug));
  return UNSCOPED_ENGINES.has(game.engine ?? "");
}

/** Drop moments and mini-games that sit outside the viewer's saved categories. */
export function filterFeedByInterests(items: FeedItem[], interestSlugs: ReadonlySet<string>): FeedItem[] {
  if (!interestSlugs.size) return items;
  return items.filter((item) => {
    if (item.type === "mini_game") return gameMatchesInterests(item, interestSlugs);
    if (item.type !== "moment") return true;
    const slug = item.category?.slug;
    return Boolean(slug && interestSlugs.has(slug));
  });
}
