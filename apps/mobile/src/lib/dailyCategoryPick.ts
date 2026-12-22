import type { DailyGameStatus, DailyLeaderboardSummary, FeedGame } from "../api";
import type { BattleCategory } from "../screens/battle/categories";
import { dailyDayKey } from "../screens/daily/countdown";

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

async function loadDailyGame(key: string): Promise<FeedGame | null> {
  try {
    const { canLaunchGame, resolveFeedGame } = await import("./gameCatalog");
    const game = await resolveFeedGame(key);
    if (canLaunchGame(game)) return game;
  } catch {
    /* unavailable */
  }
  return null;
}

type DailyEntry =
  | { kind: "play"; game: FeedGame }
  | { kind: "board"; gameKey: string; reason: "already_played" | "game_unavailable" | "status_unavailable" };

/** Recheck the server's one-attempt lock before launching from any Daily entry point. */
export async function resolveDailyEntry(
  gameKey: string,
  loadStatus: (key: string) => Promise<DailyGameStatus | undefined> = async (key) => {
    const { api } = await import("../api");
    const summary = await api<DailyLeaderboardSummary>(`/v1/leaderboards/daily?games=${encodeURIComponent(key)}`);
    return summary.games?.[key];
  },
  loadGame = loadDailyGame,
): Promise<DailyEntry> {
  let status: DailyGameStatus | undefined;
  try {
    status = await loadStatus(gameKey);
  } catch {
    // Unknown is not the same as unplayed. Let the board retry the status request.
  }
  if (!status) return { kind: "board", gameKey, reason: "status_unavailable" };
  if (status.played || status.locked) return { kind: "board", gameKey, reason: "already_played" };
  const game = await loadGame(gameKey);
  return game ? { kind: "play", game } : { kind: "board", gameKey, reason: "game_unavailable" };
}
