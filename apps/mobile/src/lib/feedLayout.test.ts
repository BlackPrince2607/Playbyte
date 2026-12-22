import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  FEED_CHROME,
  FEED_TOP_GAP,
  feedContentTop,
  feedPageHeight,
  feedPageOffset,
  feedPlayInputEnabled,
} from "./feedLayout";

describe("feed layout", () => {
  it("parks cards just under the status bar after the wordmark is removed", () => {
    assert.equal(feedContentTop(0), FEED_TOP_GAP);
    assert.equal(feedContentTop(48), 48 + FEED_TOP_GAP);
    assert.ok(feedContentTop(48) < 48 + 56);
  });

  it("uses the measured viewport so page N starts at N full screens", () => {
    const pageH = feedPageHeight(701.333);
    assert.equal(pageH, 701.333);
    assert.equal(feedPageOffset(0, pageH), 0);
    assert.equal(feedPageOffset(12, pageH), 12 * pageH);
  });

  it("rejects an unmeasured viewport", () => {
    assert.equal(feedPageHeight(0), 0);
    assert.equal(feedPageHeight(-4), 0);
    assert.equal(feedPageOffset(3, 0), 0);
  });

  it("keeps poll and game cards on the same chrome metrics", () => {
    assert.equal(FEED_CHROME.pagePadH, 16);
    assert.equal(FEED_CHROME.cardPadH, 20);
    assert.equal(FEED_CHROME.cardRadius, 24);
    assert.equal(FEED_CHROME.cardGap, 16);
    assert.equal(FEED_CHROME.railMarginTop, 16);
    assert.equal(FEED_CHROME.optionRadius, 14);
    assert.equal(FEED_CHROME.optionGap, 10);
    assert.equal(FEED_CHROME.optionPadV, 14);
    assert.equal(FEED_CHROME.optionPadH, 16);
    assert.ok(FEED_CHROME.railMarginTop < 24);
  });

  it("blocks game input while the feed is still moving", () => {
    assert.equal(feedPlayInputEnabled({ isActive: true, scrolling: false }), true);
    assert.equal(feedPlayInputEnabled({ isActive: true, scrolling: true }), false);
    assert.equal(feedPlayInputEnabled({ isActive: false, scrolling: false }), false);
  });
});
