/** Prefer the game's own blurb — the copy Join Game used to show — over the shared tip. */
export function feedGameInstructions(blurb: string | null | undefined, fallback: string): string {
  const text = typeof blurb === "string" ? blurb.trim() : "";
  return text || fallback;
}
