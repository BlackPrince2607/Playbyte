import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { FeedGame, FeedItem, FeedMoment } from "../api";
import { withoutRepeatedMoments } from "./feedSeen";

const moment = (id: string, extra: Partial<FeedMoment> = {}) =>
  ({ type: "moment", id, myOptionId: null, ...extra }) as FeedMoment;
const game = (key: string) => ({ type: "mini_game", key }) as FeedGame;
const ids = (items: FeedItem[]) =>
  items.map((item) => (item.type === "moment" || item.type === "feed_break" ? item.id : item.key));

describe("feed seen filter", () => {
  it("drops answered cards and keeps skipped cards marked for replay", () => {
    const next = withoutRepeatedMoments(
      [
        moment("seen"),
        game("tap"),
        moment("answered"),
        moment("fresh"),
        moment("played", { myOptionId: "a", feedTier: "played" }),
        moment("skipped", { feedTier: "seen" }),
      ],
      new Set(["seen"]),
      { answered: "opt" },
    );
    assert.deepEqual(ids(next), ["tap", "fresh", "skipped"]);
  });

  it("keeps a later page from repeating a card already on screen", () => {
    const next = withoutRepeatedMoments(
      [moment("fresh"), moment("later")],
      new Set(["fresh"]),
    );
    assert.deepEqual(ids(next), ["later"]);
  });
});
