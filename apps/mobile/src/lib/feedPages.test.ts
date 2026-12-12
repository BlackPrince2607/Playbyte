import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { FeedGame, FeedItem, FeedMoment } from "../api";
import {
  MOMENT_REPEAT_GAP,
  alignFeedPage,
  appendFeedPage,
  continueFeedRefresh,
  feedKeys,
  inlineFeedSeed,
  prioritizeUnansweredFeed,
  remixFeedCadence,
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
const ids = (items: FeedItem[]) => items.map((i) => (i.type === "moment" ? i.id : i.key));

describe("feed pages", () => {
  it("sinks answered polls behind unanswered cards and games", () => {
    const next = prioritizeUnansweredFeed([
      moment("played-a", "opt"),
      game("tap"),
      moment("fresh"),
      moment("played-b", "opt"),
      game("maze"),
      moment("fresh-2"),
    ]);
    // No trivia on this page, so games lead and polls follow.
    assert.deepEqual(ids(next), ["tap", "fresh", "maze", "fresh-2", "played-a", "played-b"]);
  });

  it("re-mixes unanswered head into trivia → game → poll after sinking answers", () => {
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
    assert.deepEqual(ids(next), ["t2", "tap", "p1", "maze", "p2", "p3", "p4", "t1", "t3"]);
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
    assert.deepEqual(ids(next).slice(0, 3), ["t1", "balloon_pop", "p1"]);
    assert.equal(ids(next)[0], "t1");
  });

  it("continues trivia → game → poll onto the next page", () => {
    const current = [trivia("t1"), game("tap", "tap"), moment("p1"), trivia("t2")];
    const next = alignFeedPage(current, [trivia("t3"), moment("p2"), game("balloon_pop", "tap_dont_tap")]);
    // Previous page ended on trivia, so the next page resumes at the game slot.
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

  it("lets a moment come back once it has scrolled far enough away", () => {
    const filler = Array.from({ length: MOMENT_REPEAT_GAP }, (_, i) => moment(`f${i}`));
    const next = appendFeedPage([moment("a"), ...filler], [moment("a")]);
    assert.deepEqual(ids(next).slice(-1), ["a"]);
    assert.equal(next.length, MOMENT_REPEAT_GAP + 2);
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

  it("soft refresh stitches new moments onto the end without wiping the current feed", () => {
    const next = continueFeedRefresh([moment("old"), game("tap")], [moment("new"), game("maze")]);
    assert.deepEqual(ids(next!), ["old", "tap", "new", "maze"]);
  });

  it("soft refresh refuses to collapse a moment feed into games-only", () => {
    assert.equal(continueFeedRefresh([moment("a"), game("tap")], [game("maze"), game("tap")]), null);
  });

  it("soft refresh replaces a stuck games-only feed when moments return", () => {
    const next = continueFeedRefresh([game("tap"), game("maze")], [moment("a"), game("tap")]);
    assert.deepEqual(ids(next!), ["a", "tap"]);
  });

  it("keeps inline seeds stable for a card until the feed revision bumps", () => {
    const keys = feedKeys([game("choice"), moment("a"), game("choice")]);
    assert.equal(inlineFeedSeed(3, keys[0]!), inlineFeedSeed(3, keys[0]!));
    assert.notEqual(inlineFeedSeed(3, keys[0]!), inlineFeedSeed(4, keys[0]!));
    assert.notEqual(inlineFeedSeed(3, keys[0]!), inlineFeedSeed(3, keys[2]!));
  });
});
