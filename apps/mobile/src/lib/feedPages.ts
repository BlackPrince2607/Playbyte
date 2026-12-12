import type { FeedItem, FeedMoment } from "../api";

const baseKey = (item: FeedItem) => (item.type === "moment" ? `m:${item.id}` : `g:${item.key}`);

/** How many items back a moment must be before it may show again; the server loops through moments forever. */
export const MOMENT_REPEAT_GAP = 20;

/** Cards kept loaded ahead of the viewer; a feed page takes a few swipes to arrive, so fetching starts this early. */
export const FEED_PREFETCH_AHEAD = 8;

/** Matches the server fill_page cycle: trivia → game → poll → repeat. */
const MIX_CYCLE = ["quiz", "game", "poll"] as const;

function isQuizMoment(item: FeedMoment): boolean {
  if (item.scoringMode === "correct_option") return true;
  return item.tags?.some((t) => t.slug === "quiz" || t.slug === "trivia") ?? false;
}

function feedSlot(item: FeedItem): (typeof MIX_CYCLE)[number] {
  if (item.type === "mini_game") return "game";
  if (isQuizMoment(item)) return "quiz";
  return "poll";
}

/** Slot that should follow `item` in the trivia → game → poll cycle. */
export function cadenceAfter(item: FeedItem | undefined): (typeof MIX_CYCLE)[number] {
  if (!item) return "quiz";
  const at = MIX_CYCLE.indexOf(feedSlot(item));
  return MIX_CYCLE[(at + 1) % MIX_CYCLE.length]!;
}

/**
 * Restore trivia → game → poll cadence after answered cards are removed.
 * `startSlot` continues a page that ended mid-cycle.
 * Keeping relative order alone leaves poll runs when trivia was answered mid-cycle.
 */
export function remixFeedCadence(
  items: FeedItem[],
  startSlot: (typeof MIX_CYCLE)[number] = "quiz",
): FeedItem[] {
  const quizzes: FeedItem[] = [];
  const polls: FeedItem[] = [];
  const games: FeedItem[] = [];
  for (const item of items) {
    if (item.type === "mini_game") games.push(item);
    else if (isQuizMoment(item)) quizzes.push(item);
    else polls.push(item);
  }
  const out: FeedItem[] = [];
  const queues: Record<(typeof MIX_CYCLE)[number], FeedItem[]> = {
    quiz: quizzes,
    game: games,
    poll: polls,
  };
  let phase = Math.max(0, MIX_CYCLE.indexOf(startSlot));
  let stalled = 0;
  const total = items.length;
  while (out.length < total && stalled < MIX_CYCLE.length) {
    const slot = MIX_CYCLE[phase % MIX_CYCLE.length]!;
    phase += 1;
    const next = queues[slot].shift();
    if (next) {
      out.push(next);
      stalled = 0;
    } else {
      stalled += 1;
    }
  }
  for (const q of [quizzes, games, polls]) out.push(...q);
  return out;
}

/**
 * Push polls/quizzes the viewer already answered to the end so reopen / cache paint
 * leads with fresh cards, then re-mix the unanswered head so trivia/games stay early.
 */
export function prioritizeUnansweredFeed(
  items: FeedItem[],
  startSlot: (typeof MIX_CYCLE)[number] = "quiz",
): FeedItem[] {
  const head: FeedItem[] = [];
  const answered: FeedItem[] = [];
  for (const item of items) {
    if (item.type === "moment" && item.myOptionId) answered.push(item);
    else head.push(item);
  }
  if (!answered.length) return remixFeedCadence(items, startSlot);
  return [...remixFeedCadence(head, startSlot), ...answered];
}

/**
 * Order a newly fetched page so it continues trivia → game → poll after the cards
 * already on screen. A fresh feed still opens on trivia.
 */
export function alignFeedPage(current: FeedItem[], page: FeedItem[]): FeedItem[] {
  return prioritizeUnansweredFeed(page, cadenceAfter(current[current.length - 1]));
}

/** Appends the next feed page: moments shown within the last few items are skipped, and a game never follows itself. */
export function appendFeedPage(current: FeedItem[], page: FeedItem[]): FeedItem[] {
  const seenMoments = new Set(
    current.slice(-MOMENT_REPEAT_GAP).flatMap((i) => (i.type === "moment" ? [i.id] : [])),
  );
  const added: FeedItem[] = [];
  let last = current[current.length - 1];
  for (const item of page) {
    if (item.type === "moment" && seenMoments.has(item.id)) continue;
    if (item.type === "mini_game" && last?.type === "mini_game" && last.key === item.key) continue;
    if (item.type === "moment") seenMoments.add(item.id);
    added.push(item);
    last = item;
  }
  return added.length ? [...current, ...added] : current;
}

/**
 * Soft refresh: keep the in-progress feed and stitch the new page onto the end so fresh
 * questions appear after a swipe or two. Returns null when the server has no moments but
 * the viewer still does — never collapse an active feed to games-only.
 * If the viewer is already stuck on games-only (stale cache / empty pool) and the server
 * has moments again, replace with that page instead of burying polls behind a games pile.
 */
export function continueFeedRefresh(current: FeedItem[], page: FeedItem[]): FeedItem[] | null {
  if (!current.length) return null;
  const pageHasMoments = page.some((i) => i.type === "moment");
  const currentHasMoments = current.some((i) => i.type === "moment");
  if (!pageHasMoments && currentHasMoments) return null;
  if (!currentHasMoments && pageHasMoments) return page;
  return appendFeedPage(current, page);
}

/** List keys that stay stable as pages are appended, even though games repeat across pages. */
export function feedKeys(items: FeedItem[]): string[] {
  const seen = new Map<string, number>();
  return items.map((item) => {
    const key = baseKey(item);
    const n = seen.get(key) ?? 0;
    seen.set(key, n + 1);
    return n ? `${key}:${n}` : key;
  });
}

/**
 * Stable inline-game seed for one feed card occurrence.
 * Same revision + list key → same question after swipe-away remounts; bump revision only on
 * replace refresh so pull-to-refresh / language swap still reshuffles.
 */
export function inlineFeedSeed(feedRevision: number, cardKey: string): string {
  return `feed:${feedRevision}:${cardKey}`;
}
