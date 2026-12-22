import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { QUIZ_FIT_MIN_SCALE, fitDimension, nextQuizFitScale, quizNeedsScroll } from "./quizFit";

describe("quiz fit for different screen sizes", () => {
  it("keeps the designed scale when the question fits", () => {
    assert.equal(nextQuizFitScale(1, 520, 480), 1);
    assert.equal(nextQuizFitScale(1, 480, 480), 1);
  });

  it("shrinks when content would overlap the progress pill or hint row", () => {
    const next = nextQuizFitScale(1, 420, 500);
    assert.ok(next < 1);
    assert.ok(next >= QUIZ_FIT_MIN_SCALE);
  });

  it("never grows again during the same fitting pass and stops at the minimum", () => {
    let scale = 1;
    for (let i = 0; i < 12; i++) {
      const next = nextQuizFitScale(scale, 240, 700);
      assert.ok(next <= scale);
      scale = next;
    }
    assert.equal(scale, QUIZ_FIT_MIN_SCALE);
    assert.equal(quizNeedsScroll(scale, 240, 700), true);
  });

  it("does not request scrolling while the content fits", () => {
    assert.equal(quizNeedsScroll(QUIZ_FIT_MIN_SCALE, 500, 420), false);
    assert.equal(quizNeedsScroll(1, 200, 700), false);
  });

  it("moves dimensions toward their tight values as the scale drops", () => {
    assert.equal(fitDimension(16, 6, 1), 16);
    assert.equal(fitDimension(16, 6, QUIZ_FIT_MIN_SCALE), 6);
    const mid = fitDimension(48, 44, 0.8);
    assert.ok(mid < 48 && mid >= 44);
  });

  it("ignores unmeasured layouts", () => {
    assert.equal(nextQuizFitScale(1, 0, 500), 1);
    assert.equal(nextQuizFitScale(0.8, 400, 0), 0.8);
  });
});
