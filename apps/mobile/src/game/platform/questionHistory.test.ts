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
    assert.equal(
      answeredQuestionId({
        ...event("connect_pair", {}),
        engineId: "connect_dots",
        variation: "classic",
        props: { color: 2, item: "connect.classic.s5.1-2.c2" },
      }),
      "connect.classic.s5.1-2.c2",
    );
    assert.equal(
      answeredQuestionId({
        ...event("connect_pair", {}),
        engineId: "connect_dots",
        variation: "classic",
        seed: "board-seed",
        round: 3,
        props: { color: 1 },
      }),
      "connect.classic.board-seed.r3.c1",
    );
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

  it("keeps every reviewed emoji clue fully segmented", async () => {
    const { FALLBACK_PACKS, FALLBACK_PACKS_HI } = await import("../content/packs");
    for (const packs of [FALLBACK_PACKS, FALLBACK_PACKS_HI]) {
      for (const [name, load] of Object.entries(packs)) {
        if (!name.startsWith("emoji_")) continue;
        const items = (await load()) as Array<{ id: string; media?: Array<{ kind?: string; value?: string }> }>;
        for (const item of items) {
          const clue = item.media?.find((entry) => entry.kind === "emoji")?.value ?? "";
          const glyphs = emojiGraphemes(clue);
          assert.ok(glyphs.length >= 1, `${item.id} missing emoji clue`);
          assert.equal(glyphs.join(""), clue.replace(/\s+/g, ""), `${item.id} dropped an emoji`);
        }
      }
    }
  });
});
