/** Gap under the status bar now that the feed wordmark is gone. */
export const FEED_TOP_GAP = 12;

/**
 * Shared feed card chrome so polls, quizzes, and inline games keep the same
 * edges, padding, action rail, and editorial row while swiping.
 */
export const FEED_CHROME = {
  pagePadH: 16,
  pagePadBottom: 8,
  cardRadius: 24,
  cardPadH: 20,
  cardPadTop: 20,
  cardPadBottom: 20,
  cardGap: 16,
  /** Space between the question card and the engagement bar. */
  railMarginTop: 16,
  editorialMarginTop: 8,
  optionMinHeight: 48,
  optionRadius: 14,
  optionGap: 10,
  optionPadH: 16,
  optionPadV: 14,
} as const;

/** After a swipe settles, ignore the finger-up so it cannot start a game. */
export const FEED_SETTLE_MS = 140;

export function feedContentTop(insetTop: number): number {
  return Math.max(0, insetTop) + FEED_TOP_GAP;
}

/** Keep item height identical to the paging viewport so later cards do not drift. */
export function feedPageHeight(layoutHeight: number): number {
  if (!(layoutHeight > 0) || !Number.isFinite(layoutHeight)) return 0;
  return layoutHeight;
}

export function feedPageOffset(index: number, pageH: number): number {
  if (!(pageH > 0) || !(index > 0)) return 0;
  return index * pageH;
}

/** Game input waits until this card is the settled page. */
export function feedPlayInputEnabled(opts: { isActive: boolean; scrolling: boolean }): boolean {
  return !!opts.isActive && !opts.scrolling;
}
