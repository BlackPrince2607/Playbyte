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
  it("drops moments this viewer already saw, skipped, or answered", () => {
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
    assert.deepEqual(ids(next), ["tap", "fresh"]);
  });
});
