import AsyncStorage from "@react-native-async-storage/async-storage";
import * as Application from "expo-application";
import { Platform } from "react-native";
import {
  decideForceUpdateFor,
  parseAppConfig,
  type AppConfig,
  type ForceUpdateDecision,
} from "./appConfigLogic";
import { getApiBaseUrl } from "./env";
import { ANDROID_PACKAGE, PLAY_STORE_URL } from "./links";
import { applyPublicRuntimeConfig } from "./runtimeSettings";

export type { AppConfig, ForceUpdateDecision, PlatformAppConfig } from "./appConfigLogic";
export { decideForceUpdateFor } from "./appConfigLogic";

const CACHE_KEY = "maja_app_config_v1";
const FETCH_TIMEOUT_MS = 8_000;

async function readCachedConfig(): Promise<AppConfig | null> {
  try {
    const raw = await AsyncStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const parsed = parseAppConfig(JSON.parse(raw));
    if (parsed) applyPublicRuntimeConfig(parsed);
    return parsed;
  } catch {
    return null;
  }
}

async function writeCachedConfig(config: AppConfig): Promise<void> {
  try {
    await AsyncStorage.setItem(CACHE_KEY, JSON.stringify(config));
  } catch {
    /* ignore */
  }
}

async function fetchRemoteConfig(): Promise<AppConfig | null> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const res = await fetch(`${getApiBaseUrl()}/v1/app-config`, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal: controller.signal,
    });
    if (!res.ok) return null;
    const body = await res.json();
    const parsed = parseAppConfig(body);
    if (parsed) applyPublicRuntimeConfig(body);
    return parsed;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/** Prefer a fresh remote config; fall back to the last good response when offline. */
export async function loadAppConfig(): Promise<AppConfig | null> {
  const remote = await fetchRemoteConfig();
  if (remote) {
    void writeCachedConfig(remote);
    return remote;
  }
  return readCachedConfig();
}

export function currentNativeBuild(): number {
  const raw = Application.nativeBuildVersion;
  const n = raw ? Number.parseInt(raw, 10) : 0;
  return Number.isFinite(n) ? n : 0;
}

export function currentNativeVersion(): string {
  return Application.nativeApplicationVersion ?? "";
}

export function decideForceUpdate(config: AppConfig | null): ForceUpdateDecision {
  return decideForceUpdateFor(config, {
    platform: Platform.OS,
    build: currentNativeBuild(),
    version: currentNativeVersion(),
    fallbackStoreUrl: PLAY_STORE_URL || `https://play.google.com/store/apps/details?id=${ANDROID_PACKAGE}`,
  });
}

export function playStoreDeepLink(storeUrl?: string | null): string {
  if (Platform.OS === "android") {
    return `market://details?id=${ANDROID_PACKAGE}`;
  }
  return storeUrl?.trim() || PLAY_STORE_URL;
}
