import type { FeedItem, FeedMoment } from "../api";
import { dedupeMiniGame, feedContentId, isFeedItemEligible } from "./feedEligibility";
import { isLocallyExhaustedGame } from "./exhaustedFeedGames";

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

function isQuizMoment(item: FeedItem): boolean {
  if (item.type !== "moment") return false;
  if (item.scoringMode === "correct_option") return true;
  return item.tags?.some((t) => t.slug === "quiz" || t.slug === "trivia") ?? false;
}

function isPlayedMoment(item: FeedItem): boolean {
  return item.type === "moment" && Boolean(item.myOptionId || item.feedTier === "played");
}

/** Unplayed card from the current live-trend window. */
export function isCurrentUnplayed(item: FeedItem, now = Date.now()): boolean {
  if (item.type !== "moment" || isPlayedMoment(item)) return false;
  if (item.feedTier === "backlog") return false;
  if (item.feedTier === "fresh") return true;
  if (!item.startsAt) return item.feedTier !== "seen";
  const starts = Date.parse(item.startsAt);
  return Number.isFinite(starts) && now - starts <= FEED_FRESH_MS;
}

function feedSlot(item: FeedItem): (typeof MIX_CYCLE)[number] {
  if (item.type === "mini_game") return "game";
  if (item.type === "feed_break") return "poll";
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
 * Lead with current live cards the viewer has not seen, then ones they saw but skipped.
 * Older unplayed cards follow, and already-played cards stay last.
 */
export function prioritizeUnansweredFeed(
  items: FeedItem[],
  startSlot: (typeof MIX_CYCLE)[number] = "quiz",
): FeedItem[] {
  void startSlot;
  const unseen: FeedItem[] = [];
  const seen: FeedItem[] = [];
  const answered: FeedItem[] = [];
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
    if (item.type !== "moment" || seenIds.has(item.id)) continue;
    seenIds.add(item.id);
    if (isPlayedMoment(item)) {
      if (!isQuizMoment(item)) answered.push(item);
      continue;
    }
    if (item.feedTier === "seen") seen.push(item);
    else unseen.push(item);
  }
  return [...unseen, ...seen, ...answered];
}

/**
 * Place the caught-up tick after every unplayed moment, including older backlog
 * and skipped cards, and before cards the viewer already played.
 * `hasMore` means another page can still load, so the feed is not exhausted.
 */
export function insertCaughtUpBreak(items: FeedItem[], hasMore = false): FeedItem[] {
  const cleaned = items.filter((item) => item.type !== "feed_break");
  if (hasMore) return cleaned;
  let lastUnplayed = -1;
  let sawMoment = false;
  cleaned.forEach((item, index) => {
    if (item.type !== "moment") return;
    sawMoment = true;
    if (!isPlayedMoment(item)) lastUnplayed = index;
  });
  if (!sawMoment) return cleaned;
  if (lastUnplayed === cleaned.length - 1) return cleaned;
  const at = lastUnplayed + 1;
  // Keep games that directly follow the last unplayed moment ahead of the marker.
  let end = at;
  while (end < cleaned.length && cleaned[end]?.type === "mini_game") end += 1;
  if (end >= cleaned.length) return cleaned;
  return [...cleaned.slice(0, end), { type: "feed_break", id: "caught-up" }, ...cleaned.slice(end)];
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
    if (item.type === "moment" && seenMoments.has(item.id)) continue;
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
  // Inserting a marker into the visited prefix would change the visible card's index.
  return updated.findIndex((item) => item.type === "feed_break") <= viewerIndex ? items : updated;
}

/**
 * Keep the visible card and the history behind it, including mounted game keys.
 * Put newly arrived cards after it; leave a usable tail in place if nothing new arrived.
 */
export function continueFeedRefresh(current: FeedItem[], page: FeedItem[], viewerIndex: number): FeedItem[] {
  if (!current.length) return insertCaughtUpBreak(page);
  const end = Math.min(current.length, Math.max(0, viewerIndex) + 1);
  const prefix = current.slice(0, end);
  const next = appendFeedPage(prefix, page);
  if (!next.slice(end).some((item) => item.type === "moment")) return current;
  return updateCaughtUpBreak(next, end - 1);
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
