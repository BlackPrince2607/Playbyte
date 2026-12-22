import AsyncStorage from "@react-native-async-storage/async-storage";
import type { GameSession } from "../session/types";

const PREFIX = "maja.game.inline-session.";
const MAX_AGE_MS = 24 * 60 * 60_000;

type StoredInlineSession = {
  session: GameSession;
  closed: boolean;
  savedAt: number;
};

const keyFor = (gameKey: string, cardKey: string) => `${PREFIX}${gameKey}.${cardKey}`;

function resumable(session: GameSession): boolean {
  if (session.status === "completed" || session.status === "abandoned") return false;
  return Array.isArray(session.actions) && session.actions.length > 0 || session.status === "paused" || session.status === "roundOver" || session.status === "playing";
}

export async function saveInlineSession(
  gameKey: string,
  cardKey: string,
  session: GameSession,
  closed: boolean,
): Promise<void> {
  if (session.status === "completed") {
    await clearInlineSession(gameKey, cardKey);
    return;
  }
  if (!resumable(session) && !closed) return;
  const stored: StoredInlineSession = {
    session: session.status === "abandoned" ? { ...session, status: "paused" } : session,
    closed,
    savedAt: Date.now(),
  };
  try {
    await AsyncStorage.setItem(keyFor(gameKey, cardKey), JSON.stringify(stored));
  } catch {
    /* progress remains in the mounted session and answered questions remain in history */
  }
}

export async function loadInlineSession(
  gameKey: string,
  cardKey: string,
  now = Date.now(),
): Promise<StoredInlineSession | null> {
  try {
    const raw = await AsyncStorage.getItem(keyFor(gameKey, cardKey));
    if (!raw) return null;
    const stored = JSON.parse(raw) as StoredInlineSession;
    const session = stored?.session;
    if (!session || session.schemaVersion !== 1 || session.gameKey !== gameKey) return null;
    if (session.status === "completed" || session.status === "abandoned") return null;
    if (typeof stored.savedAt !== "number" || now - stored.savedAt > MAX_AGE_MS) return null;
    if (session.engineState === undefined) return null;
    return { session, closed: Boolean(stored.closed), savedAt: stored.savedAt };
  } catch {
    return null;
  }
}

export async function clearInlineSession(gameKey: string, cardKey: string): Promise<void> {
  try {
    await AsyncStorage.removeItem(keyFor(gameKey, cardKey));
  } catch {
    /* ignore */
  }
}
