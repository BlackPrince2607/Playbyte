import type { FeedGame, FeedItem } from "../api";

/**
 * Genre and delivery format are separate. A trivia game can arrive as a mini_game,
 * and its eligibility still follows the viewer's history for that game.
 */
export type FeedDeliveryFormat = "moment" | "mini_game" | "feed_break";

export function feedDeliveryFormat(item: FeedItem): FeedDeliveryFormat {
  return item.type;
}

export function feedContentId(item: FeedItem): string {
  if (item.type === "moment") return `moment:${item.id}`;
  if (item.type === "mini_game") return item.contentId || `game:${item.key}`;
  return `break:${item.id}`;
}

export function feedGenre(item: FeedItem): string {
  if (item.type === "mini_game") {
    if (item.genre) return item.genre;
    const genre = item.config?.genre;
    if (typeof genre === "string" && genre.trim()) return genre.trim().toLowerCase();
    const tag = item.config?.tag;
    if (typeof tag === "string" && tag.trim()) return tag.trim().toLowerCase();
    return item.engine || "game";
  }
  if (item.type === "moment") {
    if (item.scoringMode === "correct_option") return "trivia";
    if (item.tags?.some((tag) => tag.slug === "quiz" || tag.slug === "trivia")) return "trivia";
    return item.cardType || "poll";
  }
  return "feed_break";
}

/** Server eligibility applies to every delivery format, including mini-games. */
export function isFeedItemEligible(item: FeedItem): boolean {
  if (item.type === "feed_break") return true;
  if (item.type === "mini_game" && item.eligible === false) return false;
  if (item.type === "moment" && item.feedTier === "played" && feedGenre(item) === "trivia") return false;
  return true;
}

export function isMiniGame(item: FeedItem): item is FeedGame {
  return item.type === "mini_game";
}

const CONTENT_ENGINES = new Set([
  "guess",
  "emoji_guess",
  "fact_fake",
  "odd_one_out",
  "choice",
  "spot_difference",
  "word_search",
]);

/** Content games should not repeat the same card in one loaded feed. Repeatable arcade games may. */
export function dedupeMiniGame(item: FeedGame): boolean {
  if (item.engine && CONTENT_ENGINES.has(item.engine)) {
    if (item.engine === "odd_one_out" && (item.variation === "numbers" || item.variation === "lookalike")) return false;
    return true;
  }
  const genre = feedGenre(item);
  return genre === "trivia" && Boolean(item.engine);
}
