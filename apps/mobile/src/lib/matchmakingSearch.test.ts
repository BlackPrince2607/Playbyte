import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createMatchmakingSearch } from "./matchmakingSearch";

function searchFixture() {
  const cancelled: string[] = [];
  const attempt = createMatchmakingSearch(async (id) => {
    cancelled.push(id);
  });
  return { attempt, cancelled };
}

describe("Battle matchmaking cancellation", () => {
  it("deletes the open ticket once and ignores a late poll result", () => {
    const { attempt, cancelled } = searchFixture();
    assert.equal(attempt.attach({ id: "ticket" }), true);
    attempt.cancel();
    attempt.cancel();
    assert.equal(attempt.active, false);
    assert.equal(attempt.finish(), false);
    assert.deepEqual(cancelled, ["ticket"]);
  });

  it("cleans up a pending enqueue that resolves after the screen closes", () => {
    const { attempt, cancelled } = searchFixture();
    attempt.cancel();
    assert.equal(attempt.attach({ id: "late" }), false);
    assert.deepEqual(cancelled, ["late"]);
  });

  it("does not cancel a matched ticket on transition or after a late enqueue", () => {
    const { attempt, cancelled } = searchFixture();
    assert.equal(attempt.attach({ id: "ready", match: { id: "match" } }), true);
    assert.equal(attempt.finish(), true);
    assert.equal(attempt.finish(), false);
    attempt.cancel();
    const late = createMatchmakingSearch(async (id) => { cancelled.push(id); });
    late.cancel();
    assert.equal(late.attach({ id: "late-ready", match: { id: "late-match" } }), false);
    assert.deepEqual(cancelled, []);
  });
});
