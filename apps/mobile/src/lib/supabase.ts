import "react-native-url-polyfill/auto";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { createClient, type Session } from "@supabase/supabase-js";
import { AppState, type AppStateStatus } from "react-native";

const url = process.env.EXPO_PUBLIC_SUPABASE_URL ?? "";
const anon = process.env.EXPO_PUBLIC_SUPABASE_ANON_KEY ?? "";

let client: ReturnType<typeof createClient> | null = null;
let appStateBound = false;
let keepAliveTimer: ReturnType<typeof setInterval> | null = null;

/** Soft keep-alive while foregrounded so short Auth inactivity windows never fire. */
const KEEP_ALIVE_MS = 10 * 60_000;
/** Refresh when the access JWT is this close to expiring (or already expired). */
const FOREGROUND_REFRESH_SKEW_MS = 5 * 60_000;

function stopKeepAlive() {
  if (keepAliveTimer) {
    clearInterval(keepAliveTimer);
    keepAliveTimer = null;
  }
}

function refreshIfNeeded(sb: ReturnType<typeof createClient>, skewMs: number) {
  void sb.auth.getSession().then(({ data }) => {
    const expiresAt = data.session?.expires_at ?? 0;
    if (!data.session?.refresh_token) return;
    if (!expiresAt || expiresAt * 1000 < Date.now() + skewMs) {
      void sb.auth.refreshSession().catch((e) => {
        console.warn("[auth] foreground refreshSession failed", e);
      });
    }
  });
}

function startKeepAlive(sb: ReturnType<typeof createClient>) {
  stopKeepAlive();
  keepAliveTimer = setInterval(() => refreshIfNeeded(sb, FOREGROUND_REFRESH_SKEW_MS), KEEP_ALIVE_MS);
}

function bindAppStateRefresh(sb: ReturnType<typeof createClient>) {
  if (appStateBound) return;
  appStateBound = true;
  // Expo / RN: refresh while foregrounded (Supabase RN quickstart pattern).
  // Only pause on `background` — `inactive` is a brief transition (Control Center,
  // notification shade) and stopping there left timers dead until the next active.
  sb.auth.startAutoRefresh();
  startKeepAlive(sb);
  AppState.addEventListener("change", (state: AppStateStatus) => {
    if (state === "active") {
      sb.auth.startAutoRefresh();
      startKeepAlive(sb);
      // Cold resume after hours: access JWT is often already expired. Kick a refresh
      // immediately so API calls do not race an expired Bearer token.
      refreshIfNeeded(sb, 60_000);
    } else if (state === "background") {
      sb.auth.stopAutoRefresh();
      stopKeepAlive();
    }
  });
}

export function isSupabaseConfigured() {
  return Boolean(url && anon);
}

export function getSupabase() {
  if (!url || !anon) {
    throw new Error("EXPO_PUBLIC_SUPABASE_URL and EXPO_PUBLIC_SUPABASE_ANON_KEY are required.");
  }
  if (!client) {
    client = createClient(url, anon, {
      auth: {
        storage: AsyncStorage,
        autoRefreshToken: true,
        persistSession: true,
        detectSessionInUrl: false,
      },
    });
    bindAppStateRefresh(client);
  }
  return client;
}

export function sessionAccessToken(session: Session | null) {
  return session?.access_token ?? null;
}

/** Drop a corrupt persisted session without hitting the network. */
export async function clearLocalSupabaseSession() {
  if (!isSupabaseConfigured()) return;
  try {
    await getSupabase().auth.signOut({ scope: "local" });
  } catch (e) {
    console.warn("[auth] clearLocalSupabaseSession failed", e);
  }
}
