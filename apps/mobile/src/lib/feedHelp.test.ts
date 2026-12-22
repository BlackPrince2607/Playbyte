import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { feedHintChipLabel, feedRulesBullets } from "./feedHelp";

describe("feed help chrome", () => {
  it("uses the redesigned Hint and 50/50 labels", () => {
    assert.equal(feedHintChipLabel("clue", "Next clue"), "Hint");
    assert.equal(feedHintChipLabel("fifty", "50-50"), "50/50");
    assert.equal(feedHintChipLabel("path", "Show the way"), "Show the way");
  });

  it("splits a game blurb into How to Play bullets", () => {
    assert.deepEqual(feedRulesBullets("Guess the song. Answer fast.", "fallback"), [
      "Guess the song.",
      "Answer fast.",
    ]);
    assert.deepEqual(feedRulesBullets("  ", "Play the round.", "Use Hint for coins."), [
      "Play the round.",
      "Use Hint for coins.",
    ]);
  });
});
