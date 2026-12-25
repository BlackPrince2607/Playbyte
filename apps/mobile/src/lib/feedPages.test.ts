import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { FeedGame, FeedItem, FeedMoment } from "../api";
import {
  MOMENT_REPEAT_GAP,
  alignFeedPage,
  appendFeedPage,
  continueFeedRefresh,
  feedCaughtUp,
  feedKeys,
  inlineFeedSeed,
  insertCaughtUpBreak,
  prioritizeUnansweredFeed,
  remixFeedCadence,
  updateCaughtUpBreak,
} from "./feedPages";

const moment = (id: string, myOptionId?: string) =>
  ({ type: "moment", id, myOptionId: myOptionId ?? null }) as FeedMoment;
const trivia = (id: string, myOptionId?: string) =>
  ({
    type: "moment",
    id,
    myOptionId: myOptionId ?? null,
    scoringMode: "correct_option",
  }) as FeedMoment;
const game = (key: string, engine?: string) => ({ type: "mini_game", key, engine }) as FeedGame;
const ids = (items: FeedItem[]) =>
  items.map((i) => (i.type === "moment" || i.type === "feed_break" ? i.id : i.key));

describe("feed pages", () => {
  it("drops answered polls and keeps the remaining cards and games", () => {
    const next = prioritizeUnansweredFeed([
      moment("played-a", "opt"),
      game("tap"),
      moment("fresh"),
      moment("played-b", "opt"),
      game("maze"),
      moment("fresh-2"),
    ]);
    assert.deepEqual(ids(next), ["tap", "fresh", "maze", "fresh-2"]);
  });

  it("drops answered cards and keeps the remaining trivia, games, and polls", () => {
    const next = prioritizeUnansweredFeed([
      trivia("t1", "opt"),
      game("tap"),
      moment("p1"),
      trivia("t2"),
      game("maze"),
      moment("p2"),
      trivia("t3", "opt"),
      moment("p3"),
      moment("p4"),
    ]);
    assert.deepEqual(ids(next), ["t2", "tap", "p1", "maze", "p2", "p3", "p4"]);
  });

  it("keeps an already-mixed unanswered feed in trivia → game → poll order", () => {
    const items = [trivia("t1"), game("tap"), moment("p1"), trivia("t2"), game("maze"), moment("p2")];
    assert.deepEqual(ids(prioritizeUnansweredFeed(items)), ["t1", "tap", "p1", "t2", "maze", "p2"]);
  });

  it("remixFeedCadence restores trivia → game → poll from a poll-heavy prefix", () => {
    const next = remixFeedCadence([
      moment("p1"),
      moment("p2"),
      moment("p3"),
      trivia("t1"),
      game("tap"),
      moment("p4"),
      trivia("t2"),
      game("maze"),
    ]);
    assert.deepEqual(ids(next), ["t1", "tap", "p1", "t2", "maze", "p2", "p3", "p4"]);
  });

  it("opens on trivia instead of Balloon Pop or Fact or Fake", () => {
    const next = prioritizeUnansweredFeed([
      game("balloon_pop", "tap_dont_tap"),
      trivia("t1"),
      moment("p1"),
      game("fact_fake_sports", "fact_fake"),
      trivia("t2"),
      moment("p2"),
    ]);
    assert.deepEqual(ids(next), [
      "t1",
      "balloon_pop",
      "p1",
      "t2",
      "fact_fake_sports",
      "p2",
    ]);
  });

  it("continues trivia → game → poll onto the next page", () => {
    const current = [trivia("t1"), game("tap", "tap"), moment("p1"), trivia("t2")];
    const next = alignFeedPage(current, [trivia("t3"), moment("p2"), game("balloon_pop", "tap_dont_tap")]);
    assert.deepEqual(ids(next), ["balloon_pop", "p2", "t3"]);
  });

  it("appends new moments and games after the current page", () => {
    const next = appendFeedPage([moment("a"), game("tap")], [moment("b"), game("maze")]);
    assert.deepEqual(ids(next), ["a", "tap", "b", "maze"]);
  });

  it("skips moments that are already in the feed", () => {
    const next = appendFeedPage([moment("a"), moment("b")], [moment("b"), moment("c"), moment("a")]);
    assert.deepEqual(ids(next), ["a", "b", "c"]);
  });

  it("does not append a moment that already appeared earlier in the session", () => {
    const filler = Array.from({ length: MOMENT_REPEAT_GAP }, (_, i) => moment(`f${i}`));
    const current = [moment("a"), ...filler];
    const next = appendFeedPage(current, [moment("a")]);
    assert.equal(next, current);
  });

  it("never shows the same game twice in a row", () => {
    const next = appendFeedPage([moment("a"), game("tap")], [game("tap"), game("maze"), moment("b")]);
    assert.deepEqual(ids(next), ["a", "tap", "maze", "b"]);
  });

  it("returns the same array when nothing new arrives", () => {
    const current = [moment("a")];
    assert.equal(appendFeedPage(current, [moment("a")]), current);
  });

  it("gives repeated games unique keys that survive appending", () => {
    const first = [game("tap"), moment("a"), game("tap")];
    assert.deepEqual(feedKeys(first), ["g:tap", "m:a", "g:tap:1"]);
    const more = appendFeedPage(first, [moment("b"), game("tap")]);
    assert.deepEqual(feedKeys(more), ["g:tap", "m:a", "g:tap:1", "m:b", "g:tap:2"]);
  });

  it("puts the new page immediately after the cached card without remounting it", () => {
    const active = moment("old", "selected");
    const next = continueFeedRefresh([active, game("tap"), moment("stale")], [trivia("new"), game("maze")], 0, true);
    assert.equal(next[0], active);
    assert.deepEqual(ids(next), ["old", "new", "maze"]);
  });

  it("preserves a playing game's position and seed during a refresh", () => {
    const current = [moment("old"), game("tap"), moment("stale")];
    const next = continueFeedRefresh(current, [moment("old"), trivia("new"), game("maze")], 1, true);
    assert.equal(next[1], current[1]);
    assert.equal(feedKeys(next)[1], feedKeys(current)[1]);
    assert.deepEqual(ids(next), ["old", "tap", "new", "maze"]);
  });

  it("keeps the existing feed on empty, duplicate-only, or games-only refreshes while more cards can load", () => {
    const current = [moment("a"), game("tap")];
    for (const page of [[], [moment("a"), game("maze")], [game("maze"), game("tap")]]) {
      assert.equal(continueFeedRefresh(current, page, 0, true), current);
    }
  });

  it("shows the caught-up tick after a games-only refresh when new cards are finished", () => {
    const current = [moment("a"), game("tap")];
    const next = continueFeedRefresh(current, [game("maze")], 0, false);
    assert.deepEqual(ids(next), ["a", "tap", "caught-up"]);
  });

  it("brings moments back to a games-only feed after the active game", () => {
    const active = game("tap");
    const next = continueFeedRefresh([active, game("maze")], [moment("a")], 0, true);
    assert.equal(next[0], active);
    assert.deepEqual(ids(next), ["tap", "a"]);
  });

  it("does not shift an active card when the caught-up marker would move", () => {
    const marker = { type: "feed_break", id: "caught-up" } as const;
    const active = { ...moment("active"), feedTier: "backlog" } as const;
    const next = continueFeedRefresh([moment("old"), marker, active], [moment("new")], 2, true);
    assert.deepEqual(ids(next), ["old", "caught-up", "active", "new"]);
    assert.equal(next[2], active);
    const withoutMarker = [{ ...moment("fresh"), feedTier: "fresh" } as const, active, moment("older")];
    assert.deepEqual(ids(updateCaughtUpBreak(withoutMarker, 1)), ["fresh", "active", "older", "caught-up"]);
  });

  it("puts the caught-up tick after every unplayed card, including backlog", () => {
    const next = insertCaughtUpBreak([
      { ...moment("fresh"), feedTier: "fresh" },
      game("tap"),
      { ...moment("skipped"), feedTier: "seen", startsAt: new Date().toISOString() },
      { ...moment("old"), feedTier: "backlog" },
      { ...moment("played", "opt"), feedTier: "played" },
    ]);
    assert.deepEqual(ids(next), ["fresh", "tap", "old", "caught-up", "skipped"]);
    const kept = prioritizeUnansweredFeed([
      { ...moment("fresh"), feedTier: "fresh" },
      game("tap"),
      { ...moment("skipped"), feedTier: "seen", startsAt: new Date().toISOString() },
      { ...moment("old"), feedTier: "backlog" },
      { ...moment("played", "opt"), feedTier: "played" },
    ]);
    assert.deepEqual(ids(kept), ["tap", "fresh", "old", "skipped"]);
    assert.deepEqual(ids(insertCaughtUpBreak(kept)), ["tap", "fresh", "old", "caught-up", "skipped"]);
  });

  it("shows the caught-up tick on a games-only feed once new moments are finished", () => {
    assert.deepEqual(ids(insertCaughtUpBreak([game("tap"), game("maze")])), ["caught-up", "tap", "maze"]);
  });

  it("treats a finished moment pool as caught up even while a game cursor remains", () => {
    assert.equal(feedCaughtUp({ items: [game("tap")], cursor: "games", caughtUp: true }), true);
    assert.equal(feedCaughtUp({ items: [moment("fresh")], cursor: "more", caughtUp: false }), false);
    assert.equal(feedCaughtUp({ items: [game("tap")], cursor: "games" }), true);
    assert.equal(feedCaughtUp({ items: [moment("fresh")], cursor: null }), true);
    assert.equal(feedCaughtUp({ items: [moment("fresh")], cursor: null, caughtUp: false }), true);
  });

  it("does not show the caught-up tick while another page can still load", () => {
    const next = insertCaughtUpBreak(
      [
        { ...moment("fresh"), feedTier: "fresh" },
        { ...moment("played", "opt"), feedTier: "played" },
      ],
      true,
    );
    assert.deepEqual(ids(next), ["fresh", "played"]);
  });

  it("keeps unseen cards first, then skipped cards that were not answered", () => {
    const now = new Date().toISOString();
    const next = prioritizeUnansweredFeed([
      { ...moment("old"), feedTier: "backlog" },
      { ...moment("skipped"), feedTier: "seen", startsAt: now },
      game("tap"),
      { ...moment("fresh"), feedTier: "fresh", startsAt: now },
      { ...moment("played", "opt"), feedTier: "played" },
    ]);
    assert.deepEqual(ids(next), ["tap", "old", "fresh", "skipped"]);
  });

  it("keeps inline seeds stable for a card until the feed revision bumps", () => {
    const keys = feedKeys([game("choice"), moment("a"), game("choice")]);
    assert.equal(inlineFeedSeed(3, keys[0]!), inlineFeedSeed(3, keys[0]!));
    assert.notEqual(inlineFeedSeed(3, keys[0]!), inlineFeedSeed(4, keys[0]!));
    assert.notEqual(inlineFeedSeed(3, keys[0]!), inlineFeedSeed(3, keys[2]!));
  });
});
