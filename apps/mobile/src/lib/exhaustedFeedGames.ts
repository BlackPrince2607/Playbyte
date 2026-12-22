import type { FeedItem } from "../api";

const exhaustedKeys = new Set<string>();

export function isLocallyExhaustedGame(item: FeedItem): boolean {
  return item.type === "mini_game" && exhaustedKeys.has(item.key);
}

export function setLocallyExhaustedGame(key: string, exhausted: boolean): boolean {
  if (exhausted) {
    if (exhaustedKeys.has(key)) return false;
    exhaustedKeys.add(key);
    return true;
  }
  return exhaustedKeys.delete(key);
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
