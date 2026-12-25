import assert from "node:assert/strict";
import { describe, it, beforeEach } from "node:test";

import {
  applyPublicRuntimeConfig,
  dailyFeaturedEnabled,
  feedEnabled,
  feedMixCycle,
  feedPageSize,
  feedPrefetchAhead,
  gameRemotelyDisabled,
  resetRuntimeSettings,
} from "./runtimeSettings";

describe("runtime settings", () => {
  beforeEach(() => {
    resetRuntimeSettings();
  });

  it("keeps safe defaults when the API omits new fields", () => {
    applyPublicRuntimeConfig({ android: { minVersionCode: 0 }, disabledCategories: ["maths"] });
    assert.equal(feedPageSize(), 20);
    assert.equal(feedPrefetchAhead(), 8);
    assert.deepEqual(feedMixCycle(), ["quiz", "game", "poll"]);
    assert.equal(feedEnabled(), true);
    assert.equal(dailyFeaturedEnabled(), false);
  });

  it("applies remote feed knobs and emergency flags", () => {
    applyPublicRuntimeConfig({
      flags: { feedEnabled: false, gamesEnabled: true, dailyFeaturedEnabled: true, maintenanceMode: false },
      feed: { pageSize: 12, prefetchAhead: 5, mixCycle: ["poll", "quiz", "game"] },
      disabledGames: ["maze_garden"],
    });
    assert.equal(feedEnabled(), false);
    assert.equal(feedPageSize(), 12);
    assert.equal(feedPrefetchAhead(), 5);
    assert.deepEqual(feedMixCycle(), ["poll", "quiz", "game"]);
    assert.equal(dailyFeaturedEnabled(), true);
    assert.equal(gameRemotelyDisabled("maze_garden"), true);
    assert.equal(gameRemotelyDisabled("tap_rush"), false);
  });

  it("rejects invalid mix cycles and out-of-range numbers", () => {
    applyPublicRuntimeConfig({
      feed: { pageSize: 99, mixCycle: ["quiz", "quiz", "poll"] },
    });
    assert.equal(feedPageSize(), 20);
    assert.deepEqual(feedMixCycle(), ["quiz", "game", "poll"]);
  });
});
