import assert from "node:assert/strict";
import { describe, it } from "node:test";

import type { FeedItem } from "../api";
import { BATTLE_CATEGORIES, DAILY_CATEGORIES } from "../screens/battle/categories";
import {
  applyDisabledCategories,
  categorySlugAvailable,
  filterFeedByAvailability,
  gameKeyAvailable,
  packAllowed,
  parseDisabledCategoriesField,
  visibleCategories,
  visibleInterestCategories,
} from "./categoryAvailability";

const hidden = ["maths", "math-puzzles", "word-puzzles"];

describe("category availability", () => {
  it("hides disabled categories and disabled-only games", () => {
    applyDisabledCategories(hidden);
    assert.equal(categorySlugAvailable("cricket"), true);
    assert.equal(categorySlugAvailable("maths"), false);
    assert.equal(gameKeyAvailable("math_rush"), false);
    assert.equal(gameKeyAvailable("word_search"), false);
    assert.equal(gameKeyAvailable("emoji_phrase"), false);
    assert.equal(gameKeyAvailable("arrow_rush"), false);
    assert.equal(gameKeyAvailable("guess_cricket"), true);
    assert.equal(packAllowed("emoji_phrase"), false);
    assert.equal(packAllowed("word_group"), true);
  });

  it("keeps games shared with an available category", () => {
    applyDisabledCategories(hidden);
    assert.equal(gameKeyAvailable("connect_dots"), true);
    assert.equal(gameKeyAvailable("word_search_india"), true);
    assert.equal(gameKeyAvailable("odd_emoji"), true);
  });

  it("filters cached feed cards and disabled-only games", () => {
    applyDisabledCategories(hidden);
    const items = [
      { type: "moment", id: "1", category: { slug: "cricket", name: "Cricket" } },
      { type: "moment", id: "2", category: { slug: "maths", name: "Maths" } },
      { type: "moment", id: "3", category: { slug: "word-puzzles", name: "Word Puzzles" } },
      { type: "mini_game", key: "math_rush", engine: "math_rush", title: "Math Rush", blurb: "" },
      { type: "mini_game", key: "connect_dots", engine: "connect_dots", title: "Connect Dots", blurb: "" },
      { type: "mini_game", key: "word_search_india", engine: "word_search", title: "Word Search India", blurb: "" },
    ] as FeedItem[];
    assert.deepEqual(
      filterFeedByAvailability(items).map((item) => (item.type === "moment" ? item.id : item.type === "mini_game" ? item.key : item.type)),
      ["1", "connect_dots", "word_search_india"],
    );
  });

  it("hides daily emoji and keeps shared battle games", () => {
    applyDisabledCategories(hidden);
    const daily = visibleCategories(DAILY_CATEGORIES);
    assert.equal(daily.some((category) => category.id === "emoji"), false);
    assert.ok(daily.some((category) => category.id === "trivia"));
    const puzzle = visibleCategories(BATTLE_CATEGORIES).find((category) => category.id === "puzzle");
    assert.ok(puzzle);
    assert.equal(puzzle?.gameKeys.includes("word_search"), false);
    assert.equal(puzzle?.gameKeys.includes("arrow_rush"), false);
    assert.equal(puzzle?.gameKeys.includes("connect_dots"), true);
    assert.equal(puzzle?.gameKeys.includes("word_search_india"), true);
    const arcade = visibleCategories(BATTLE_CATEGORIES).find((category) => category.id === "arcade");
    assert.equal(arcade?.gameKeys.includes("math_rush"), false);
    assert.equal(arcade?.gameKeys.includes("tap_rush"), true);
  });

  it("reactivates categories when the backend sends an empty disabled list", () => {
    applyDisabledCategories([]);
    assert.equal(categorySlugAvailable("maths"), true);
    assert.equal(gameKeyAvailable("math_rush"), true);
    assert.equal(visibleCategories(DAILY_CATEGORIES).some((category) => category.id === "emoji"), true);
    applyDisabledCategories(hidden);
  });

  it("does not treat a missing config field as reactivation", () => {
    applyDisabledCategories(hidden);
    assert.equal(parseDisabledCategoriesField({ android: {} }), null);
    assert.deepEqual(parseDisabledCategoriesField({ disabledCategories: [] }), []);
    assert.deepEqual(
      visibleInterestCategories([
        { id: "1", slug: "cricket" },
        { id: "2", slug: "maths" },
      ]).map((category) => category.slug),
      ["cricket"],
    );
  });
});
