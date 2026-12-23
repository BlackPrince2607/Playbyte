import type { Rng } from "../core/rng";
import { historyAvoids, questionConceptId } from "./questionInventory";

/**
 * Sample up to `k` items that are not in `avoid`.
 * Completed and recently exposed items stay out, including the other language of the same question.
 * An exhausted pool returns fewer items.
 * Pass `review: true` to keep previously seen items in the pool, after the unseen ones,
 * so they can still supply answer options. Content engines still skip them as questions.
 */
export function samplePreferFresh<T extends { id: string }>(
  items: readonly T[],
  avoid: ReadonlySet<string> | readonly string[],
  rng: Rng,
  k: number,
  review = false,
): T[] {
  const take = Math.max(0, Math.min(k, items.length));
  if (!take) return [];
  const avoidSet = avoid instanceof Set ? avoid : new Set(avoid);
  if (!avoidSet.size) return rng.sample(items, take);

  const fresh = items.filter((i) => !historyAvoids(i.id, avoidSet));
  if (fresh.length >= take || !review) return rng.sample(fresh, Math.min(take, fresh.length));

  const stale = items.filter((i) => historyAvoids(i.id, avoidSet));
  return [...rng.shuffle(fresh), ...rng.sample(stale, take - fresh.length)];
}

/**
 * IDs to treat as already-used at session start so rounds skip completed and recent content.
 */
export function seedUsedFromRecent(
  poolIds: readonly string[],
  avoid: readonly string[],
  _keepFresh: number,
): string[] {
  if (!poolIds.length || !avoid.length) return [];
  const avoided = new Set(avoid.map(questionConceptId));
  return poolIds.filter((id) => avoided.has(questionConceptId(id)));
}

/** Pull content ids from an engine state that tracks `used` (quiz / choice / word-search). */
export function usedIdsFromState(state: unknown): string[] {
  if (!state || typeof state !== "object" || Array.isArray(state)) return [];
  const used = (state as { used?: unknown }).used;
  if (!Array.isArray(used)) return [];
  return used.filter((id): id is string => typeof id === "string" && id.length > 0);
}
