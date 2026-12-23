/** Match an English question with its Hindi translation, whose id ends in `.hi`. */
export function questionConceptId(id: string): string {
  return id.endsWith(".hi") ? id.slice(0, -3) : id;
}

/** English and Hindi ids for one canonical question. Procedural ids stay as they are. */
export function questionLanguageIds(id: string): string[] {
  if (!id || id.startsWith("connect.")) return [id];
  const concept = questionConceptId(id);
  return concept === `${concept}.hi` ? [concept] : [concept, `${concept}.hi`];
}

/** Expand answered ids so a language switch still suppresses the translated copy. */
export function expandQuestionHistory(ids: readonly string[]): string[] {
  const out = new Set<string>();
  for (const id of ids) {
    if (!id) continue;
    for (const twin of questionLanguageIds(id)) out.add(twin);
  }
  return [...out];
}

export function historyAvoids(id: string, avoid: ReadonlySet<string> | readonly string[]): boolean {
  const avoidSet = avoid instanceof Set ? avoid : new Set(avoid);
  if (avoidSet.has(id)) return true;
  const concept = questionConceptId(id);
  for (const seen of avoidSet) {
    if (questionConceptId(seen) === concept) return true;
  }
  return false;
}

/** True when every question in the playable inventory has already been answered. */
export function inventoryExhausted(inventoryIds: readonly string[], answeredIds: readonly string[]): boolean {
  if (!inventoryIds.length) return false;
  const answered = new Set(answeredIds.map(questionConceptId));
  return inventoryIds.every((id) => answered.has(questionConceptId(id)));
}
