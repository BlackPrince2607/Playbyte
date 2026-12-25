import type { FeedItem } from "../api";
import { GAME_INTERESTS } from "./feedInterests";
import { gameRemotelyDisabled } from "./runtimeSettings";

/** Matches the backend default until app-config reports the live disabled list. */
export const DEFAULT_DISABLED_CATEGORIES = ["maths", "math-puzzles", "word-puzzles"] as const;

let disabled = new Set<string>(DEFAULT_DISABLED_CATEGORIES);
const listeners = new Set<() => void>();

export function disabledCategorySlugs(): ReadonlySet<string> {
  return disabled;
}

export function applyDisabledCategories(slugs: readonly string[] | null | undefined): void {
  disabled = slugs
    ? new Set(slugs.map((slug) => slug.trim()).filter(Boolean))
    : new Set(DEFAULT_DISABLED_CATEGORIES);
  for (const listener of listeners) listener();
}

export function subscribeCategoryAvailability(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** `null` means the server did not send a list, so the client keeps the safe default. */
export function parseDisabledCategoriesField(raw: unknown): string[] | null {
  if (!raw || typeof raw !== "object") return null;
  const value = (raw as { disabledCategories?: unknown }).disabledCategories;
  if (!Array.isArray(value)) return null;
  return value.filter((slug): slug is string => typeof slug === "string" && slug.trim().length > 0);
}

export function categorySlugAvailable(slug?: string | null): boolean {
  if (!slug) return true;
  return !disabled.has(slug);
}

export function gameKeyAvailable(key: string): boolean {
  if (gameRemotelyDisabled(key)) return false;
  const mapped = GAME_INTERESTS[key];
  if (!mapped) return true;
  return mapped.some((slug) => categorySlugAvailable(slug));
}

export function packAllowed(packId: string): boolean {
  if (packId === "emoji_phrase") return gameKeyAvailable("emoji_phrase") || gameKeyAvailable("emoji_word");
  return true;
}

export function filterFeedByAvailability(items: FeedItem[]): FeedItem[] {
  return items.filter((item) => {
    if (item.type === "mini_game") return gameKeyAvailable(item.key);
    if (item.type !== "moment") return true;
    return categorySlugAvailable(item.category?.slug);
  });
}

export function visibleCategories<T extends { id: string; gameKeys: readonly string[] }>(categories: readonly T[]): T[] {
  const visible: T[] = [];
  for (const category of categories) {
    if (category.gameKeys.length === 0) {
      visible.push(category);
      continue;
    }
    const gameKeys = category.gameKeys.filter((key) => gameKeyAvailable(key));
    if (!gameKeys.length) continue;
    visible.push(gameKeys.length === category.gameKeys.length ? category : { ...category, gameKeys });
  }
  return visible;
}

export function visibleInterestCategories<T extends { id: string; slug?: string }>(categories: readonly T[]): T[] {
  return categories.filter((category) => categorySlugAvailable(category.slug ?? category.id));
}
