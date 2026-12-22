import type { FeedMoment } from "../../api";

export function isQuizMoment(moment: Pick<FeedMoment, "scoringMode" | "tags">): boolean {
  return moment.scoringMode === "correct_option" ||
    Boolean(moment.tags?.some(({ slug }) => slug === "quiz" || slug === "trivia"));
}

/**
 * Stable analytics id for a feed moment. Each question has its own moment id,
 * so grouping by that id splits trivia and quiz answers into one-off values.
 */
export function momentGameId(
  moment: Pick<FeedMoment, "scoringMode" | "tags" | "cardType">,
): "trivia" | "quiz" | "poll" {
  const tags = new Set((moment.tags ?? []).map(({ slug }) => slug));
  if (tags.has("trivia") || moment.cardType === "trivia") return "trivia";
  if (tags.has("quiz") || moment.cardType === "quiz") return "quiz";
  if (tags.has("poll")) return "poll";
  if (moment.scoringMode === "correct_option") return "quiz";
  return "poll";
}

export function momentAnswerPhase({
  pendingOptionId,
  myOptionId,
  isQuiz,
  correctOptionId,
}: {
  pendingOptionId: string | null;
  myOptionId: string | null;
  isQuiz: boolean;
  correctOptionId?: string | null;
}): "open" | "submitting" | "ungraded" | "results" {
  if (pendingOptionId) return "submitting";
  if (!myOptionId) return "open";
  return isQuiz && !correctOptionId ? "ungraded" : "results";
}

/** Counts and the quiz key can arrive independently. Keep the key for an answered card. */
export function mergeMomentFeedItem(previous: FeedMoment, next: FeedMoment): FeedMoment {
  if (previous.id !== next.id || !previous.result) return next;
  // Don't carry an account-specific answer key onto a card with no recorded pick.
  const correctOptionId = next.myOptionId
    ? next.result?.correctOptionId ?? previous.result.correctOptionId
    : null;
  const crowd = !next.result || previous.result.totalResponses > next.result.totalResponses
    ? previous.result
    : next.result;
  return { ...next, result: { ...crowd, correctOptionId } };
}
