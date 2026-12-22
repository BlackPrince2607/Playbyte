/** Feed helper-row labels and How to Play bullets. */

export function feedHintChipLabel(hintId: string, fallback: string): string {
  if (hintId === "fifty") return "50/50";
  if (hintId === "clue") return "Hint";
  return fallback;
}

export function feedRulesBullets(blurb: string | null | undefined, fallback: string, extra?: string): string[] {
  const source = (typeof blurb === "string" ? blurb.trim() : "") || fallback;
  const parts = source
    .split(/\n+|(?<=[.!?])\s+/)
    .map((part) => part.replace(/^[-•]\s*/, "").trim())
    .filter(Boolean);
  const bullets = (parts.length ? parts : [fallback]).slice(0, 3);
  if (extra && bullets.length < 4) bullets.push(extra);
  return bullets;
}
