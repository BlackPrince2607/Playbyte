import type { ComponentProps } from "react";
import type Ionicons from "@expo/vector-icons/Ionicons";

/**
 * Online Random Player categories. Keep pool keys in sync with
 * backend/app/modules/matchmaking/categories.py — the server picks one
 * enabled game from the pool when a match is created so questions/variations rotate.
 */
export type BattleCategoryId =
  | "mixed"
  | "trivia"
  | "emoji"
  | "movies"
  | "music"
  | "arcade"
  | "puzzle"
  | "brain";

/** Daily Arena categories — quiz / trivia / emoji only. */
export type DailyCategoryId =
  | "trivia"
  | "emoji"
  | "movies"
  | "music"
  | "cricket"
  | "football"
  | "sports"
  | "india"
  | "science"
  | "mythology"
  | "food"
  | "world";

export type BattleCategory = {
  id: BattleCategoryId | DailyCategoryId;
  label: string;
  blurb: string;
  icon: ComponentProps<typeof Ionicons>["name"];
  /** Mini-game keys in this lobby. Empty = any enabled game (Mixed). */
  gameKeys: readonly string[];
  accent: string;
  tint: string;
};

export const BATTLE_CATEGORIES: Array<BattleCategory & { id: BattleCategoryId }> = [
  {
    id: "mixed",
    label: "Mixed",
    blurb: "Any game · surprise duel",
    icon: "shuffle",
    gameKeys: [],
    accent: "#bdf532",
    tint: "rgba(189,245,50,0.15)",
  },
  {
    id: "trivia",
    label: "Trivia",
    blurb: "Facts, flags, food & more",
    icon: "globe-outline",
    gameKeys: [
      "fact_fake",
      "fact_fake_india",
      "fact_fake_science",
      "fact_fake_sports",
      "fact_fake_cricket",
      "fact_fake_football",
      "fact_fake_mythology",
      "guess_flag",
      "guess_indian_state",
      "guess_food",
      "guess_landmark",
      "guess_cricket",
      "guess_football",
      "guess_mythology",
    ],
    accent: "#ffb1c4",
    tint: "rgba(255,177,196,0.2)",
  },
  {
    id: "emoji",
    label: "Emoji",
    blurb: "Movies, songs, words, phrases",
    icon: "happy-outline",
    gameKeys: [
      "emoji_movie",
      "emoji_bollywood",
      "emoji_phrase",
      "emoji_word",
      "emoji_song",
      "emoji_cricket",
      "emoji_football",
      "emoji_mythology",
    ],
    accent: "#ff4d8d",
    tint: "rgba(255,77,141,0.15)",
  },
  {
    id: "movies",
    label: "Movies",
    blurb: "Filmy emoji & trivia",
    icon: "film",
    gameKeys: ["emoji_movie", "emoji_bollywood", "fact_fake_filmy"],
    accent: "#8F7FC0",
    tint: "rgba(143,127,192,0.2)",
  },
  {
    id: "music",
    label: "Music",
    blurb: "Songs, filmy facts & Bollywood vibes",
    icon: "musical-notes",
    gameKeys: ["emoji_song", "fact_fake_filmy", "emoji_bollywood", "emoji_movie"],
    accent: "#ffb1c4",
    tint: "rgba(255,177,196,0.2)",
  },
  {
    id: "arcade",
    label: "Arcade",
    blurb: "Speed, tap & math blitz",
    icon: "game-controller",
    gameKeys: [
      "lane_dash",
      "math_rush",
      "math_check",
      "math_blitz",
      "tap_rush",
      "tap_moles",
      "tap_dont_tap",
      "fruit_frenzy",
      "balloon_pop",
    ],
    accent: "#C6FF3D",
    tint: "rgba(198,255,61,0.15)",
  },
  {
    id: "puzzle",
    label: "Puzzle",
    blurb: "Pairs, mazes, spot & search",
    icon: "grid",
    gameKeys: [
      "find_pair",
      "word_search",
      "word_search_india",
      "spot_shapes",
      "spot_city",
      "maze_runner",
      "connect_dots",
      "arrow_rush",
      "odd_words",
      "odd_emoji",
      "odd_lookalike",
    ],
    accent: "#57e15b",
    tint: "rgba(87,225,91,0.15)",
  },
  {
    id: "brain",
    label: "Brain",
    blurb: "Math, logic & focus",
    icon: "bulb",
    gameKeys: ["math_rush", "math_check", "odd_numbers", "connect_dots", "arrow_rush", "maze_gems"],
    accent: "#bdf532",
    tint: "rgba(189,245,50,0.15)",
  },
];

/**
 * Daily Arena categories. Quiz, trivia, and emoji games only.
 * Speed-tap, maze, arcade, and puzzle runs stay out of this list.
 * Keep pools in sync with backend daily category pools.
 */
export const DAILY_CATEGORIES: BattleCategory[] = [
  {
    id: "trivia",
    label: "Trivia",
    blurb: "Fact or fake · general knowledge",
    icon: "globe-outline",
    gameKeys: ["fact_fake"],
    accent: "#ffb1c4",
    tint: "rgba(255,177,196,0.2)",
  },
  {
    id: "emoji",
    label: "Emoji",
    blurb: "Phrases, words & emoji puzzles",
    icon: "happy-outline",
    gameKeys: ["emoji_phrase", "emoji_word"],
    accent: "#ff4d8d",
    tint: "rgba(255,77,141,0.15)",
  },
  {
    id: "movies",
    label: "Movies",
    blurb: "Filmy emoji & movie trivia",
    icon: "film",
    gameKeys: ["emoji_movie", "emoji_bollywood", "fact_fake_filmy"],
    accent: "#8F7FC0",
    tint: "rgba(143,127,192,0.2)",
  },
  {
    id: "music",
    label: "Music",
    blurb: "Songs hidden in emoji",
    icon: "musical-notes",
    gameKeys: ["emoji_song"],
    accent: "#ffb1c4",
    tint: "rgba(255,177,196,0.2)",
  },
  {
    id: "cricket",
    label: "Cricket",
    blurb: "Players, records & cricket trivia",
    icon: "trophy-outline",
    gameKeys: ["emoji_cricket", "guess_cricket", "fact_fake_cricket"],
    accent: "#C6FF3D",
    tint: "rgba(198,255,61,0.15)",
  },
  {
    id: "football",
    label: "Football",
    blurb: "Stars, clubs & football trivia",
    icon: "football-outline",
    gameKeys: ["emoji_football", "guess_football", "fact_fake_football"],
    accent: "#57e15b",
    tint: "rgba(87,225,91,0.15)",
  },
  {
    id: "sports",
    label: "Sports",
    blurb: "Olympics, cricket & more",
    icon: "basketball-outline",
    gameKeys: ["fact_fake_sports"],
    accent: "#ffb1c4",
    tint: "rgba(255,177,196,0.2)",
  },
  {
    id: "india",
    label: "India",
    blurb: "States, history & culture",
    icon: "flag-outline",
    gameKeys: ["fact_fake_india", "guess_indian_state"],
    accent: "#ff4d8d",
    tint: "rgba(255,77,141,0.15)",
  },
  {
    id: "science",
    label: "Science",
    blurb: "Space, animals & the body",
    icon: "flask-outline",
    gameKeys: ["fact_fake_science"],
    accent: "#bdf532",
    tint: "rgba(189,245,50,0.15)",
  },
  {
    id: "mythology",
    label: "Mythology",
    blurb: "Gods, epics & legends",
    icon: "sparkles-outline",
    gameKeys: ["emoji_mythology", "guess_mythology", "fact_fake_mythology"],
    accent: "#8F7FC0",
    tint: "rgba(143,127,192,0.2)",
  },
  {
    id: "food",
    label: "Food",
    blurb: "Dishes from clues & emoji",
    icon: "restaurant-outline",
    gameKeys: ["guess_food"],
    accent: "#ffb1c4",
    tint: "rgba(255,177,196,0.2)",
  },
  {
    id: "world",
    label: "World",
    blurb: "Flags & famous landmarks",
    icon: "earth-outline",
    gameKeys: ["guess_flag", "guess_landmark"],
    accent: "#57e15b",
    tint: "rgba(87,225,91,0.15)",
  },
];
