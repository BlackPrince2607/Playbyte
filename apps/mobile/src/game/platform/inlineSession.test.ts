import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { createManualClock } from "../core/clock";
import { guessEngine } from "../engines/guess/logic/engine";
import { SessionRunner } from "../session/runner";
import { definition, packBundle } from "../testing/harness";
import { clearInlineSession, loadInlineSession, saveInlineSession, setInlineSessionStorage } from "./inlineSession";

const memory = new Map<string, string>();
setInlineSessionStorage({
  async getItem(key) {
    return memory.get(key) ?? null;
  },
  async setItem(key, value) {
    memory.set(key, value);
  },
  async removeItem(key) {
    memory.delete(key);
  },
});

describe("inline session restore", () => {
  it("restores a saved session after the feed card key changes", async () => {
    const runner = new SessionRunner({
      engine: guessEngine,
      definition: definition({ engine: "guess", variation: "mythology", roundCount: 3 }),
      content: packBundle("myth_figure"),
      gameKey: "guess_mythology",
      sessionId: "inline-restore",
      seed: "inline-seed",
      clock: createManualClock(),
    });
    runner.start();
    const first = runner.getSnapshot().state.q!;
    runner.dispatch({ type: "answer", optionId: first.answerId });
    runner.pause();
    await saveInlineSession("guess_mythology", "g:guess_mythology", runner.serialize(), true);

    const restored = await loadInlineSession("guess_mythology", "g:guess_mythology:1");
    assert.ok(restored);
    assert.equal(restored.closed, true);
    assert.equal(restored.session.sessionId, "inline-restore");
    assert.equal(restored.session.engineState !== undefined, true);
    await clearInlineSession("guess_mythology", "g:guess_mythology:1");
    assert.equal(await loadInlineSession("guess_mythology", "g:guess_mythology:1"), null);
  });
});
