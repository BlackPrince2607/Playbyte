import type { FeedGame } from "../api";
import { LEGACY_REPLACEMENTS } from "./engines/replacements";

/**
 * Every registered game plays on the feed card. Arcade playfields stay frozen
 * until the first tap so the feed can still be swiped.
 */
export const INLINE_FEED_ENGINES = new Set([
  "guess",
  "emoji_guess",
  "odd_one_out",
  "math_rush",
  "fact_fake",
  "choice",
  "memory",
  "arrow_puzzle",
  "spot_difference",
  "word_search",
  "maze",
  "connect_dots",
  "tap",
  "tap_dont_tap",
  "lane_dash",
]);

export function feedEngineId(item: Pick<FeedGame, "engine" | "config" | "key">): string | undefined {
  if (typeof item.engine === "string" && item.engine) return item.engine;
  const fromConfig = item.config?.engine;
  if (typeof fromConfig === "string" && fromConfig) return fromConfig;
  const legacy = item.key ? LEGACY_REPLACEMENTS[item.key]?.engine : undefined;
  return typeof legacy === "string" && legacy ? legacy : undefined;
}

export function isInlineFeedGame(item: Pick<FeedGame, "engine" | "config" | "key">): boolean {
  const engine = feedEngineId(item);
  return !!engine && INLINE_FEED_ENGINES.has(engine);
}
