import type { FeedItem, FeedMoment } from "../api";
import { dedupeMiniGame, feedContentId, isFeedItemEligible } from "./feedEligibility";
import { isLocallyExhaustedGame } from "./exhaustedFeedGames";
import { feedFreshMs, feedMixCycle, type MixSlot } from "./runtimeSettings";

const baseKey = (item: FeedItem) =>
  item.type === "moment" ? `m:${item.id}` : item.type === "feed_break" ? `b:${item.id}` : `g:${item.key}`;

/** How many items back a moment must be before it may show again; the server loops through moments forever. */
export const MOMENT_REPEAT_GAP = 20;

/** Matches the server fresh window: cards that started in the last day are current live trends. */
export const FEED_FRESH_MS = 24 * 3600_000;

/** Cards kept loaded ahead of the viewer; a feed page takes a few swipes to arrive, so fetching starts this early. */
export const FEED_PREFETCH_AHEAD = 8;

/** Matches the server fill_page cycle: trivia → game → poll → repeat. */
const MIX_CYCLE = ["quiz", "game", "poll"] as const;

function mixCycle(): MixSlot[] {
  const cycle = feedMixCycle();
  return cycle.length === 3 ? cycle : [...MIX_CYCLE];
}

function isQuizMoment(item: FeedItem): boolean {
  if (item.type !== "moment") return false;
  if (item.scoringMode === "correct_option") return true;
  return item.tags?.some((t) => t.slug === "quiz" || t.slug === "trivia") ?? false;
}

function isPlayedMoment(item: FeedItem): boolean {
  return item.type === "moment" && Boolean(item.myOptionId || item.feedTier === "played");
}

/** Cards this viewer already saw, skipped, or answered must not come back as new feed cards. */
export function isConsumedMoment(item: FeedItem): boolean {
  return item.type === "moment" && Boolean(item.myOptionId || item.feedTier === "played" || item.feedTier === "seen");
}

const CAUGHT_UP_BREAK: FeedItem = { type: "feed_break", id: "caught-up" };

/** True when this viewer has no more unseen moments, even if game pages can still load. */
export function feedCaughtUp(page: { items: FeedItem[]; cursor: string | null; caughtUp?: boolean }): boolean {
  if (!page.cursor) return true;
  if (typeof page.caughtUp === "boolean") return page.caughtUp;
  return !page.items.some((item) => item.type === "moment");
}

/** Unplayed card from the current live-trend window. */
export function isCurrentUnplayed(item: FeedItem, now = Date.now()): boolean {
  if (item.type !== "moment" || isPlayedMoment(item)) return false;
  if (item.feedTier === "backlog") return false;
  if (item.feedTier === "fresh") return true;
  if (!item.startsAt) return item.feedTier !== "seen";
  const starts = Date.parse(item.startsAt);
  return Number.isFinite(starts) && now - starts <= feedFreshMs();
}

function feedSlot(item: FeedItem): MixSlot {
  if (item.type === "mini_game") return "game";
  if (item.type === "feed_break") return "poll";
  if (isQuizMoment(item)) return "quiz";
  return "poll";
}

/** Slot that should follow `item` in the trivia → game → poll cycle. */
export function cadenceAfter(item: FeedItem | undefined): MixSlot {
  const cycle = mixCycle();
  if (!item) return cycle[0] ?? "quiz";
  const at = cycle.indexOf(feedSlot(item));
  return cycle[(at + 1) % cycle.length]!;
}

/**
 * Restore trivia → game → poll cadence after answered cards are removed.
 * `startSlot` continues a page that ended mid-cycle.
 * Keeping relative order alone leaves poll runs when trivia was answered mid-cycle.
 */
export function remixFeedCadence(
  items: FeedItem[],
  startSlot: MixSlot = "quiz",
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
  const queues: Record<MixSlot, FeedItem[]> = {
    quiz: quizzes,
    game: games,
    poll: polls,
  };
  const cycle = mixCycle();
  let phase = Math.max(0, cycle.indexOf(startSlot));
  let stalled = 0;
  const total = items.length;
  while (out.length < total && stalled < cycle.length) {
    const slot = cycle[phase % cycle.length]!;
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
 * New cards first, then cards this viewer saw or skipped and has not answered.
 * Answered cards stay out. Current-session cards stay on screen until the feed is replaced.
 */
export function prioritizeUnansweredFeed(
  items: FeedItem[],
  startSlot: MixSlot = "quiz",
): FeedItem[] {
  const unseen: FeedItem[] = [];
  const replay: FeedItem[] = [];
  const seenIds = new Set<string>();
  const seenGames = new Set<string>();
  for (const item of items) {
    if (item.type === "feed_break") continue;
    if (!isFeedItemEligible(item) || isLocallyExhaustedGame(item)) continue;
    if (item.type === "mini_game") {
      const identity = feedContentId(item);
      if (dedupeMiniGame(item) && seenGames.has(identity)) continue;
      if (dedupeMiniGame(item)) seenGames.add(identity);
      unseen.push(item);
      continue;
    }
    if (item.type !== "moment" || seenIds.has(item.id) || isPlayedMoment(item)) continue;
    seenIds.add(item.id);
    if (item.feedTier === "seen") replay.push(item);
    else unseen.push(item);
  }
  return [...remixFeedCadence(unseen, startSlot), ...remixFeedCadence(replay)];
}

/**
 * Show the caught-up tick once this viewer's new moments are finished.
 * `hasMore` means another page of new moments can still load.
 */
export function insertCaughtUpBreak(items: FeedItem[], hasMore = false): FeedItem[] {
  const cleaned = items.filter((item) => item.type !== "feed_break");
  const fresh: FeedItem[] = [];
  const replay: FeedItem[] = [];
  const played: FeedItem[] = [];
  for (const item of cleaned) {
    if (item.type === "moment" && isPlayedMoment(item)) played.push(item);
    else if (item.type === "moment" && item.feedTier === "seen") replay.push(item);
    else fresh.push(item);
  }
  // Skipped cards wait until every page of new cards has loaded.
  if (hasMore) return [...fresh, ...played];
  if (fresh.some((item) => item.type === "moment")) return [...fresh, CAUGHT_UP_BREAK, ...replay];
  return [CAUGHT_UP_BREAK, ...fresh, ...replay];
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
    current.flatMap((i) => (i.type === "moment" ? [i.id] : [])),
  );
  const seenGames = new Set(
    current.flatMap((i) => (i.type === "mini_game" ? [feedContentId(i)] : [])),
  );
  const added: FeedItem[] = [];
  let last = current[current.length - 1];
  for (const item of page) {
    if (!isFeedItemEligible(item) || isLocallyExhaustedGame(item)) continue;
    if (item.type === "moment" && (seenMoments.has(item.id) || isPlayedMoment(item))) continue;
    if (item.type === "mini_game" && dedupeMiniGame(item) && seenGames.has(feedContentId(item))) continue;
    if (item.type === "mini_game" && !dedupeMiniGame(item) && last?.type === "mini_game" && last.key === item.key) continue;
    if (item.type === "moment") seenMoments.add(item.id);
    if (item.type === "mini_game" && dedupeMiniGame(item)) seenGames.add(feedContentId(item));
    added.push(item);
    last = item;
  }
  return added.length ? [...current, ...added] : current;
}

/** Reposition the caught-up marker only if the viewer hasn't reached it yet. */
export function updateCaughtUpBreak(items: FeedItem[], viewerIndex: number, hasMore = false): FeedItem[] {
  const marker = items.findIndex((item) => item.type === "feed_break");
  if (marker >= 0 && marker <= viewerIndex) return items;
  const updated = insertCaughtUpBreak(items, hasMore);
  // Inserting a marker before the visible card would change its index.
  return updated.findIndex((item) => item.type === "feed_break") < viewerIndex ? items : updated;
}

/**
 * Keep the visible card and the history behind it, including mounted game keys.
 * Put newly arrived cards after it; leave a usable tail in place if nothing new arrived.
 */
export function continueFeedRefresh(
  current: FeedItem[],
  page: FeedItem[],
  viewerIndex: number,
  hasMore = false,
): FeedItem[] {
  if (!current.length) return insertCaughtUpBreak(page, hasMore);
  const end = Math.min(current.length, Math.max(0, viewerIndex) + 1);
  const prefix = current.slice(0, end);
  const next = appendFeedPage(prefix, page);
  if (!next.slice(end).some((item) => item.type === "moment")) {
    return hasMore ? current : updateCaughtUpBreak(current, viewerIndex, false);
  }
  return updateCaughtUpBreak(next, end - 1, hasMore);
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
