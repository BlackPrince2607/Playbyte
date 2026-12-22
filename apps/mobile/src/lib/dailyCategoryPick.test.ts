import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { DailyGameStatus, FeedGame } from "../api";
import { resolveDailyEntry } from "./dailyCategoryPick";

const game: FeedGame = { type: "mini_game", key: "fact_fake", title: "Trivia", blurb: "" };
const open: DailyGameStatus = { played: false, locked: false, rank: null, score: null };
const mustNotLoad = async () => assert.fail("Resolved a play without confirming it is open");

describe("Daily Arena entry", () => {
  it("opens the board for a played or locked next challenge", async () => {
    for (const status of [{ ...open, played: true }, { ...open, locked: true }]) {
      assert.deepEqual(await resolveDailyEntry(game.key, async () => status, mustNotLoad), {
        kind: "board",
        gameKey: game.key,
        reason: "already_played",
      });
    }
  });

  it("does not start a challenge on offline or missing status", async () => {
    for (const loadStatus of [
      async () => {
        throw new Error("offline");
      },
      async () => undefined,
    ]) {
      assert.deepEqual(await resolveDailyEntry(game.key, loadStatus, mustNotLoad), {
        kind: "board",
        gameKey: game.key,
        reason: "status_unavailable",
      });
    }
  });

  it("starts the exact game checked with the server or opens its board if unavailable", async () => {
    const loadStatus = async (key: string) => {
      assert.equal(key, game.key);
      return open;
    };
    const entry = await resolveDailyEntry(game.key, loadStatus, async (key) => {
      assert.equal(key, game.key);
      return game;
    });
    assert.deepEqual(entry, { kind: "play", game });
    assert.deepEqual(await resolveDailyEntry(game.key, loadStatus, async () => null), {
      kind: "board",
      gameKey: game.key,
      reason: "game_unavailable",
    });
  });
});
