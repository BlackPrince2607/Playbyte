import assert from "node:assert/strict";
import { beforeEach, describe, it } from "node:test";

import type { DailyLeaderboardSummary } from "../api";
import { peekDailySummary, rememberDailySummary, resetDailySummaryCache } from "./dailySummaryCache";

const viewerId = "viewer-a";
const summary = (keys: string[]): DailyLeaderboardSummary => ({
  resetsAt: "2026-12-13T00:00:00.000Z",
  games: Object.fromEntries(
    keys.map((key) => [key, { played: false, locked: false, rank: null, score: null }]),
  ),
});

describe("daily summary cache", () => {
  beforeEach(() => {
    resetDailySummaryCache();
  });

  it("returns nothing until a summary is remembered", () => {
    assert.equal(peekDailySummary(viewerId, ["fact_fake"]), null);
  });

  it("returns a remembered summary for the same keys", () => {
    rememberDailySummary(viewerId, ["fact_fake", "emoji_movie"], summary(["fact_fake", "emoji_movie"]));
    const hit = peekDailySummary(viewerId, ["fact_fake", "emoji_movie"]);
    assert.ok(hit);
    assert.equal(hit.games.fact_fake?.played, false);
  });

  it("keeps an earlier game when a later summary adds another", () => {
    rememberDailySummary(viewerId, ["fact_fake"], summary(["fact_fake"]));
    rememberDailySummary(viewerId, ["emoji_movie"], summary(["emoji_movie"]));
    const hit = peekDailySummary(viewerId, ["fact_fake", "emoji_movie"]);
    assert.ok(hit?.games.fact_fake);
    assert.ok(hit?.games.emoji_movie);
  });

  it("misses when a requested game is not in the cached summary", () => {
    rememberDailySummary(viewerId, ["fact_fake"], summary(["fact_fake"]));
    assert.equal(peekDailySummary(viewerId, ["emoji_movie"]), null);
  });

  it("does not reuse or merge one account's progress for another account", () => {
    rememberDailySummary(viewerId, ["fact_fake"], summary(["fact_fake"]));
    assert.equal(peekDailySummary("viewer-b", ["fact_fake"]), null);
    rememberDailySummary("viewer-b", ["emoji_movie"], summary(["emoji_movie"]));
    assert.equal(peekDailySummary("viewer-b", ["fact_fake", "emoji_movie"]), null);
  });
});
