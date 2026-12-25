import AsyncStorage from "@react-native-async-storage/async-storage";
import type { FeedItem } from "../api";
import { feedCacheMaxAgeMs, feedCacheMaxItems } from "./runtimeSettings";

const KEY = "maja_feed_snapshot_v2";
const LEGACY_KEY = "maja_feed_snapshot_v1";

/** Max cards kept on disk — enough for an instant reopen without bloating storage. */
const MAX_ITEMS = 40;
/** Drop a snapshot older than one refresh window so reopen does not paint yesterday's cards. */
export const FEED_SNAPSHOT_MAX_AGE_MS = 4 * 3600_000;

export function isLiveMoment(item: FeedItem, now = Date.now()): boolean {
  if (item.type !== "moment") return true;
  if (!item.endsAt) return true;
  const ends = Date.parse(item.endsAt);
  return !Number.isFinite(ends) || ends > now;
}

/** Cached scored trivia must have exactly four options before it can be shown again. */
export function hasTriviaOptionCount(item: FeedItem): boolean {
  if (item.type !== "moment") return true;
  const knowledge =
    item.scoringMode === "correct_option" ||
    item.cardType === "quiz" ||
    item.cardType === "trivia" ||
    Boolean(item.tags?.some((tag) => tag.slug === "quiz" || tag.slug === "trivia"));
  if (!knowledge) return true;
  return item.options?.length === 4;
}

export type FeedSnapshot = {
  ownerId: string;
  lang: string;
  items: FeedItem[];
  cursor: string | null;
  caughtUp?: boolean;
  savedAt: number;
};

const nonempty = (value: unknown): value is string => typeof value === "string" && value.trim().length > 0;

/** Skip malformed cards without throwing away the rest of the response or snapshot. */
export function isUsableFeedCard(value: unknown): value is FeedItem {
  if (!value || typeof value !== "object") return false;
  const item = value as FeedItem;
  if (item.type === "mini_game") return nonempty(item.key) && nonempty(item.title);
  if (item.type !== "moment" || !nonempty(item.id) || !nonempty(item.prompt)) return false;
  if (item.tags != null && (!Array.isArray(item.tags) || item.tags.some((tag) => !tag || !nonempty(tag.slug)))) return false;
  return Array.isArray(item.options) &&
    item.options.length >= 2 &&
    item.options.every((option) => option && nonempty(option.id) && (nonempty(option.label) || nonempty(option.imageUrl))) &&
    new Set(item.options.map((option) => option.id)).size === item.options.length &&
    hasTriviaOptionCount(item);
}

function hasMoments(items: FeedItem[]): boolean {
  return items.some((i) => i.type === "moment");
}

export function parseFeedSnapshot(value: unknown, ownerId: string, lang: string, now = Date.now()): FeedSnapshot | null {
  if (!value || typeof value !== "object") return null;
  const parsed = value as Partial<FeedSnapshot>;
  if (parsed.lang !== lang || parsed.ownerId !== ownerId || !Array.isArray(parsed.items)) return null;
  const savedAt = parsed.savedAt;
  if (typeof savedAt !== "number" || !Number.isFinite(savedAt) || savedAt <= 0 ||
      savedAt > now || now - savedAt > feedCacheMaxAgeMs()) return null;
  const seenIds = new Set<string>();
  const items = parsed.items
    .filter(isUsableFeedCard)
    .filter((item) => isLiveMoment(item, now))
    .filter((item) => item.type !== "moment" || !(item.myOptionId || item.feedTier === "played"))
    .filter((item) => {
      if (item.type !== "moment") return true;
      if (seenIds.has(item.id)) return false;
      seenIds.add(item.id);
      return true;
    })
    .slice(0, feedCacheMaxItems());
  if (!hasMoments(items)) return null;
  return {
    ownerId,
    lang,
    items,
    cursor: typeof parsed.cursor === "string" ? parsed.cursor : null,
    caughtUp: parsed.caughtUp === true,
    savedAt,
  };
}

export async function readFeedSnapshot(ownerId: string, lang: string): Promise<FeedSnapshot | null> {
  try {
    const raw = await AsyncStorage.getItem(KEY);
    return raw ? parseFeedSnapshot(JSON.parse(raw), ownerId, lang) : null;
  } catch {
    return null;
  }
}

export async function writeFeedSnapshot(snap: Omit<FeedSnapshot, "savedAt">): Promise<void> {
  try {
    const seenIds = new Set<string>();
    const items = snap.items.filter(isUsableFeedCard).filter((item) => {
      if (item.type !== "moment") return true;
      if (seenIds.has(item.id)) return false;
      seenIds.add(item.id);
      return true;
    }).slice(0, feedCacheMaxItems());
    // Never persist a games-only feed — cold start would look like polls vanished.
    if (!hasMoments(items)) return;
    const payload: FeedSnapshot = {
      ownerId: snap.ownerId,
      lang: snap.lang,
      items: items.filter((item) => item.type !== "moment" || !(item.myOptionId || item.feedTier === "played")),
      cursor: snap.cursor,
      caughtUp: snap.caughtUp === true,
      savedAt: Date.now(),
    };
    if (!hasMoments(payload.items)) return;
    await AsyncStorage.setItem(KEY, JSON.stringify(payload));
  } catch {
    /* disk full / private mode — feed still works from network */
  }
}

export async function clearFeedSnapshot(): Promise<void> {
  try {
    await AsyncStorage.multiRemove([KEY, LEGACY_KEY]);
  } catch {
    /* ignore */
  }
}
