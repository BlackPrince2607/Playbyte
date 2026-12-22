import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { wordSearchBoardSide, wordSearchCellSize, wordSearchLetterSize } from "./boardSize";

describe("word search compact board size", () => {
  it("uses the shorter slot edge so an 8x8 grid stays under the title", () => {
    // Feed playfield is often shorter than the width-only grid (8 * ~37).
    const side = wordSearchBoardSide(312, 268, 400);
    assert.equal(side, 268);
    assert.equal(wordSearchCellSize(side, 8) * 8 <= 268, true);
  });

  it("still caps a wide full-screen slot", () => {
    assert.equal(wordSearchBoardSide(520, 520, 480), 480);
  });

  it("waits for a measured slot before drawing", () => {
    assert.equal(wordSearchBoardSide(0, 268, 400), 0);
    assert.equal(wordSearchBoardSide(312, 0, 400), 0);
  });

  it("shrinks letters with small cells", () => {
    assert.ok(wordSearchLetterSize(22) < 22);
    assert.ok(wordSearchLetterSize(40) >= 14);
  });
});
