import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { FeedItem, FeedMoment } from "../api";
import { FEED_SNAPSHOT_MAX_AGE_MS, isLiveMoment, isUsableFeedCard, parseFeedSnapshot } from "./feedCache";

const moment = (endsAt?: string | null) =>
  ({ type: "moment", id: "m1", endsAt: endsAt ?? null }) as FeedMoment;

describe("feed cache freshness", () => {
  it("keeps evergreen cards and drops expired ones", () => {
    const now = Date.parse("2026-12-19T06:00:00Z");
    assert.equal(isLiveMoment(moment(null), now), true);
    assert.equal(isLiveMoment(moment("2026-12-19T08:00:00Z"), now), true);
    assert.equal(isLiveMoment(moment("2026-12-19T04:00:00Z"), now), false);
    assert.equal(isLiveMoment({ type: "mini_game", key: "tap" } as FeedItem, now), true);
  });

  const now = Date.parse("2026-12-19T06:00:00Z");
  const poll = {
    ...moment(),
    prompt: "Pick one",
    options: [
      { id: "a", label: "Option A", sortOrder: 0 },
      { id: "b", label: null, imageUrl: "https://example.test/option.png", sortOrder: 1 },
    ],
  };
  const snapshot = { ownerId: "player-a", lang: "en", items: [poll], cursor: "abc", savedAt: now - 1000 };

  it("hydrates a valid image-option poll only for the same player and language", () => {
    assert.deepEqual(parseFeedSnapshot(snapshot, "player-a", "en", now), { ...snapshot, caughtUp: false });
    assert.equal(parseFeedSnapshot(snapshot, "player-b", "en", now), null);
    assert.equal(parseFeedSnapshot(snapshot, "player-a", "hi", now), null);
    assert.equal(parseFeedSnapshot({ ...snapshot, ownerId: undefined }, "player-a", "en", now), null);
  });

  it("filters malformed and expired cards without losing a valid snapshot", () => {
    const items = [null, { type: "moment", id: "broken" }, { ...poll, endsAt: "2026-12-19T05:30:00Z" }, poll];
    assert.deepEqual(parseFeedSnapshot({ ...snapshot, items }, "player-a", "en", now)?.items, [poll]);
    assert.equal(parseFeedSnapshot(snapshot, "player-a", "en", now + FEED_SNAPSHOT_MAX_AGE_MS), null);
  });

  it("rejects malformed or duplicate choices and a scored question with fewer than four options", () => {
    assert.equal(isUsableFeedCard({ ...poll, options: [poll.options[0], null] }), false);
    assert.equal(isUsableFeedCard({ ...poll, options: [poll.options[0], poll.options[0]] }), false);
    assert.equal(isUsableFeedCard({ ...poll, scoringMode: "correct_option" }), false);
  });

  it("drops played cards from a cached snapshot and keeps skipped cards", () => {
    const seen = { ...poll, id: "seen", feedTier: "seen" };
    const played = { ...poll, id: "played", myOptionId: "a", feedTier: "played" };
    const parsed = parseFeedSnapshot({ ...snapshot, items: [seen, played, poll], caughtUp: true }, "player-a", "en", now);
    assert.deepEqual(parsed?.items, [seen, poll]);
    assert.equal(parsed?.caughtUp, true);
  });

  it("does not resurface the same cached card twice", () => {
    const parsed = parseFeedSnapshot({ ...snapshot, items: [poll, { ...poll }] }, "player-a", "en", now);
    assert.deepEqual(parsed?.items, [poll]);
  });
});
