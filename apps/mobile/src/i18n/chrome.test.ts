import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { localizeChrome } from "./chrome";

describe("localizeChrome", () => {
  it("keeps English engine prompts in en", () => {
    assert.equal(localizeChrome("Which country's flag is this?", "en"), "Which country's flag is this?");
  });

  it("localizes engine prompts for Hindi UI chrome", () => {
    assert.equal(localizeChrome("Which country's flag is this?", "hi"), "ये किस देश का झंडा है?");
    assert.equal(localizeChrome("Next clue", "hi"), "अगला क्लू");
    assert.equal(localizeChrome("Hint", "hi"), "हिंट");
    assert.equal(localizeChrome("Rules", "hi"), "रूल्स");
    assert.equal(localizeChrome("50/50", "hi"), "50/50");
    assert.equal(localizeChrome("Show a start", "hi"), "शुरुआत दिखाओ");
    assert.equal(localizeChrome("Time's up!", "hi"), "टाइम खत्म!");
  });

  it("localizes maze and connect HUD labels for Hindi UI", () => {
    assert.equal(localizeChrome("Pairs", "hi"), "जोड़े");
    assert.equal(localizeChrome("Filled", "hi"), "भरा");
    assert.equal(localizeChrome("Moves", "hi"), "चालें");
    assert.equal(localizeChrome("Steps", "hi"), "स्टेप्स");
    assert.equal(localizeChrome("Best route", "hi"), "बेस्ट रूट");
    assert.equal(localizeChrome("Fake", "hi"), "फेक");
    assert.equal(localizeChrome("Fact", "hi"), "फैक्ट");
  });
});
