import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { FeedGame, FeedItem } from "../api";
import { isLocallyExhaustedGame, setLocallyExhaustedGame } from "./exhaustedFeedGames";
import { prioritizeUnansweredFeed } from "./feedPages";

const game = (key: string) =>
  ({
    type: "mini_game",
    key,
    title: key,
    blurb: "",
    engine: "guess",
  }) as FeedGame;

describe("cold-start exhaustion cache", () => {
  it("hides a game that was already marked exhausted", () => {
    setLocallyExhaustedGame("guess_mythology", true);
    const legend = game("guess_mythology");
    assert.equal(isLocallyExhaustedGame(legend), true);
    const next = prioritizeUnansweredFeed([legend, game("fact_fake")] as FeedItem[]);
    assert.deepEqual(
      next.map((item) => (item.type === "mini_game" ? item.key : item.type)),
      ["fact_fake"],
    );
    setLocallyExhaustedGame("guess_mythology", false);
  });
});
