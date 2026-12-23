/**
 * Bundled fallback packs (JSON + local `asset:spot/` art for spot_pair) so games work on first launch.
 * Loaded lazily. Reviewed source of truth is backend/reference_packs; these files are offline fallback only.
 *
 * Hindi-native packs live under `./hi/` (locale hi-IN). English packs stay at this folder root.
 */
type PackModule = { items?: unknown; default?: { items?: unknown } };
const items = (m: PackModule) => (m.default ?? m).items;

/** Base pack plus the prepared reserve, so offline play has the extra questions too. */
async function withReserve(base: Promise<unknown>, reserve: Promise<unknown>): Promise<unknown> {
  const [baseItems, reserveItems] = await Promise.all([base, reserve]);
  const primary = Array.isArray(baseItems) ? baseItems : [];
  const extra = Array.isArray(reserveItems) ? reserveItems : [];
  const ids = new Set(primary.map((item) => (item && typeof item === "object" ? (item as { id?: unknown }).id : undefined)));
  return [...primary, ...extra.filter((item) => !ids.has(item && typeof item === "object" ? (item as { id?: unknown }).id : undefined))];
}

export const FALLBACK_PACKS: Record<string, () => Promise<unknown>> = {
  flag: () => import("./flag.json").then(items),
  indian_state: () => import("./indian_state.json").then(items),
  food: () => import("./food.json").then(items),
  landmark: () => import("./landmark.json").then(items),
  emoji_movie: () => import("./emoji_movie.json").then(items),
  emoji_phrase: () => import("./emoji_phrase.json").then(items),
  emoji_word: () => import("./emoji_word.json").then(items),
  emoji_song: () => import("./emoji_song.json").then(items),
  emoji_cricket: () => withReserve(import("./emoji_cricket.json").then(items), import("./reserve/emoji_cricket.json").then(items)),
  emoji_football: () => withReserve(import("./emoji_football.json").then(items), import("./reserve/emoji_football.json").then(items)),
  emoji_mythology: () => withReserve(import("./emoji_mythology.json").then(items), import("./reserve/emoji_mythology.json").then(items)),
  cricketer: () => import("./cricketer.json").then(items),
  footballer: () => import("./footballer.json").then(items),
  myth_figure: () => import("./myth_figure.json").then(items),
  word_group: () => import("./word_group.json").then(items),
  fact: () => import("./fact.json").then(items),
  choice_pair: () => import("./choice_pair.json").then(items),
  spot_pair: () => import("./spot_pair.json").then(items),
};

/** Hindi-native seeds — used when app language is Hindi and remote hi-IN is missing. */
export const FALLBACK_PACKS_HI: Record<string, () => Promise<unknown>> = {
  flag: () => import("./hi/flag.json").then(items),
  indian_state: () => import("./hi/indian_state.json").then(items),
  food: () => import("./hi/food.json").then(items),
  landmark: () => import("./hi/landmark.json").then(items),
  emoji_movie: () => import("./hi/emoji_movie.json").then(items),
  emoji_phrase: () => import("./hi/emoji_phrase.json").then(items),
  emoji_word: () => import("./hi/emoji_word.json").then(items),
  emoji_song: () => import("./hi/emoji_song.json").then(items),
  emoji_cricket: () => withReserve(import("./hi/emoji_cricket.json").then(items), import("./reserve/hi/emoji_cricket.json").then(items)),
  emoji_football: () => withReserve(import("./hi/emoji_football.json").then(items), import("./reserve/hi/emoji_football.json").then(items)),
  emoji_mythology: () => withReserve(import("./hi/emoji_mythology.json").then(items), import("./reserve/hi/emoji_mythology.json").then(items)),
  cricketer: () => import("./hi/cricketer.json").then(items),
  footballer: () => import("./hi/footballer.json").then(items),
  myth_figure: () => import("./hi/myth_figure.json").then(items),
  word_group: () => import("./hi/word_group.json").then(items),
  fact: () => import("./hi/fact.json").then(items),
  choice_pair: () => import("./hi/choice_pair.json").then(items),
  spot_pair: () => import("./hi/spot_pair.json").then(items),
};
