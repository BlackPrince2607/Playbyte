import type { DailyLeaderboardSummary } from "../api";
import { dailyDayKey } from "../screens/daily/countdown";

/** Shared Daily Arena calendar day — midnight Asia/Kolkata. */
function utcDayKey(): string {
  return dailyDayKey();
}

type CacheEntry = {
  viewerId: string;
  day: string;
  keys: string[];
  summary: DailyLeaderboardSummary;
};

let cache: CacheEntry | null = null;
const inflight = new Map<string, Promise<DailyLeaderboardSummary>>();

function covers(viewerId: string, keys: string[], entry: CacheEntry): boolean {
  if (entry.viewerId !== viewerId || entry.day !== utcDayKey()) return false;
  const games = entry.summary.games ?? {};
  return keys.every((key) => key in games || entry.keys.includes(key));
}

/** Last daily summary for today, when it already covers these game keys. */
export function peekDailySummary(viewerId: string, keys: string[]): DailyLeaderboardSummary | null {
  if (!cache || !covers(viewerId, keys, cache)) return null;
  return cache.summary;
}

/** Keep today's summary so the next Daily Arena screen can paint status immediately. */
export function rememberDailySummary(viewerId: string, keys: string[], summary: DailyLeaderboardSummary): void {
  const day = utcDayKey();
  const games = { ...(summary.games ?? {}) };
  if (cache?.viewerId === viewerId && cache.day === day) {
    cache = {
      viewerId,
      day,
      keys: Array.from(new Set([...cache.keys, ...keys, ...Object.keys(games)])),
      summary: {
        ...cache.summary,
        ...summary,
        games: { ...(cache.summary.games ?? {}), ...games },
      },
    };
    return;
  }
  cache = {
    viewerId,
    day,
    keys: Array.from(new Set([...keys, ...Object.keys(games)])),
    summary: { ...summary, games },
  };
}

/** Fetch the daily summary, sharing one in-flight request for the same keys. */
export function fetchDailySummary(viewerId: string, keys: string[]): Promise<DailyLeaderboardSummary> {
  const day = utcDayKey();
  const id = JSON.stringify([viewerId, day, keys]);
  const pending = inflight.get(id);
  if (pending) return pending;

  const query = keys.length ? `?games=${encodeURIComponent(keys.join(","))}` : "";
  const request = import("../api")
    .then(({ api }) => api<DailyLeaderboardSummary>(`/v1/leaderboards/daily${query}`))
    .then((summary) => {
      if (day === utcDayKey()) rememberDailySummary(viewerId, keys, summary);
      return summary;
    })
    .finally(() => {
      inflight.delete(id);
    });
  inflight.set(id, request);
  return request;
}

/** Test helper. */
export function resetDailySummaryCache(): void {
  cache = null;
  inflight.clear();
}
