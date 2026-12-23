import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { createManualClock } from "../core/clock";
import { SessionRunner } from "../session/runner";
import { definition, packBundle } from "../testing/harness";
import { guessEngine } from "../engines/guess/logic/engine";
import type { QuizState } from "../engines/quiz/logic/types";
import { answeredQuestionId } from "../content/questionEvents";

function legend(avoidIds: string[] = [], restore?: ReturnType<SessionRunner<QuizState>["serialize"]>) {
  const events: { type: string; name?: string }[] = [];
  const runner = new SessionRunner<QuizState>({
    engine: guessEngine,
    definition: definition({ engine: "guess", variation: "mythology", roundCount: 10 }),
    content: packBundle("myth_figure"),
    gameKey: "guess_mythology",
    sessionId: restore?.sessionId ?? "legend-session",
    seed: "legend-seed",
    clock: createManualClock(),
    avoidIds,
    restore,
  });
  return { runner, events };
}

describe("paused mini-game sessions", () => {
  it("pauses on close and restores the same round and question", () => {
    const { runner } = legend();
    runner.start();
    const first = runner.getSnapshot().state.q!;
    runner.dispatch({ type: "answer", optionId: first.answerId });
    runner.advance();
    const secondRound = runner.getSnapshot().round;
    const secondQuestion = runner.getSnapshot().state.q!.id;

    runner.pause();
    assert.equal(runner.getSnapshot().status, "paused");
    const saved = runner.serialize();

    const restored = legend([], saved).runner;
    assert.equal(restored.getSnapshot().status, "paused");
    assert.equal(restored.sessionId, saved.sessionId);
    assert.equal(restored.getSnapshot().round, secondRound);
    assert.equal(restored.getSnapshot().state.q!.id, secondQuestion);
    assert.ok(restored.serialize().actions.length >= 1);

    restored.resume();
    assert.equal(restored.getSnapshot().status, "playing");
    assert.equal(restored.getSnapshot().round, secondRound);
    assert.equal(restored.getSnapshot().state.q!.id, secondQuestion);
    assert.notEqual(restored.getSnapshot().status, "completed");
  });

  it("does not treat a displayed unanswered question as an answer event", () => {
    const { runner } = legend();
    runner.start();
    const shown = runner.getSnapshot().state.q!.id;
    runner.pause();
    assert.equal(runner.getSnapshot().state.q!.id, shown);
    assert.equal(runner.serialize().actions.length, 0);
    assert.equal(
      answeredQuestionId({
        type: "ENGINE",
        name: "quiz_timeout",
        sessionId: "s",
        gameKey: "guess_mythology",
        engineId: "guess",
        engineVersion: 1,
        variation: "mythology",
        round: 1,
        seed: "seed",
        clockMs: 0,
        ts: 0,
        props: { item: shown },
      }),
      null,
    );
  });

  it("shows the exhausted state when every mythology question is already answered", () => {
    const ids = packBundle("myth_figure").items.map((item) => item.id);
    const { runner } = legend(ids);
    assert.equal(runner.getSnapshot().state.q, null);
    assert.equal(runner.getSnapshot().state.exhausted, true);
    runner.start();
    assert.notEqual(runner.getSnapshot().status, "completed");
  });

  it("chooses an unseen mythology question while unseen questions remain", () => {
    const ids = packBundle("myth_figure").items.map((item) => item.id);
    const seen = ids.slice(0, Math.max(1, ids.length - 2));
    const { runner } = legend(seen);
    const question = runner.getSnapshot().state.q;
    assert.ok(question);
    assert.equal(seen.includes(question.id), false);
  });

  it("suppresses the Hindi copy of a question answered in English", () => {
    const ids = packBundle("myth_figure").items.map((item) => item.id);
    const hindiPool = ids.map((id) => `${id}.hi`);
    const { runner } = legend(ids.slice(0, 1));
    void hindiPool;
    const question = runner.getSnapshot().state.q;
    assert.ok(question);
    const avoided = legend([`${question.id}.hi`]);
    assert.notEqual(avoided.runner.getSnapshot().state.q?.id, question.id);
  });

  it("pause and abandon do not complete the session or award a finish", () => {
    const { runner } = legend();
    runner.start();
    const first = runner.getSnapshot().state.q!;
    runner.dispatch({ type: "answer", optionId: first.answerId });
    runner.pause();
    assert.equal(runner.getSnapshot().status, "paused");
    runner.abandon();
    assert.equal(runner.getSnapshot().status, "abandoned");
    assert.notEqual(runner.serialize().status, "completed");
  });
});
