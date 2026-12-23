import AsyncStorage from "@react-native-async-storage/async-storage";
import type { FeedItem } from "../api";

const STORAGE_KEY = "maja.feed.exhausted-games";
const exhaustedKeys = new Set<string>();
let hydrated = false;

export function isLocallyExhaustedGame(item: FeedItem): boolean {
  return item.type === "mini_game" && exhaustedKeys.has(item.key);
}

function persistExhaustedGames(): void {
  void AsyncStorage.setItem(STORAGE_KEY, JSON.stringify([...exhaustedKeys])).catch(() => {});
}

/** Restore the last known exhausted games before the feed paints. */
export async function hydrateLocallyExhaustedGames(): Promise<void> {
  if (hydrated) return;
  hydrated = true;
  try {
    const raw = await AsyncStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return;
    for (const key of parsed) {
      if (typeof key === "string" && key) exhaustedKeys.add(key);
    }
  } catch {
    /* the live check still hides exhausted games once it finishes */
  }
}

export function setLocallyExhaustedGame(key: string, exhausted: boolean): boolean {
  if (exhausted) {
    if (exhaustedKeys.has(key)) return false;
    exhaustedKeys.add(key);
    persistExhaustedGames();
    return true;
  }
  const removed = exhaustedKeys.delete(key);
  if (removed) persistExhaustedGames();
  return removed;
}

/** Remove exhausted content games ahead of the viewer. Cards already reached stay in place. */
export function dropExhaustedAhead(items: FeedItem[], viewerIndex: number): FeedItem[] {
  const keepThrough = Math.max(0, viewerIndex);
  let changed = false;
  const next = items.filter((item, index) => {
    if (index <= keepThrough || !isLocallyExhaustedGame(item)) return true;
    changed = true;
    return false;
  });
  return changed ? next : items;
}
