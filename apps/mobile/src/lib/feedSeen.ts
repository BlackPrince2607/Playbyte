import AsyncStorage from "@react-native-async-storage/async-storage";
import type { FeedItem } from "../api";
import { isConsumedMoment } from "./feedPages";

const keyFor = (ownerId: string) => `maja_feed_seen:${ownerId}`;
const memory = new Map<string, Set<string>>();
let pendingWrite = Promise.resolve();

function asIds(value: unknown): Set<string> {
  if (!Array.isArray(value)) return new Set();
  return new Set(value.filter((id): id is string => typeof id === "string" && id.length > 0));
}

export async function getSeenMomentIds(ownerId: string): Promise<Set<string>> {
  const cached = memory.get(ownerId);
  if (cached) return new Set(cached);
  try {
    const raw = await AsyncStorage.getItem(keyFor(ownerId));
    const ids = raw ? asIds(JSON.parse(raw)) : new Set<string>();
    memory.set(ownerId, ids);
    return new Set(ids);
  } catch {
    return new Set();
  }
}

export function rememberSeenMoment(ownerId: string, momentId: string): Promise<void> {
  const write = pendingWrite.then(async () => {
    const current = memory.get(ownerId) ?? (await getSeenMomentIds(ownerId));
    if (current.has(momentId)) {
      memory.set(ownerId, current);
      return;
    }
    current.add(momentId);
    memory.set(ownerId, current);
    await AsyncStorage.setItem(keyFor(ownerId), JSON.stringify([...current]));
  });
  pendingWrite = write.catch(() => {});
  return write;
}

/** Drop answered cards. Seen or skipped cards stay only when the server marks them as replay. */
export function withoutRepeatedMoments(
  items: FeedItem[],
  seenIds: ReadonlySet<string>,
  answers: Record<string, string> = {},
): FeedItem[] {
  return items.filter((item) => {
    if (item.type !== "moment") return true;
    if (answers[item.id] || item.myOptionId || item.feedTier === "played") return false;
    if (item.feedTier === "seen") return true;
    if (seenIds.has(item.id) || isConsumedMoment(item)) return false;
    return true;
  });
}
