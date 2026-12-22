import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { FeedGame, FeedItem, FeedMoment } from "../api";
import { feedContentId, feedDeliveryFormat, feedGenre, isFeedItemEligible } from "./feedEligibility";
import { appendFeedPage, prioritizeUnansweredFeed } from "./feedPages";

const trivia = (id: string, extra: Partial<FeedMoment> = {}) =>
  ({
    type: "moment",
    id,
    myOptionId: null,
    scoringMode: "correct_option",
    prompt: id,
    options: [],
    ...extra,
  }) as FeedMoment;

const poll = (id: string, extra: Partial<FeedMoment> = {}) =>
  ({ type: "moment", id, myOptionId: null, scoringMode: "none", prompt: id, options: [], ...extra }) as FeedMoment;

const game = (key: string, extra: Partial<FeedGame> = {}) =>
  ({
    type: "mini_game",
    key,
    title: key,
    blurb: "",
    engine: "guess",
    config: { genre: "trivia", tag: "TRIVIA" },
    ...extra,
  }) as FeedGame;

const ids = (items: FeedItem[]) =>
  items.map((item) => (item.type === "moment" || item.type === "feed_break" ? item.id : item.key));

describe("universal feed eligibility", () => {
  it("filters seen trivia moments that were answered", () => {
    const next = prioritizeUnansweredFeed([trivia("seen-trivia", { myOptionId: "a", feedTier: "played" }), trivia("fresh")]);
    assert.deepEqual(ids(next), ["fresh"]);
  });

  it("filters trivia mini-games that the server marked ineligible", () => {
    const legend = game("guess_mythology", { genre: "trivia", eligible: false, deliveryFormat: "mini_game" });
    const next = prioritizeUnansweredFeed([legend, game("fact_fake_mythology"), trivia("fresh")]);
    assert.equal(feedGenre(legend), "trivia");
    assert.equal(feedDeliveryFormat(legend), "mini_game");
    assert.equal(isFeedItemEligible(legend), false);
    assert.deepEqual(ids(next), ["fact_fake_mythology", "fresh"]);
  });

  it("keeps poll ordering unchanged", () => {
    const next = prioritizeUnansweredFeed([
      poll("played", { myOptionId: "a", feedTier: "played" }),
      poll("skipped", { feedTier: "seen" }),
      poll("fresh", { feedTier: "fresh" }),
    ]);
    assert.deepEqual(ids(next), ["fresh", "skipped", "played"]);
  });

  it("uses stable identity for different delivery formats", () => {
    assert.equal(feedContentId(trivia("m1")), "moment:m1");
    assert.equal(feedContentId(game("guess_mythology", { contentId: "game:guess_mythology" })), "game:guess_mythology");
    assert.equal(feedGenre(trivia("m1")), "trivia");
    assert.equal(feedGenre(poll("p1")), "poll");
  });

  it("removes duplicate mini-game cards across paginated responses", () => {
    const current = [trivia("a"), game("guess_mythology"), game("maze")];
    const next = appendFeedPage(current, [game("guess_mythology"), trivia("b"), game("maze"), game("spot_city")]);
    assert.deepEqual(ids(next), ["a", "guess_mythology", "maze", "b", "spot_city"]);
  });

  it("removes duplicate mini-game cards inside one page", () => {
    const next = prioritizeUnansweredFeed([game("guess_mythology"), trivia("a"), game("guess_mythology")]);
    assert.deepEqual(ids(next), ["guess_mythology", "a"]);
  });
});
