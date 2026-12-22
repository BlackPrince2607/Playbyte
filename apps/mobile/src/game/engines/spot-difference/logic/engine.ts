import { selectItems } from "../../../content/query";
import { samplePreferFresh, seedUsedFromRecent } from "../../../content/recent";
import type { GameDefinition } from "../../../core/definition";
import type { EngineMeta, GameEngine, ReduceResult } from "../../../core/engine";
import { Json, Result, err, invalid, ok, valid } from "../../../core/types";
import { interpolate } from "../../../difficulty/controllers";
import type { DifficultyModel, DimensionSpec } from "../../../difficulty/types";
import {
  AnswerScoring,
  DEFAULT_ANSWER_SCORING,
  addBreakdown,
  answerScoring,
  maxAnswerPoints,
  scoreAnswer,
  timeRemainingBonus,
} from "../../../scoring";
import { pickItem } from "../../quiz/logic/distractors";
import { Difference, SpotParams, inRegion } from "./differences";
import { SpotOverlay, SpotPair, pairFromItem } from "./pairs";
import { ASPECT } from "./scene";

export const SPOT_DIMENSIONS: (DimensionSpec & { key: keyof SpotParams })[] = [
  // Count is informational — rounds always expose every baked diff on the pair.
  { key: "diffCount", label: "Differences", easy: 5, hard: 5 },
  { key: "shapeCount", label: "Scene detail", easy: 14, hard: 34 },
  { key: "subtlety", label: "Subtlety", easy: 0, hard: 1 },
  { key: "minSize", label: "Smallest changed object", easy: 0.03, hard: 0.012 },
  { key: "timeLimitMs", label: "Time per picture (ms)", easy: 75_000, hard: 45_000 },
];

export const SPOT_SCORING: AnswerScoring = { ...DEFAULT_ANSWER_SCORING, mistakePenalty: 3, hintPenalty: 5 };
export const CLEAR_BONUS = 50;
/** Extra tolerance around each hit region for finger imprecision. */
export const TOUCH_SLOP = 0.05;

const POOL_CAP = 40;

export type SpotAction = { type: "tap"; x: number; y: number };

export type SpotState = {
  v: 2;
  variation: string;
  total: number;
  round: number;
  score: number;
  streak: number;
  correct: number;
  attempts: number;
  misses: number;
  lives: number | null;
  pool: SpotPair[];
  used: string[];
  pairId: string | null;
  leftUrl: string;
  rightUrl: string;
  aspect: number;
  diffs: Difference[];
  overlays: SpotOverlay[];
  found: string[];
  revealed: string[];
  roundStart: number;
  roundEnd: number;
  roundLimitMs: number;
  lastFindAt: number;
  roundOver: boolean;
  roundMisses: number;
  roundHints: number;
  hintsUsed: number;
  lastTap: { x: number; y: number; ok: boolean; n: number } | null;
  level: number;
  breakdown: Record<string, number>;
  cfg: AnswerScoring;
};

const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);

function isSpotState(x: unknown): x is SpotState {
  if (!isObj(x) || x.v !== 2) return false;
  const nums = ["total", "round", "score", "streak", "correct", "attempts", "misses", "roundStart", "roundEnd", "roundLimitMs", "level", "aspect"];
  if (!nums.every((k) => typeof x[k] === "number" && Number.isFinite(x[k] as number))) return false;
  return (
    typeof x.leftUrl === "string" &&
    typeof x.rightUrl === "string" &&
    Array.isArray(x.diffs) &&
    Array.isArray(x.overlays) &&
    Array.isArray(x.found) &&
    Array.isArray(x.pool) &&
    Array.isArray(x.used) &&
    isObj(x.cfg) &&
    typeof x.roundOver === "boolean"
  );
}

function categoriesFor(def: GameDefinition, meta: EngineMeta): string[] | undefined {
  if (def.content?.categories?.length) return def.content.categories;
  if (def.category) return [def.category];
  return meta.variations.find((v) => v.id === def.variation)?.categories;
}

export function createSpotEngine(meta: EngineMeta, defaultRounds = 3): GameEngine<SpotState, SpotAction, SpotParams> {
  const difficulty: DifficultyModel<SpotParams> = {
    dimensions: SPOT_DIMENSIONS,
    paramsFor: (level) => interpolate(SPOT_DIMENSIONS, level, ["diffCount", "shapeCount", "timeLimitMs"]) as SpotParams,
    defaultController: "staircase",
  };
  const rounds = (def: GameDefinition) => Math.max(1, Math.min(10, def.roundCount ?? defaultRounds));
  const cfgOf = (def: GameDefinition) => answerScoring(def, SPOT_SCORING);
  const maxDiffs = SPOT_DIMENSIONS.find((d) => d.key === "diffCount")!.hard;
  const finished = (s: SpotState) => s.roundOver && (s.round >= s.total || s.lives === 0);

  function closeRound(s: SpotState, now: number): SpotState {
    const cleared = s.found.length >= s.diffs.length;
    const elapsed = Math.max(0, now - s.roundStart);
    const bonus = cleared ? timeRemainingBonus(Math.max(0, s.roundLimitMs - elapsed), s.roundLimitMs, CLEAR_BONUS) : 0;
    return { ...s, roundOver: true, score: s.score + bonus, breakdown: bonus ? addBreakdown(s.breakdown, { clear: bonus }) : s.breakdown };
  }

  return {
    meta,
    difficulty,

    checkDefinition(def) {
      if (!meta.variations.some((v) => v.id === def.variation)) return err(`spot_difference: unknown variation "${def.variation}"`);
      return ok(def);
    },

    // Full pack so a 4-picture theme cannot recycle the same scenes every play.
    contentNeeds: () => [{ types: ["spot_pair"], min: 8 }],

    maxScore: (def) => rounds(def) * (maxDiffs * maxAnswerPoints(cfgOf(def)) + CLEAR_BONUS),

    init(ctx, rng) {
      const themedItems = selectItems(ctx.content, { types: ["spot_pair"], categories: categoriesFor(ctx.def, meta) });
      const allItems = selectItems(ctx.content, { types: ["spot_pair"] });
      const themedIds = new Set(themedItems.map((item) => item.id));
      const themePairs = themedItems.map(pairFromItem).filter((p): p is SpotPair => p !== null);
      const extraPairs = allItems
        .filter((item) => !themedIds.has(item.id))
        .map(pairFromItem)
        .filter((p): p is SpotPair => p !== null);
      const avoid = ctx.avoidIds ?? [];
      // Retain seen pairs so an exhausted history can still start a round.
      const themePool = samplePreferFresh(themePairs, avoid, rng, POOL_CAP, true);
      const extraPool = samplePreferFresh(extraPairs, avoid, rng, Math.max(0, POOL_CAP - themePool.length), true);
      // Theme scenes first, then the rest of the pack so Play Again is not stuck on 4 pictures.
      const pool = [...themePool, ...extraPool];
      const seenAtStart = new Set(seedUsedFromRecent(pool.map((p) => p.id), ctx.avoidIds ?? [], rounds(ctx.def)));
      const total = Math.min(rounds(ctx.def), pool.filter((pair) => !seenAtStart.has(pair.id)).length);
      return {
        v: 2,
        variation: ctx.def.variation,
        total,
        round: 0,
        score: 0,
        streak: 0,
        correct: 0,
        attempts: 0,
        misses: 0,
        lives: ctx.def.lives ?? null,
        pool,
        used: seedUsedFromRecent(
          pool.map((p) => p.id),
          ctx.avoidIds ?? [],
          total,
        ),
        pairId: null,
        leftUrl: "",
        rightUrl: "",
        aspect: ASPECT,
        diffs: [],
        overlays: [],
        found: [],
        revealed: [],
        roundStart: ctx.now,
        roundEnd: ctx.now,
        roundLimitMs: 0,
        lastFindAt: ctx.now,
        roundOver: false,
        roundMisses: 0,
        roundHints: 0,
        hintsUsed: 0,
        lastTap: null,
        level: ctx.def.difficulty.start,
        breakdown: {},
        cfg: cfgOf(ctx.def),
      };
    },

    generateRound(s, { rng, params, level, now }) {
      if (!s.pool.length) throw new Error("spot_difference: no photo pairs in pool");
      const themeHint = `.${s.variation}.`;
      const unusedTheme = s.pool.filter((p) => !s.used.includes(p.id) && p.id.includes(themeHint));
      const unused = s.pool.filter((p) => !s.used.includes(p.id));
      const pickFrom = unusedTheme.length ? unusedTheme : unused;
      const picked = pickItem(
        pickFrom.map((p) => ({ id: p.id, answer: p.title, difficulty: p.difficulty, clues: [] })),
        new Set(s.used),
        level,
        rng,
        false,
      );
      if (!picked) throw new Error(s.pool.length ? "content_exhausted" : "spot_difference: no photo pairs in pool");
      const pair = s.pool.find((p) => p.id === picked.id)!;
      // Every baked pixel change must be tappable. Subsetting authored diffs left
      // visible-but-unscorable marks (taps looked “wrong” on real differences).
      const diffs = pair.diffs;
      const overlays = pair.overlays.filter((o) => diffs.some((d) => d.id === o.id));
      const limit = params.timeLimitMs;
      return {
        ...s,
        round: s.round + 1,
        pairId: pair.id,
        leftUrl: pair.leftUrl,
        rightUrl: pair.rightUrl,
        aspect: pair.aspect,
        diffs,
        overlays,
        found: [],
        revealed: [],
        used: [...s.used.filter((id) => id !== pair.id), pair.id],
        roundStart: now,
        roundEnd: now + limit,
        roundLimitMs: limit,
        lastFindAt: now,
        roundOver: false,
        roundMisses: 0,
        roundHints: 0,
        lastTap: null,
        level,
      };
    },

    validate(s, a) {
      if (s.roundOver) return invalid("round over");
      if (!a || a.type !== "tap" || typeof a.x !== "number" || typeof a.y !== "number") return invalid("bad action");
      const aspect = s.aspect || ASPECT;
      if (!Number.isFinite(a.x) || !Number.isFinite(a.y) || a.x < 0 || a.x > 1 || a.y < 0 || a.y > aspect) return invalid("outside picture");
      return valid;
    },

    reduce(s, a, { now }): ReduceResult<SpotState> {
      const n = (s.lastTap?.n ?? 0) + 1;
      const hit = s.diffs.find((d) => !s.found.includes(d.id) && inRegion(d, a.x, a.y, TOUCH_SLOP));
      if (!hit) {
        // Re-tapping an already found difference is harmless.
        if (s.diffs.some((d) => s.found.includes(d.id) && inRegion(d, a.x, a.y, TOUCH_SLOP))) return { state: s };
        const penalty = Math.min(s.score, s.cfg.mistakePenalty);
        let next: SpotState = {
          ...s,
          score: s.score - penalty,
          streak: 0,
          misses: s.misses + 1,
          roundMisses: s.roundMisses + 1,
          attempts: s.attempts + 1,
          lives: s.lives === null ? null : Math.max(0, s.lives - 1),
          lastTap: { x: a.x, y: a.y, ok: false, n },
          breakdown: addBreakdown(s.breakdown, { mistakes: -penalty }),
        };
        if (next.lives === 0) next = closeRound(next, now);
        return { state: next, outcome: { correct: false, responseMs: now - s.lastFindAt, mistakes: 1 } };
      }
      const streak = s.streak + 1;
      const hinted = s.revealed.includes(hit.id) ? 1 : 0;
      const b = scoreAnswer(s.cfg, {
        correct: true,
        responseMs: now - s.lastFindAt,
        limitMs: Math.round(s.roundLimitMs / Math.max(1, s.diffs.length)),
        streak,
        level: s.level,
        hintsUsed: hinted,
      });
      let next: SpotState = {
        ...s,
        score: s.score + b.total,
        streak,
        correct: s.correct + 1,
        attempts: s.attempts + 1,
        found: [...s.found, hit.id],
        lastFindAt: now,
        lastTap: { x: hit.x, y: hit.y, ok: true, n },
        breakdown: addBreakdown(s.breakdown, b),
      };
      if (next.found.length >= next.diffs.length) next = closeRound(next, now);
      return {
        state: next,
        outcome: { correct: true, responseMs: now - s.lastFindAt, points: b.total, hintUsed: hinted > 0 },
        events: [{ name: "spot_found", props: { kind: hit.kind, ...(s.pairId ? { itemId: s.pairId } : {}) } }],
      };
    },

    tick(s) {
      return { state: s };
    },

    hints(s) {
      if (s.roundOver) return [];
      const left = s.diffs.filter((d) => !s.found.includes(d.id) && !s.revealed.includes(d.id));
      return left.length ? [{ id: "reveal", label: "Where?", cost: s.cfg.hintPenalty }] : [];
    },

    applyHint(s, hintId, { rng }) {
      if (hintId !== "reveal" || s.roundOver) return { state: s };
      const left = s.diffs.filter((d) => !s.found.includes(d.id) && !s.revealed.includes(d.id));
      if (!left.length) return { state: s };
      return { state: { ...s, revealed: [...s.revealed, rng.pick(left).id], roundHints: s.roundHints + 1, hintsUsed: s.hintsUsed + 1 } };
    },

    status: (s) => (!s.roundOver ? "playing" : finished(s) ? "gameOver" : "roundOver"),

    progress: (s) => ({
      round: s.round,
      totalRounds: s.total,
      score: s.score,
      streak: s.streak,
      lives: s.lives ?? undefined,
    }),

    result: (s) => ({ score: s.score, correct: s.correct, attempts: s.attempts, breakdown: { ...s.breakdown, misses: s.misses } }),

    serialize: (s) => s as unknown as Json,

    restore(json): Result<SpotState> {
      return isSpotState(json) ? ok(json) : err("spot_difference: invalid saved state");
    },
  };
}
