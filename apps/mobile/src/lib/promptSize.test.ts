import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { feedCard } from "../theme/typography";
import { lineHeightFor, promptMinFontScale, promptTextStyle } from "./promptSize";

const SAMPLES = [
  "",
  null,
  undefined,
  "Chai or coffee?",
  "If you were Vibhishan, would you leave Lanka?",
  "Who is Sita's husband in the Ramayana?",
  "Which of these Indian cities hosted the first ever test match played on Indian soil back in the day?",
  "x".repeat(400),
  "चाय या कॉफ़ी?",
  "अगर आप विभीषण होते, तो क्या आप लंका छोड़ देते?",
  "रामायण में सीता के पति कौन हैं?",
  "🏏 Who scored the most runs?",
  "🔥🔥🔥",
  "A / B",
  "Pick one:\nOption that wraps a lot of words onto many lines for stress",
] as const;

function assertValidStyle(style: ReturnType<typeof promptTextStyle>, compact = false) {
  const max = compact ? feedCard.promptCompactMax : feedCard.promptMax;
  assert.equal(typeof style.fontSize, "number");
  assert.ok(Number.isFinite(style.fontSize));
  assert.ok(style.fontSize >= feedCard.promptFloor);
  assert.ok(style.fontSize <= max);
  assert.ok(style.lineHeight >= style.fontSize);
  assert.ok(Number.isFinite(style.letterSpacing));
}

describe("promptTextStyle", () => {
  it("keeps short questions at the feedCard max", () => {
    assert.equal(promptTextStyle("Chai or coffee?").fontSize, feedCard.promptMax);
  });

  it("uses compact max on crowded inline engines", () => {
    assert.equal(promptTextStyle("Chai or coffee?", { compact: true }).fontSize, feedCard.promptCompactMax);
  });

  it("shrinks long questions and crowded cards, never below the floor", () => {
    const long = "Which of these Indian cities hosted the first ever test match played on Indian soil back in the day?";
    assert.ok(promptTextStyle(long).fontSize < feedCard.promptMax);
    assert.ok(promptTextStyle(long, { crowded: true }).fontSize < promptTextStyle(long).fontSize);
    assert.equal(promptTextStyle("x".repeat(400), { crowded: true, compact: true }).fontSize, feedCard.promptFloor);
  });

  it("stays valid for empty, null, Hindi, emoji, and long polls", () => {
    for (const sample of SAMPLES) {
      assertValidStyle(promptTextStyle(sample));
      assertValidStyle(promptTextStyle(sample, { crowded: true }));
      assertValidStyle(promptTextStyle(sample, { compact: true }), true);
      assertValidStyle(promptTextStyle(sample, { crowded: true, compact: true }), true);
    }
  });

  it("drops negative letter-spacing for Devanagari so matras do not clip", () => {
    assert.equal(promptTextStyle("चाय या कॉफ़ी?").letterSpacing, 0);
    assert.equal(promptTextStyle("Chai or coffee?").letterSpacing, -0.4);
  });

  it("gives Devanagari extra line height", () => {
    assert.ok(lineHeightFor("चाय या कॉफ़ी?", 20) > lineHeightFor("Chai or coffee?", 20));
  });

  it("shrinks Hindi sooner than the same Latin length", () => {
    const latin = "a".repeat(35);
    const hindi = "क".repeat(35);
    assert.ok(promptTextStyle(hindi).fontSize <= promptTextStyle(latin).fontSize);
  });

  it("keeps questions larger than option labels at every locked size", () => {
    assert.ok(feedCard.promptMax > feedCard.option.fontSize);
    assert.ok(feedCard.promptFloor > feedCard.option.fontSize);
    assert.ok(feedCard.promptCompactMax > feedCard.option.fontSize);
    assert.ok(feedCard.promptFloor > feedCard.optionCompact.fontSize);
  });

  it("exposes a min font scale that can reach the floor", () => {
    assert.ok(promptMinFontScale() <= feedCard.promptFloor / feedCard.promptMax + 1e-9);
    assert.ok(promptMinFontScale(true) <= feedCard.promptFloor / feedCard.promptCompactMax + 1e-9);
  });
});
