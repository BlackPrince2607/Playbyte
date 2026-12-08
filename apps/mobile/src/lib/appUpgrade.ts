import AsyncStorage from "@react-native-async-storage/async-storage";
import * as Application from "expo-application";
import { clearAssetCache } from "../game/platform/assetCache";
import { clearContentCache } from "../game/platform/content";
import { sessionStore } from "../game/platform/services";
import { clearFeedSnapshot } from "./feedCache";
import { clearProfileCache } from "./profileCache";

const LAST_BUILD_KEY = "maja_last_native_build_v1";
const LAST_VERSION_KEY = "maja_last_native_version_v1";

/**
 * Clears ephemeral caches that go stale across native upgrades
 * (content packs, media, feed snapshot, profile snapshot, in-progress game session).
 * Does not touch auth, onboarding, language, streak, or unsent analytics/submit queues.
 */
export async function clearUpgradeCaches(): Promise<void> {
  await Promise.allSettled([
    clearAssetCache(),
    clearContentCache(),
    clearFeedSnapshot(),
    sessionStore.clear(),
  ]);
  clearProfileCache();
}

/**
 * Runs once per native build/version change, before AppProvider reads disk caches.
 * Fresh installs only stamp the current build — nothing to clear yet.
 */
export async function runUpgradeMigration(): Promise<{ upgraded: boolean; build: string; version: string }> {
  const build = Application.nativeBuildVersion ?? "";
  const version = Application.nativeApplicationVersion ?? "";

  let previousBuild: string | null = null;
  let previousVersion: string | null = null;
  try {
    previousBuild = await AsyncStorage.getItem(LAST_BUILD_KEY);
    previousVersion = await AsyncStorage.getItem(LAST_VERSION_KEY);
  } catch {
    /* continue */
  }

  const isFresh = previousBuild == null && previousVersion == null;
  const changed = previousBuild !== build || previousVersion !== version;
  const upgraded = !isFresh && changed;

  if (upgraded) {
    await clearUpgradeCaches();
  }

  try {
    await AsyncStorage.multiSet([
      [LAST_BUILD_KEY, build],
      [LAST_VERSION_KEY, version],
    ]);
  } catch {
    /* ignore */
  }

  return { upgraded, build, version };
}
