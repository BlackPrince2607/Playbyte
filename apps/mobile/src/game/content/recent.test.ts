import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { createRng } from "../core/rng";
import { memoryStore } from "../session/types";
import { createRecentIdsStore } from "../session/store";
import { samplePreferFresh, seedUsedFromRecent, usedIdsFromState } from "./recent";

describe("samplePreferFresh", () => {
  it("prefers ids not in the avoid set", () => {
    const items = [1, 2, 3, 4, 5, 6].map((n) => ({ id: `i${n}` }));
    const out = samplePreferFresh(items, ["i1", "i2", "i3"], createRng("fresh"), 3);
    assert.equal(out.length, 3);
    assert.ok(out.every((x) => !["i1", "i2", "i3"].includes(x.id)));
  });

  it("avoids the translated copy of an answered question", () => {
    const items = [{ id: "myth.sita.hi" }, { id: "myth.hanuman.hi" }];
    const out = samplePreferFresh(items, ["myth.sita"], createRng("twin"), 2);
    assert.deepEqual(out.map((item) => item.id), ["myth.hanuman.hi"]);
  });

  it("does not refill from avoided items when the fresh set is too small", () => {
    const items = [1, 2, 3].map((n) => ({ id: `i${n}` }));
    const out = samplePreferFresh(items, ["i1", "i2"], createRng("fill"), 3);
    assert.deepEqual(out.map((x) => x.id), ["i3"]);
  });

  it("repeats avoided items only in explicit review mode", () => {
    const items = [1, 2, 3].map((n) => ({ id: `i${n}` }));
    const out = samplePreferFresh(items, ["i1", "i2"], createRng("fill"), 3, true);
    assert.equal(out.length, 3);
  });
});

describe("seedUsedFromRecent", () => {
  it("marks every previously exposed pool id as used", () => {
    const pool = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"];
    const used = seedUsedFromRecent(pool, ["a", "b", "c", "d", "e", "f"], 8);
    assert.deepEqual(used, ["a", "b", "c", "d", "e", "f"]);
  });

  it("treats a Hindi answer as used when the English copy is in the pool", () => {
    const used = seedUsedFromRecent(["myth.sita", "myth.hanuman"], ["myth.sita.hi"], 8);
    assert.deepEqual(used, ["myth.sita"]);
  });
});

describe("usedIdsFromState", () => {
  it("reads string ids from engine state", () => {
    assert.deepEqual(usedIdsFromState({ used: ["a", 1, "b"] }), ["a", "b"]);
    assert.deepEqual(usedIdsFromState(null), []);
  });
});

describe("recentIdsStore", () => {
  it("keeps newest ids and rotates older ones out", async () => {
    const store = createRecentIdsStore(memoryStore(), 4);
    await store.record("guess", "flag", ["a", "b"]);
    await store.record("guess", "flag", ["c", "d"]);
    await store.record("guess", "flag", ["e"]);
    assert.deepEqual(await store.get("guess", "flag"), ["b", "c", "d", "e"]);
    await store.record("guess", "flag", ["b"]);
    assert.deepEqual(await store.get("guess", "flag"), ["c", "d", "e", "b"]);
  });
});
