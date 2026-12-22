import AsyncStorage from "@react-native-async-storage/async-storage";
import { localDateString, previousLocalDate } from "./dailyStreak";

const DAYS_KEY = "maja_streak_days";
const REPAIRED_KEY = "maja_streak_repaired_days";
const PLEDGE_KEY = "maja_streak_pledge";
const PLEDGE_SEEN_KEY = "maja_streak_pledge_seen";
const LAUNCH_KEY = "maja_streak_launch_day";
const LAUNCH_STATE_KEY = "maja_streak_launch_state";

export type StreakPledge = { days: 7 | 21 };

export type WeekCell = {
  key: string;
  label: string;
  date: string;
  state: "done" | "missed" | "today" | "idle";
};

export type StreakLaunchState = {
  day: string;
  kind: "continued" | "missed";
  streak: number;
  previous: number;
};

export type MonthCellState = "done" | "missed" | "repaired" | "today" | "future" | "idle" | "outside";

export type MonthCell = {
  key: string;
  date: string;
  day: number;
  inMonth: boolean;
  state: MonthCellState;
};

const WEEK_LABELS = ["S", "M", "T", "W", "T", "F", "S"];

function parseDate(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}

export function shiftDate(iso: string, delta: number): string {
  const dt = parseDate(iso);
  dt.setDate(dt.getDate() + delta);
  return localDateString(dt);
}

/** Monday-first index: Monday = 0 … Sunday = 6. */
export function mondayIndex(iso: string): number {
  return (parseDate(iso).getDay() + 6) % 7;
}

async function readDateList(key: string): Promise<string[]> {
  try {
    const raw = await AsyncStorage.getItem(key);
    const parsed = raw ? (JSON.parse(raw) as unknown) : [];
    return Array.isArray(parsed) ? parsed.filter((d): d is string => typeof d === "string") : [];
  } catch {
    return [];
  }
}

export async function recordStreakDay(day = localDateString()): Promise<void> {
  const days = await getStreakDays();
  if (days.includes(day)) return;
  const next = [...days, day].slice(-120);
  await AsyncStorage.setItem(DAYS_KEY, JSON.stringify(next));
}

export async function getStreakDays(): Promise<string[]> {
  return readDateList(DAYS_KEY);
}

export async function recordRepairedDay(day: string): Promise<void> {
  const days = await readDateList(REPAIRED_KEY);
  if (days.includes(day)) return;
  await AsyncStorage.setItem(REPAIRED_KEY, JSON.stringify([...days, day].slice(-120)));
}

export async function getRepairedDays(): Promise<string[]> {
  return readDateList(REPAIRED_KEY);
}

export async function readStreakPledge(): Promise<StreakPledge | null> {
  try {
    const raw = await AsyncStorage.getItem(PLEDGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { days?: number };
    return parsed.days === 21 ? { days: 21 } : parsed.days === 7 ? { days: 7 } : null;
  } catch {
    return null;
  }
}

export async function saveStreakPledge(days: 7 | 21): Promise<void> {
  await AsyncStorage.setItem(PLEDGE_KEY, JSON.stringify({ days }));
  await AsyncStorage.setItem(PLEDGE_SEEN_KEY, "1");
}

/** The first-time pledge is offered once, whether it is accepted or closed. */
export async function pledgeAlreadyOffered(): Promise<boolean> {
  if ((await AsyncStorage.getItem(PLEDGE_SEEN_KEY)) === "1") return true;
  return (await readStreakPledge()) !== null;
}

export async function markPledgeOffered(): Promise<void> {
  await AsyncStorage.setItem(PLEDGE_SEEN_KEY, "1");
}

export async function shouldShowStreakLaunch(today = localDateString()): Promise<boolean> {
  return (await AsyncStorage.getItem(LAUNCH_KEY)) !== today;
}

export async function markStreakLaunchShown(today = localDateString()): Promise<void> {
  await AsyncStorage.setItem(LAUNCH_KEY, today);
}

/**
 * Keep the first streak result of the local day. Later visits on the same day
 * rewrite analytics history, so a missed streak would otherwise look continued.
 */
export async function rememberStreakLaunchState(
  next: Omit<StreakLaunchState, "day">,
  today = localDateString(),
): Promise<StreakLaunchState> {
  try {
    const raw = await AsyncStorage.getItem(LAUNCH_STATE_KEY);
    if (raw) {
      const saved = JSON.parse(raw) as StreakLaunchState;
      if (saved?.day === today && (saved.kind === "missed" || saved.kind === "continued")) {
        return {
          day: today,
          kind: saved.kind,
          streak: next.streak,
          previous: saved.kind === "missed" ? saved.previous : next.previous,
        };
      }
    }
  } catch {
    /* store the fresh result */
  }
  const state: StreakLaunchState = { day: today, ...next };
  await AsyncStorage.setItem(LAUNCH_STATE_KEY, JSON.stringify(state));
  return state;
}

export async function markStreakRepaired(today = localDateString()): Promise<void> {
  const state = await readStreakLaunchState(today);
  await AsyncStorage.setItem(
    LAUNCH_STATE_KEY,
    JSON.stringify({
      day: today,
      kind: "continued",
      streak: state?.streak ?? 0,
      previous: state?.previous ?? 0,
      repaired: true,
    }),
  );
  await recordRepairedDay(previousLocalDate(today));
}

export async function readStreakLaunchState(today = localDateString()): Promise<StreakLaunchState | null> {
  try {
    const raw = await AsyncStorage.getItem(LAUNCH_STATE_KEY);
    if (!raw) return null;
    const saved = JSON.parse(raw) as StreakLaunchState;
    return saved?.day === today ? saved : null;
  } catch {
    return null;
  }
}

function doneDates(today: string, streak: number, claimedDays: string[]): Set<string> {
  const done = new Set(claimedDays);
  const count = Math.max(0, streak);
  for (let age = 0; age < count; age += 1) done.add(shiftDate(today, -age));
  return done;
}

/** Current calendar week, Monday through Sunday. */
export function streakWeekCells(opts: {
  today?: string;
  streak: number;
  claimedDays?: string[];
  missed?: boolean;
}): WeekCell[] {
  const today = opts.today ?? localDateString();
  const monday = shiftDate(today, -mondayIndex(today));
  const done = doneDates(today, opts.missed ? 0 : opts.streak, opts.claimedDays ?? []);
  if (opts.missed) {
    const previous = Math.max(0, opts.streak);
    for (let age = 1; age <= previous; age += 1) {
      const date = shiftDate(today, -age - 1);
      done.add(date);
    }
  }
  const yesterday = previousLocalDate(today);
  return Array.from({ length: 7 }, (_, i) => {
    const date = shiftDate(monday, i);
    const weekday = parseDate(date).getDay();
    let state: WeekCell["state"] = "idle";
    if (opts.missed && date === yesterday) state = "missed";
    else if (date === today) state = "today";
    else if (date < today && done.has(date)) state = "done";
    return { key: date, label: WEEK_LABELS[weekday] ?? "", date, state };
  });
}

/** Days completed in the Monday–Sunday week, including today when it is part of the streak. */
export function countWeekDone(opts: { today?: string; streak: number; claimedDays?: string[]; missed?: boolean }): number {
  const today = opts.today ?? localDateString();
  const cells = streakWeekCells(opts);
  const done = doneDates(today, opts.missed ? 1 : Math.max(opts.streak, 1), opts.claimedDays ?? []);
  return cells.filter((cell) => {
    if (cell.date > today) return false;
    if (cell.state === "missed") return false;
    if (opts.missed && cell.date === today) return done.has(today) || (opts.claimedDays ?? []).includes(today);
    return cell.state === "done" || cell.state === "today";
  }).length;
}

export function streakMonthCells(opts: {
  today?: string;
  year: number;
  month: number;
  streak: number;
  claimedDays?: string[];
  repairedDays?: string[];
  missed?: boolean;
}): MonthCell[] {
  const today = opts.today ?? localDateString();
  const first = new Date(opts.year, opts.month, 1);
  const firstIso = localDateString(first);
  const lead = mondayIndex(firstIso);
  const gridStart = shiftDate(firstIso, -lead);
  const daysInMonth = new Date(opts.year, opts.month + 1, 0).getDate();
  const total = Math.ceil((lead + daysInMonth) / 7) * 7;
  const claimed = opts.claimedDays ?? [];
  const done = doneDates(today, opts.missed ? 1 : opts.streak, claimed);
  const repaired = new Set(opts.repairedDays ?? []);
  const history = [...claimed, ...done].sort();
  const firstKnown = history[0];
  const yesterday = previousLocalDate(today);

  return Array.from({ length: total }, (_, i) => {
    const date = shiftDate(gridStart, i);
    const dt = parseDate(date);
    const inMonth = dt.getMonth() === opts.month && dt.getFullYear() === opts.year;
    let state: MonthCellState = "idle";
    if (!inMonth) state = "outside";
    else if (repaired.has(date)) state = "repaired";
    else if (date === today) state = "today";
    else if (date > today) state = "future";
    else if (opts.missed && date === yesterday) state = "missed";
    else if (done.has(date)) state = "done";
    else if (firstKnown && date >= firstKnown) state = "missed";
    return { key: `${date}-${i}`, date, day: dt.getDate(), inMonth, state };
  });
}
