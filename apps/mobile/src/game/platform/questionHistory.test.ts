import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { GameEvent } from "../analytics/events";
import { answeredQuestionId, emojiGraphemes } from "../content/questionEvents";

function event(name: string, props: Record<string, string>, type: GameEvent["type"] = "ENGINE"): GameEvent {
  return {
    type,
    name,
    sessionId: "s",
    gameKey: "guess_mythology",
    engineId: "guess",
    engineVersion: 1,
    variation: "mythology",
    round: 1,
    seed: "seed",
    clockMs: 0,
    ts: 0,
    props,
  };
}

describe("question history", () => {
  it("records an answered question from its answer event", () => {
    assert.equal(answeredQuestionId(event("quiz_answer", { item: "myth.sita" })), "myth.sita");
    assert.equal(answeredQuestionId(event("choice_pick", { itemId: "pair.1" })), "pair.1");
  });

  it("does not mark an unanswered question as seen", () => {
    assert.equal(answeredQuestionId(event("quiz_timeout", { item: "myth.sita" })), null);
    assert.equal(answeredQuestionId(event("choice_timeout", { item: "pair.1" })), null);
    assert.equal(answeredQuestionId(event("quiz_answer", {}, "ENGINE")), null);
    assert.equal(answeredQuestionId(event("GAME_STARTED", { item: "myth.sita" }, "GAME_STARTED")), null);
  });

  it("keeps both emoji clues as separate graphemes", () => {
    assert.deepEqual(emojiGraphemes("🌾👸"), ["🌾", "👸"]);
    assert.deepEqual(emojiGraphemes("⚖️🎲"), ["⚖️", "🎲"]);
    assert.deepEqual(emojiGraphemes("🌾👸🔥"), ["🌾", "👸", "🔥"]);
  });
});
