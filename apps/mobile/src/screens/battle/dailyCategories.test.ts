import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { DAILY_CATEGORIES } from "./categories";

const BLOCKED = /^(tap_|maze_|word_search|spot_|connect_|arrow_|math_|lane_|fruit_|balloon_|odd_|find_pair)/;

describe("daily categories", () => {
  it("ships more than the original four quiz categories", () => {
    assert.ok(DAILY_CATEGORIES.length > 4);
    assert.deepEqual(
      DAILY_CATEGORIES.map((c) => c.id),
      [
        "trivia",
        "emoji",
        "movies",
        "music",
        "cricket",
        "football",
        "sports",
        "india",
        "science",
        "mythology",
        "food",
        "world",
      ],
    );
  });

  it("keeps speed, tap, maze, and puzzle games out of daily pools", () => {
    for (const cat of DAILY_CATEGORIES) {
      assert.ok(cat.gameKeys.length > 0, `${cat.id} needs a game pool`);
      for (const key of cat.gameKeys) {
        assert.equal(BLOCKED.test(key), false, `${cat.id} includes blocked game ${key}`);
      }
    }
  });
});
