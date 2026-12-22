import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { createManualClock } from "../core/clock";
import { SessionRunner } from "../session/runner";
import { definition } from "../testing/harness";
import { emojiGuessEngine } from "../engines/emoji-guess/logic/engine";
import { validatePack } from "./validate";
import { FALLBACK_PACKS, FALLBACK_PACKS_HI } from "./packs";

describe("prepared game reserve", () => {
  for (const [locale, packs] of [
    ["en-IN", FALLBACK_PACKS],
    ["hi-IN", FALLBACK_PACKS_HI],
  ] as const) {
    for (const pack of ["emoji_cricket", "emoji_football", "emoji_mythology"]) {
      it(`${locale} ${pack} includes the reserve and starts after the original questions were seen`, async () => {
        const raw = await packs[pack]();
        const checked = validatePack(raw);
        assert.equal(checked.rejected.length, 0);
        assert.ok(checked.items.length >= 24, `${pack} has ${checked.items.length}`);

        const variation = pack.replace("emoji_", "");
        const original = checked.items.filter((item) => item.source?.ref !== "game-reserve").map((item) => item.id);
        assert.equal(original.length, 12);
        const runner = new SessionRunner({
          engine: emojiGuessEngine,
          definition: definition({ engine: "emoji_guess", variation, roundCount: 6 }),
          content: { items: checked.items, source: "fallback", packIds: [pack] },
          gameKey: pack,
          sessionId: "reserve",
          seed: "reserve",
          clock: createManualClock(),
          avoidIds: original,
        });
        const state = runner.getSnapshot().state;
        assert.ok(state.q);
        assert.equal(original.includes(state.q.id), false);
        assert.ok(checked.items.some((item) => item.id === state.q!.id && item.source?.ref === "game-reserve"));
      });
    }
  }
});
