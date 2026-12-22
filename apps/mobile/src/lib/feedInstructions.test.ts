import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { feedGameInstructions } from "./feedInstructions";

describe("feedGameInstructions", () => {
  it("uses the game blurb when present", () => {
    assert.equal(
      feedGameInstructions("Bop the moles as they pop up. Stars are worth double.", "shared tip"),
      "Bop the moles as they pop up. Stars are worth double.",
    );
  });

  it("falls back when the blurb is missing or blank", () => {
    assert.equal(feedGameInstructions("  ", "shared tip"), "shared tip");
    assert.equal(feedGameInstructions(null, "shared tip"), "shared tip");
    assert.equal(feedGameInstructions(undefined, "shared tip"), "shared tip");
  });
});
