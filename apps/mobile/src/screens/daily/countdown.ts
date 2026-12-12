/** Daily Arena day is midnight-to-midnight in Asia/Kolkata, shared by every player. */
const DAILY_OFFSET_MS = (5 * 60 + 30) * 60_000;

function istParts(now: number): { year: number; month: number; day: number } {
  const shifted = new Date(now + DAILY_OFFSET_MS);
  return {
    year: shifted.getUTCFullYear(),
    month: shifted.getUTCMonth(),
    day: shifted.getUTCDate(),
  };
}

/** YYYY-MM-DD for the current Daily Arena day. */
export function dailyDayKey(now = Date.now()): string {
  const { year, month, day } = istParts(now);
  return `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

/** Milliseconds until the next 12:00 AM Asia/Kolkata. */
export function msUntilDailyReset(now = Date.now()): number {
  const { year, month, day } = istParts(now);
  const nextMidnight = Date.UTC(year, month, day + 1, 0, 0, 0, 0) - DAILY_OFFSET_MS;
  return Math.max(0, nextMidnight - now);
}

/** Prefer the server reset instant so every client counts down to the same midnight. */
export function msUntilReset(resetsAt?: string | null, now = Date.now()): number {
  if (resetsAt) {
    const at = Date.parse(resetsAt);
    if (Number.isFinite(at)) return Math.max(0, at - now);
  }
  return msUntilDailyReset(now);
}

/** Countdown for the live board. A reset that already passed starts the next midnight. */
export function remainingUntilReset(resetsAt?: string | null, now = Date.now()): number {
  const left = msUntilReset(resetsAt, now);
  return left > 0 ? left : msUntilDailyReset(now);
}

export function formatCountdown(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}
