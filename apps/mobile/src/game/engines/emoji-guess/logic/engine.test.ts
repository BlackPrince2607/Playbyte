import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { createManualClock } from "../../../core/clock";
import { SessionRunner } from "../../../session/runner";
import { definition, packBundle, playHeadless, runConformance } from "../../../testing/harness";
import type { QuizAction, QuizState } from "../../quiz/logic/types";
import { emojiGuessMeta } from "../meta";
import { EMOJI_STRATEGIES, emojiGuessEngine, shapeClue } from "./engine";

const pick = (s: QuizState, rng: { chance(p: number): boolean; pick<T>(x: readonly T[]): T }): QuizAction | null =>
  s.q && !s.answer ? { type: "answer", optionId: rng.chance(0.6) ? s.q.answerId : rng.pick(s.q.options).id } : null;

const LIVE = emojiGuessMeta.variations.filter((v) => v.available !== false).map((v) => v.id);
const packOf = (variation: string) => EMOJI_STRATEGIES[variation].types[0];

for (const variation of LIVE) {
  runConformance({
    name: `emoji_guess/${variation}`,
    engine: emojiGuessEngine,
    definition: definition({ engine: "emoji_guess", variation, roundCount: 6 }),
    content: packBundle(packOf(variation)),
    pickAction: pick,
    invalidAction: () => ({ type: "answer", optionId: "__nope__" }),
    finite: true,
  });
}

describe("emoji guess", () => {
  it("ships movie, song, cricket and more; gates celebrity and brand", () => {
    assert.deepEqual(LIVE, ["movie", "phrase", "word", "song", "cricket", "football", "mythology"]);
    for (const v of ["celebrity", "brand"]) {
      assert.equal(emojiGuessEngine.checkDefinition(definition({ engine: "emoji_guess", variation: v })).ok, false);
    }
  });

  it("describes the answer shape", () => {
    assert.equal(shapeClue("Time is money"), '3 words · starts with "T"');
    assert.equal(shapeClue("Spider-Man"), '9 letters · starts with "S"');
    assert.equal(shapeClue("3 Idiots"), '2 words · starts with "3"');
  });

  it("leads with the emoji and ends every clue list with the shape clue", () => {
    const { runner } = playHeadless({
      engine: emojiGuessEngine,
      definition: definition({ engine: "emoji_guess", variation: "phrase" }),
      content: packBundle("emoji_phrase"),
      pickAction: () => null,
      stopAfter: 0,
    });
    const s = runner.getSnapshot().state;
    for (const p of s.pool) {
      assert.equal(p.clues[0].kind, "emoji");
      assert.match(p.clues[p.clues.length - 1].value, /starts with/);
    }
  });

  it("gives more time and only the emoji up front (hints stay behind Next clue)", () => {
    const easy = emojiGuessEngine.difficulty.paramsFor(0);
    const hard = emojiGuessEngine.difficulty.paramsFor(1);
    assert.equal(easy.timeLimitMs, 20_000);
    assert.equal(hard.timeLimitMs, 9_000);
    assert.equal(easy.startClues, 1);
    assert.equal(hard.startClues, 1);
  });

  it("song rounds show only the emoji until the player asks for a clue", () => {
    const { runner } = playHeadless({
      engine: emojiGuessEngine,
      definition: definition({ engine: "emoji_guess", variation: "song" }),
      content: packBundle("emoji_song"),
      pickAction: () => null,
      stopAfter: 0,
    });
    const s = runner.getSnapshot().state;
    assert.equal(s.revealed, 1);
    assert.equal(s.q?.clues[0]?.kind, "emoji");
    assert.ok((s.q?.clues.length ?? 0) > 1);
  });

  it("song rounds never mix Bollywood and global options", () => {
    for (let i = 0; i < 40; i++) {
      const { runner } = playHeadless({
        engine: emojiGuessEngine,
        definition: definition({ engine: "emoji_guess", variation: "song", roundCount: 1 }),
        content: packBundle("emoji_song"),
        pickAction: () => null,
        stopAfter: 0,
        seed: `song-lane-${i}`,
      });
      const snap = runner.getSnapshot().state;
      const familyOf = (id: string) => {
        const g = snap.pool.find((p) => p.id === id)?.group ?? "";
        return g.startsWith("bollywood") ? "bollywood" : g.startsWith("global") ? "global" : null;
      };
      const q = snap.q!;
      const lane = familyOf(q.answerId);
      assert.ok(lane, q.answerId);
      for (const o of q.options) {
        assert.equal(familyOf(o.id), lane, `${q.answerId} option ${o.label}`);
      }
    }
  });

  it("filters movies by category", () => {
    const { runner } = playHeadless({
      engine: emojiGuessEngine,
      definition: definition({ engine: "emoji_guess", variation: "movie", category: "hollywood" }),
      content: packBundle("emoji_movie"),
      pickAction: () => null,
      stopAfter: 0,
    });
    const s = runner.getSnapshot().state;
    assert.ok(s.pool.length >= 10);
    assert.ok(s.q && s.q.options.every((o) => s.pool.some((p) => p.id === o.id)));
  });

  it("uses unseen Cricket in Emoji questions and stops when every question has been answered", () => {
    const content = packBundle("emoji_cricket");
    const ids = content.items.map((item) => item.id);
    for (const seen of [10, 11, ids.length]) {
      const runner = new SessionRunner({
        engine: emojiGuessEngine,
        definition: definition({ engine: "emoji_guess", variation: "cricket", roundCount: 6 }),
        content,
        gameKey: "emoji_cricket",
        sessionId: `seen-${seen}`,
        seed: `seen-${seen}`,
        clock: createManualClock(),
        avoidIds: ids.slice(0, seen),
      });
      const state = runner.getSnapshot().state;
      if (seen === ids.length) {
        assert.equal(state.q, null);
        assert.equal(state.exhausted, true);
        assert.notEqual(runner.getSnapshot().status, "completed");
        continue;
      }
      assert.ok(state.q, `seen ${seen}`);
      assert.ok((state.q?.options.length ?? 0) >= 2, `seen ${seen} options`);
      assert.equal(ids.slice(0, seen).includes(state.q!.id), false, `seen ${seen} should prefer an unseen question`);
    }
  });

  it("each live pack supports a full game", () => {
    for (const variation of LIVE) {
      const bundle = packBundle(packOf(variation));
      const [need] = emojiGuessEngine.contentNeeds(definition({ engine: "emoji_guess", variation }));
      assert.ok(bundle.items.length >= Math.max(10, need.min), variation);
    }
  });
});
