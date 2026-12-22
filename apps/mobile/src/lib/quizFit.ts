/** Smallest layout scale used before a feed quiz falls back to scrolling. */
export const QUIZ_FIT_MIN_SCALE = 0.62;

/**
 * Next scale for a compact quiz whose content is taller than the space
 * between the progress pill and the hint row.
 * Scale only decreases, so repeated layout passes settle instead of oscillating.
 */
export function nextQuizFitScale(current: number, available: number, content: number): number {
  if (!(available > 0) || !(content > 0) || !Number.isFinite(available) || !Number.isFinite(content)) {
    return current;
  }
  if (content <= available + 1) return current;
  if (current <= QUIZ_FIT_MIN_SCALE) return QUIZ_FIT_MIN_SCALE;
  const proposed = current * (available / content) * 0.97;
  const stepped = Math.min(current - 0.03, proposed);
  return Math.max(QUIZ_FIT_MIN_SCALE, Math.round(stepped * 1000) / 1000);
}

export function quizNeedsScroll(scale: number, available: number, content: number): boolean {
  return scale <= QUIZ_FIT_MIN_SCALE && available > 0 && content > available + 1;
}

/** Interpolate a dimension from its roomy value toward its tight value. */
export function fitDimension(roomy: number, tight: number, scale: number): number {
  const t = Math.min(1, Math.max(0, (1 - scale) / (1 - QUIZ_FIT_MIN_SCALE)));
  return Math.round(roomy + (tight - roomy) * t);
}
