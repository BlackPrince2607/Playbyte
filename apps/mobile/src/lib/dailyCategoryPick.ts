import type { FeedGame } from "../api";
import type { BattleCategory } from "../screens/battle/categories";
import { dailyDayKey } from "../screens/daily/countdown";
import { canLaunchGame, resolveFeedGame } from "./gameCatalog";

/** Shared Daily Arena calendar day — midnight Asia/Kolkata. */
export function utcDayKey(now = new Date()): string {
  return dailyDayKey(now.getTime());
}

/** Stable hash so every user gets the same daily pick. */
function dayHash(input: string): number {
  let h = 0;
  for (let i = 0; i < input.length; i++) h = (h * 31 + input.charCodeAt(i)) >>> 0;
  return h;
}

/** One game key per category for the Daily Arena day (same for every player). */
export function pickDailyGameKeyForCategory(
  category: Pick<BattleCategory, "id" | "gameKeys">,
  day = utcDayKey(),
): string | null {
  const keys = category.gameKeys;
  if (!keys.length) return null;
  return keys[dayHash(`${day}:${category.id}`) % keys.length]!;
}

/** Today's daily keys across categories (for summary fetches). */
export function dailyKeysForCategories(
  categories: readonly Pick<BattleCategory, "id" | "gameKeys">[],
  day = utcDayKey(),
): string[] {
  const out: string[] = [];
  for (const cat of categories) {
    const key = pickDailyGameKeyForCategory(cat, day);
    if (key && !out.includes(key)) out.push(key);
  }
  return out;
}

/** Resolve today's catalog game for a category. */
export async function resolveDailyCategoryGame(
  category: BattleCategory,
  day = utcDayKey(),
): Promise<FeedGame | null> {
  const key = pickDailyGameKeyForCategory(category, day);
  if (!key) return null;
  try {
    const game = await resolveFeedGame(key);
    if (canLaunchGame(game)) return game;
  } catch {
    /* unavailable */
  }
  return null;
}
