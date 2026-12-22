import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { FeedMoment } from "../../api";
import { isQuizMoment, mergeMomentFeedItem, momentAnswerPhase, momentGameId } from "./momentAnswer";

const moment: FeedMoment = {
  type: "moment", id: "m1", cardType: "quiz", prompt: "Question?", category: null,
  options: [
    { id: "a", label: "A", sortOrder: 1 },
    { id: "b", label: "B", sortOrder: 2 },
  ],
  myOptionId: "a",
  result: { totalResponses: 5, optionCounts: { a: 2, b: 3 } },
};

describe("moment answer presentation", () => {
  it("recognizes scored quizzes even when tags are empty or purely topical", () => {
    assert.ok(isQuizMoment({ scoringMode: "correct_option", tags: [] }));
    assert.ok(isQuizMoment({ scoringMode: "correct_option", tags: [{ slug: "science", name: "Science" }] }));
    assert.ok(isQuizMoment({ tags: [{ slug: "trivia", name: "Trivia" }] }));
    assert.equal(isQuizMoment({ scoringMode: "none", tags: [{ slug: "movies", name: "Movies" }] }), false);
  });

  it("gives trivia, quiz, and poll cards a stable analytics game id", () => {
    assert.equal(momentGameId({ cardType: "pulse", tags: [{ slug: "trivia", name: "Trivia" }] }), "trivia");
    assert.equal(momentGameId({ cardType: "pulse", tags: [{ slug: "cricket", name: "Cricket" }, { slug: "trivia", name: "Trivia" }] }), "trivia");
    assert.equal(momentGameId({ cardType: "quiz", scoringMode: "correct_option", tags: [] }), "quiz");
    assert.equal(momentGameId({ cardType: "pulse", scoringMode: "correct_option", tags: [{ slug: "science", name: "Science" }] }), "quiz");
    assert.equal(momentGameId({ cardType: "pulse", scoringMode: "none", tags: [{ slug: "poll", name: "Poll" }] }), "poll");
  });

  it("stops submitting an offline quiz without revealing a result until the key arrives", () => {
    const quiz = { myOptionId: "a", isQuiz: true, correctOptionId: null };
    assert.equal(momentAnswerPhase({ ...quiz, myOptionId: null, pendingOptionId: null }), "open");
    assert.equal(momentAnswerPhase({ ...quiz, pendingOptionId: "a" }), "submitting");
    assert.equal(momentAnswerPhase({ ...quiz, pendingOptionId: null }), "ungraded");
    assert.equal(momentAnswerPhase({ ...quiz, pendingOptionId: null, correctOptionId: "b" }), "results");
    assert.equal(momentAnswerPhase({ ...quiz, isQuiz: false, pendingOptionId: null }), "results");
  });

  it("keeps a quiz key even if a different snapshot has newer crowd counts", () => {
    const grade = { ...moment, result: { totalResponses: 2, optionCounts: {}, correctOptionId: "b" } };
    const merged = mergeMomentFeedItem(moment, grade);
    assert.equal(merged.result?.correctOptionId, "b");
    assert.deepEqual(merged.result?.optionCounts, moment.result?.optionCounts);
    assert.equal(mergeMomentFeedItem(merged, moment).result?.correctOptionId, "b");
    assert.equal(mergeMomentFeedItem(merged, { ...moment, myOptionId: null }).result?.correctOptionId, null);
    assert.equal(mergeMomentFeedItem(merged, { ...moment, id: "m2" }).result?.correctOptionId, undefined);
  });
});
