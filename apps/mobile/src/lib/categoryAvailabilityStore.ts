import AsyncStorage from "@react-native-async-storage/async-storage";
import { useEffect, useState } from "react";
import {
  applyDisabledCategories,
  parseDisabledCategoriesField,
  subscribeCategoryAvailability,
} from "./categoryAvailability";
import { getApiBaseUrl } from "./env";
import { applyPublicRuntimeConfig } from "./runtimeSettings";

const KEY = "maja_disabled_categories_v1";
const FETCH_TIMEOUT_MS = 8_000;

let diskLoaded = false;
let inflight: Promise<void> | null = null;

async function readDisk(): Promise<void> {
  if (diskLoaded) return;
  diskLoaded = true;
  try {
    const raw = await AsyncStorage.getItem(KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw) as unknown;
    if (Array.isArray(parsed)) applyDisabledCategories(parsed.filter((slug): slug is string => typeof slug === "string"));
  } catch {
    /* keep the in-memory default */
  }
}

async function refresh(): Promise<void> {
  await readDisk();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const res = await fetch(`${getApiBaseUrl()}/v1/app-config`, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal: controller.signal,
    });
    if (!res.ok) return;
    const body = (await res.json()) as unknown;
    applyPublicRuntimeConfig(body);
    const parsed = parseDisabledCategoriesField(body);
    // A reachable server without the field is an older API. Keep the safe default hidden.
    const next = parsed ?? ["maths", "math-puzzles", "word-puzzles"];
    applyDisabledCategories(next);
    await AsyncStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    /* offline: the last saved list, or the default hide list, stays in force */
  } finally {
    clearTimeout(timer);
  }
}

/** Check backend category availability before showing cached or local category surfaces. */
export function ensureCategoryAvailability(): Promise<void> {
  if (!inflight) {
    inflight = refresh().finally(() => {
      inflight = null;
    });
  }
  return inflight;
}

export function useCategoryAvailability(): number {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const unsubscribe = subscribeCategoryAvailability(() => setTick((value) => value + 1));
    void ensureCategoryAvailability();
    return unsubscribe;
  }, []);
  return tick;
}
