/** Emoji icons shared with the onboarding interest tiles. */
const ICONS_BY_SLUG: Record<string, string> = {
  bollywood: "🍿",
  mythology: "🕉️",
  "tv-serials": "📺",
  cricket: "🏏",
  "indian-foods": "🍛",
  football: "⚽",
  "general-knowledge": "📚",
  kpop: "🎤",
  "boys-girls": "👫",
  "math-puzzles": "🧩",
  "memory-games": "🧠",
  "word-puzzles": "🔤",
  maths: "🧮",
  movies: "🍿",
  entertainment: "🍿",
  music: "🎵",
  "pop-culture": "😂",
  food: "🍔",
  gaming: "🎮",
  game: "🎮",
  sports: "⚽",
  news: "📰",
  tech: "💻",
  science: "🔬",
  "personality-vibe": "🎯",
  social: "🎯",
  quiz: "🎯",
  fashion: "🛍️",
  health: "💪",
  "k-drama": "📺",
  puzzles: "🧩",
  "logical-reasoning": "🧠",
  "math-numbers": "🧮",
  weather: "⛅",
  politics: "🏛️",
  casual: "✨",
  trivia: "📚",
  word: "🔤",
  puzzle: "🧩",
  arcade: "🎮",
  poll: "🎯",
};

/** Specific topics first, so a football game tagged SPORTS still gets the football icon. */
const TOPIC_ICONS: [RegExp, string][] = [
  [/football/, "⚽"],
  [/cricket/, "🏏"],
  [/mythology/, "🕉️"],
  [/bollywood|movie|filmy|entertainment/, "🍿"],
  [/k-?pop/, "🎤"],
  [/song|music/, "🎵"],
  [/tv[-_ ]?serial|k-drama/, "📺"],
  [/indian[-_ ]?food/, "🍛"],
  [/food|dish|fruit/, "🍔"],
  [/memory|pairs/, "🧠"],
  [/math/, "🧮"],
  [/word/, "🔤"],
  [/puzzle|maze|connect|arrow|odd[-_ ]/, "🧩"],
  [/science/, "🔬"],
  [/boys[-_ ]?girls/, "👫"],
  [/flag|landmark|general[-_ ]?knowledge|trivia/, "📚"],
];

const TAG_ICONS: Record<string, string> = {
  ARCADE: "🎮",
  PUZZLE: "🧩",
  TRIVIA: "📚",
  WORD: "🔤",
  MOVIES: "🍿",
  MUSIC: "🎵",
  SOCIAL: "🎯",
  FOOD: "🍔",
  SPORTS: "⚽",
  GAME: "🎮",
  QUIZ: "🎯",
  POLL: "🎯",
};

export function categoryIcon(slug: string | null | undefined, name?: string | null): string {
  const key = (slug ?? "").trim().toLowerCase();
  if (ICONS_BY_SLUG[key]) return ICONS_BY_SLUG[key];
  const hay = `${key} ${name ?? ""}`.toLowerCase().replace(/_/g, "-");
  const topic = TOPIC_ICONS.find(([pattern]) => pattern.test(hay));
  if (topic) return topic[1];
  return "✨";
}

type GameIconSource = {
  key: string;
  title: string;
  variation?: string;
  config?: Record<string, unknown>;
};

export function gameCategoryIcon(item: GameIconSource): string {
  const category = typeof item.config?.category === "string" ? item.config.category : "";
  const tagRaw = item.config?.tag ?? item.config?.genre;
  const tag = typeof tagRaw === "string" ? tagRaw.trim().toUpperCase() : "";
  const topicHay = [item.key, item.variation ?? "", category, item.title].join(" ").toLowerCase().replace(/_/g, "-");

  if (category && ICONS_BY_SLUG[category.toLowerCase()] && !["india"].includes(category.toLowerCase())) {
    return ICONS_BY_SLUG[category.toLowerCase()];
  }

  const topic = TOPIC_ICONS.find(([pattern]) => pattern.test(topicHay));
  if (topic) return topic[1];
  if (TAG_ICONS[tag]) return TAG_ICONS[tag];
  return "🎮";
}
