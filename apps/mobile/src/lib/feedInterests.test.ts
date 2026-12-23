import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { FeedItem } from "../api";
import { filterFeedByInterests, gameMatchesInterests } from "./feedInterests";

const cricket = new Set(["cricket"]);

describe("feed interest filter", () => {
  it("keeps cricket question games and drops other categories", () => {
    assert.equal(gameMatchesInterests({ key: "guess_cricket", engine: "guess" }, cricket), true);
    assert.equal(gameMatchesInterests({ key: "guess_mythology", engine: "guess" }, cricket), false);
    assert.equal(gameMatchesInterests({ key: "fact_fake_football", engine: "fact_fake" }, cricket), false);
    assert.equal(gameMatchesInterests({ key: "emoji_bollywood", engine: "emoji_guess" }, cricket), false);
    assert.equal(gameMatchesInterests({ key: "math_rush", engine: "math_rush" }, cricket), false);
    assert.equal(gameMatchesInterests({ key: "tap_rush", engine: "tap" }, cricket), true);
  });

  it("keeps matching mini-games and drops unselected moment and game categories", () => {
    const items = [
      { type: "moment", id: "1", category: { slug: "cricket", name: "Cricket" } },
      { type: "mini_game", key: "guess_mythology", engine: "guess", title: "Guess the Legend", blurb: "" },
      { type: "moment", id: "2", category: { slug: "bollywood", name: "Bollywood" } },
      { type: "mini_game", key: "emoji_cricket", engine: "emoji_guess", title: "Cricket in Emoji", blurb: "" },
      { type: "mini_game", key: "tap_rush", engine: "tap", title: "Target Rush", blurb: "" },
    ] as FeedItem[];
    const kept = filterFeedByInterests(items, cricket);
    assert.deepEqual(
      kept.map((item) => (item.type === "moment" ? item.category?.slug : item.type === "mini_game" ? item.key : item.type)),
      ["cricket", "emoji_cricket", "tap_rush"],
    );
  });
});
