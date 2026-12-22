/** Match an English question with its Hindi translation, whose id ends in `.hi`. */
export function questionConceptId(id: string): string {
  return id.endsWith(".hi") ? id.slice(0, -3) : id;
}

/** True when every question in the playable inventory has already been answered. */
export function inventoryExhausted(inventoryIds: readonly string[], answeredIds: readonly string[]): boolean {
  if (!inventoryIds.length) return false;
  const answered = new Set(answeredIds.map(questionConceptId));
  return inventoryIds.every((id) => answered.has(questionConceptId(id)));
}
