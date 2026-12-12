import type { DailyLeaderboardSummary } from "../api";
import { dailyDayKey } from "../screens/daily/countdown";

/** Shared Daily Arena calendar day — midnight Asia/Kolkata. */
function utcDayKey(): string {
  return dailyDayKey();
}

type CacheEntry = {
  day: string;
  keys: string[];
  summary: DailyLeaderboardSummary;
};

let cache: CacheEntry | null = null;
const inflight = new Map<string, Promise<DailyLeaderboardSummary>>();

function requestId(keys: string[]): string {
  return `${utcDayKey()}:${keys.join(",")}`;
}

function covers(keys: string[], entry: CacheEntry): boolean {
  if (entry.day !== utcDayKey()) return false;
  const games = entry.summary.games ?? {};
  return keys.every((key) => key in games || entry.keys.includes(key));
}

/** Last daily summary for today, when it already covers these game keys. */
export function peekDailySummary(keys: string[]): DailyLeaderboardSummary | null {
  if (!cache || !covers(keys, cache)) return null;
  return cache.summary;
}

/** Keep today's summary so the next Daily Arena screen can paint status immediately. */
export function rememberDailySummary(keys: string[], summary: DailyLeaderboardSummary): void {
  const day = utcDayKey();
  const games = { ...(summary.games ?? {}) };
  if (cache && cache.day === day) {
    cache = {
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
    day,
    keys: Array.from(new Set([...keys, ...Object.keys(games)])),
    summary: { ...summary, games },
  };
}

/** Fetch the daily summary, sharing one in-flight request for the same keys. */
export function fetchDailySummary(keys: string[]): Promise<DailyLeaderboardSummary> {
  const id = requestId(keys);
  const pending = inflight.get(id);
  if (pending) return pending;

  const query = keys.length ? `?games=${encodeURIComponent(keys.join(","))}` : "";
  const request = import("../api")
    .then(({ api }) => api<DailyLeaderboardSummary>(`/v1/leaderboards/daily${query}`))
    .then((summary) => {
      rememberDailySummary(keys, summary);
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
