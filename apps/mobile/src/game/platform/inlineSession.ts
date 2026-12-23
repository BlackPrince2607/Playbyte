import AsyncStorage from "@react-native-async-storage/async-storage";
import type { GameSession } from "../session/types";

type SessionStorage = {
  getItem(key: string): Promise<string | null>;
  setItem(key: string, value: string): Promise<void>;
  removeItem(key: string): Promise<void>;
};

let storage: SessionStorage = AsyncStorage;

/** Test hook so session restore can run without the React Native storage module. */
export function setInlineSessionStorage(next: SessionStorage): void {
  storage = next;
}

const PREFIX = "maja.game.inline-session.";
const MAX_AGE_MS = 24 * 60 * 60_000;

type StoredInlineSession = {
  session: GameSession;
  closed: boolean;
  savedAt: number;
};

const keyFor = (gameKey: string, cardKey: string) => `${PREFIX}${gameKey}.${cardKey}`;
const resumeKeyFor = (gameKey: string) => `${PREFIX}${gameKey}.resume`;

function resumable(session: GameSession): boolean {
  if (session.status === "completed" || session.status === "abandoned") return false;
  return Array.isArray(session.actions) && session.actions.length > 0 || session.status === "paused" || session.status === "roundOver" || session.status === "playing";
}

function parseStored(raw: string | null, gameKey: string, now: number): StoredInlineSession | null {
  if (!raw) return null;
  const stored = JSON.parse(raw) as StoredInlineSession;
  const session = stored?.session;
  if (!session || session.schemaVersion !== 1 || session.gameKey !== gameKey) return null;
  if (session.status === "completed" || session.status === "abandoned") return null;
  if (typeof stored.savedAt !== "number" || now - stored.savedAt > MAX_AGE_MS) return null;
  if (session.engineState === undefined) return null;
  return { session, closed: Boolean(stored.closed), savedAt: stored.savedAt };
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
    const payload = JSON.stringify(stored);
    await storage.setItem(keyFor(gameKey, cardKey), payload);
    await storage.setItem(resumeKeyFor(gameKey), payload);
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
    const exact = parseStored(await storage.getItem(keyFor(gameKey, cardKey)), gameKey, now);
    if (exact) return exact;
    // Feed revision changes can rewrite the card key. Restore the latest session for this game.
    const migrated = parseStored(await storage.getItem(resumeKeyFor(gameKey)), gameKey, now);
    if (!migrated) return null;
    await saveInlineSession(gameKey, cardKey, migrated.session, migrated.closed);
    return migrated;
  } catch {
    return null;
  }
}

export async function clearInlineSession(gameKey: string, cardKey: string): Promise<void> {
  try {
    await storage.removeItem(keyFor(gameKey, cardKey));
    await storage.removeItem(resumeKeyFor(gameKey));
  } catch {
    /* ignore */
  }
}
