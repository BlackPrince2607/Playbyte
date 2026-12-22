import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { inventoryExhausted, questionConceptId } from "./questionInventory";

describe("question inventory exhaustion", () => {
  const bundled = ["myth.hanuman", "myth.sita", "myth.yudhishthira"];

  it("keeps a bundled game while an unseen question remains", () => {
    assert.equal(inventoryExhausted(bundled, ["myth.hanuman", "myth.sita"]), false);
  });

  it("marks a bundled game exhausted when every bundled question was answered", () => {
    assert.equal(inventoryExhausted(bundled, [...bundled]), true);
  });

  it("treats the Hindi translation as the same question", () => {
    assert.equal(questionConceptId("myth.sita.hi"), "myth.sita");
    assert.equal(
      inventoryExhausted(
        bundled.map((id) => `${id}.hi`),
        bundled,
      ),
      true,
    );
  });

  it("does not treat an empty inventory as exhausted", () => {
    assert.equal(inventoryExhausted([], bundled), false);
  });

  it("uses database-backed questions when those are the playable inventory", () => {
    const database = ["myth.server.1", "myth.server.2"];
    assert.equal(inventoryExhausted(database, bundled), false);
    assert.equal(inventoryExhausted(database, database), true);
  });
});
