import { feedCard } from "../theme/typography";

const INDIC = /[\u0900-\u0DFF]/;

/** Scripts like Devanagari carry marks above and below the line, so they need extra line height to avoid clipping. */
export function lineHeightFor(text: string, fontSize: number): number {
  // Latin 1.28 keeps wrapped display-bold lines from clipping under a tight card.
  return Math.round(fontSize * (INDIC.test(text) ? 1.5 : 1.375));
}

/** Lets `adjustsFontSizeToFit` shrink down to the locked floor, not stall at 85% of max. */
export function promptMinFontScale(compact = false): number {
  const max = compact ? feedCard.promptCompactMax : feedCard.promptMax;
  return feedCard.promptFloor / max;
}

/**
 * Font size for a feed-card question so it fits alongside its answers.
 * Safe for empty / null / Hindi / emoji / very long copy — never throws, never goes outside floor–max.
 * Sizes come only from `feedCard`. Pass `{ crowded, compact }` only — no ad-hoc max.
 */
export function promptTextStyle(
  text: string | null | undefined,
  opts: { crowded?: boolean; compact?: boolean } = {},
) {
  const raw = typeof text === "string" ? text.trim() : "";
  const indic = INDIC.test(raw);
  const max = opts.compact ? feedCard.promptCompactMax : feedCard.promptMax;
  // Code-point length; Indic glyphs read wider so scale length up slightly.
  const len = [...raw].length;
  const effectiveLen = indic ? Math.ceil(len * 1.2) : len;

  let size = max;
  if (effectiveLen > 100) size = max - 6;
  else if (effectiveLen > 70) size = max - 4;
  else if (effectiveLen > 40) size = max - 2;
  if (opts.crowded) size -= 2;
  // Extra step for mark-heavy scripts so long Hindi doesn't overflow the card.
  if (indic && effectiveLen > 28) size -= 1;

  const fontSize = Math.min(max, Math.max(feedCard.promptFloor, size));
  return {
    fontSize,
    lineHeight: lineHeightFor(raw || "M", fontSize),
    // Negative tracking clips Devanagari matras; keep it Latin-only.
    letterSpacing: indic ? 0 : -0.4,
  };
}
