import AsyncStorage from "@react-native-async-storage/async-storage";
import { api, getUserAccessToken } from "../../api";
import { expandQuestionHistory } from "../content/questionInventory";
import { answeredQuestionId } from "../content/questionEvents";
import { createRequestCoalescer } from "./historyCoalesce";
import { gameBus, recentIdsStore } from "./services";

export { answeredQuestionId, emojiGraphemes } from "../content/questionEvents";

const PENDING_KEY = "maja.game.question-history.pending";
const ANSWERED_KEY = "maja.game.question-history.answered";
const historyListeners = new Set<() => void>();

export function onQuestionHistoryChange(listener: () => void): () => void {
  historyListeners.add(listener);
  return () => {
    historyListeners.delete(listener);
  };
}

async function readAnswered(): Promise<string[]> {
  try {
    const raw = await AsyncStorage.getItem(ANSWERED_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((id): id is string => typeof id === "string" && id.length > 0);
  } catch {
    return [];
  }
}

async function rememberAnswered(itemId: string): Promise<void> {
  try {
    const answered = await readAnswered();
    if (answered.includes(itemId)) return;
    await AsyncStorage.setItem(ANSWERED_KEY, JSON.stringify([...answered, itemId]));
  } catch {
    /* recent-id history still keeps the answered question within its window */
  }
}

type PendingEntry = { itemId: string; gameKey: string; engine: string; variation: string };

async function readPending(): Promise<PendingEntry[]> {
  try {
    const raw = await AsyncStorage.getItem(PENDING_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (entry): entry is PendingEntry =>
        !!entry &&
        typeof entry === "object" &&
        typeof (entry as PendingEntry).itemId === "string" &&
        typeof (entry as PendingEntry).gameKey === "string",
    );
  } catch {
    return [];
  }
}

async function writePending(entries: PendingEntry[]): Promise<void> {
  try {
    if (!entries.length) await AsyncStorage.removeItem(PENDING_KEY);
    else await AsyncStorage.setItem(PENDING_KEY, JSON.stringify(entries.slice(-500)));
  } catch {
    /* local recent-id history still keeps the answered question */
  }
}

async function upload(entries: PendingEntry[]): Promise<boolean> {
  if (!entries.length) return true;
  const groups = new Map<string, string[]>();
  for (const entry of entries) {
    const list = groups.get(entry.gameKey) ?? [];
    list.push(entry.itemId);
    groups.set(entry.gameKey, list);
  }
  try {
    for (const [gameKey, itemIds] of groups) {
      await api("/v1/content/exposures", {
        method: "POST",
        body: JSON.stringify({ itemIds: [...new Set(itemIds)], gameKey, status: "COMPLETED" }),
      });
    }
    return true;
  } catch {
    return false;
  }
}

let syncing: Promise<void> | null = null;

/** Send locally saved answered questions that have not reached the server yet. */
export function syncPendingQuestionHistory(): Promise<void> {
  if (syncing) return syncing;
  syncing = (async () => {
    const pending = await readPending();
    if (!pending.length) return;
    if (await upload(pending)) {
      const sent = new Set(pending.map((entry) => `${entry.gameKey}:${entry.itemId}`));
      const latest = await readPending();
      await writePending(latest.filter((entry) => !sent.has(`${entry.gameKey}:${entry.itemId}`)));
    }
  })().finally(() => {
    syncing = null;
  });
  return syncing;
}

/** Save one answered question on the device immediately, then try to send it to the server. */
export async function recordAnsweredQuestion(entry: PendingEntry): Promise<void> {
  await recentIdsStore.record(entry.engine, entry.variation, [entry.itemId]).catch(() => {});
  await rememberAnswered(entry.itemId);
  resetQuestionHistoryCoalescing();
  for (const listener of historyListeners) listener();
  const pending = await readPending();
  if (!pending.some((item) => item.itemId === entry.itemId && item.gameKey === entry.gameKey)) {
    pending.push(entry);
    await writePending(pending);
  }
  await syncPendingQuestionHistory();
}

/** Question ids saved locally, including uploads that are still waiting for a connection. */
export async function pendingQuestionIds(): Promise<string[]> {
  return (await readPending()).map((entry) => entry.itemId);
}

type SharedHistory = { itemIds?: string[]; completedItemIds?: string[] };

const sharedHistory = createRequestCoalescer<SharedHistory>(5_000);

export function resetQuestionHistoryCoalescing(): void {
  sharedHistory.reset();
}

function loadSharedQuestionHistory(): Promise<SharedHistory> {
  return sharedHistory.load(() => api<SharedHistory>("/v1/content/exposures"), getUserAccessToken() ?? "signed-out");
}

/** History shared by inline feed games and full-screen games: local, pending, and server. */
export async function loadQuestionHistory(engine: string, variation: string): Promise<string[]> {
  const local = await recentIdsStore.get(engine, variation).catch(() => [] as string[]);
  const pending = await pendingQuestionIds();
  const answered = await readAnswered();
  void syncPendingQuestionHistory();
  try {
    const shared = await loadSharedQuestionHistory();
    // itemIds also contains questions that were fetched or displayed. Only completed items are answered.
    return expandQuestionHistory([...local, ...answered, ...pending, ...(shared.completedItemIds ?? [])]);
  } catch {
    return expandQuestionHistory([...local, ...answered, ...pending]);
  }
}

let recording = false;

/** Record each answered question as soon as its answer event is emitted, in every game surface. */
export function startQuestionHistoryRecording(): void {
  if (recording) return;
  recording = true;
  gameBus.addSink((event) => {
    const itemId = answeredQuestionId(event);
    if (itemId) {
      void recordAnsweredQuestion({
        itemId,
        gameKey: event.gameKey,
        engine: event.engineId,
        variation: event.variation,
      });
    }
    if (event.type === "GAME_ABANDONED" || event.type === "GAME_COMPLETED") {
      void syncPendingQuestionHistory();
    }
  });
  void syncPendingQuestionHistory();
}
