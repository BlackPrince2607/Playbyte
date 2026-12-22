import type { ComponentType } from "react";
import type { ContentBundle } from "../content/types";
import type { GameDefinition } from "../core/definition";
import type { AnyEngine } from "../core/engine";
import type { DispatchResult, SessionSnapshot } from "../session/runner";

/** Props every engine UI receives. Views render state and dispatch actions; they hold no rules. */
export type EngineViewProps<S, A> = {
  snapshot: SessionSnapshot<S>;
  state: S;
  dispatch: (action: A) => DispatchResult;
  requestHint: (hintId: string) => void;
  /** Session clock (active ms) — use for countdown rendering, never Date.now(). */
  now: () => number;
  definition: GameDefinition;
  content: ContentBundle;
  /** Resolves a content media URL to a cached local URI when available. */
  resolveAsset: (url: string) => string;
  /** Feed card host: drop outer padding / shrink minHeights. Defaults false (GameHost). */
  compact?: boolean;
  /** Feed card host: skip wallet-backed hint UI. */
  hideHints?: boolean;
  /** Feed card host: keep options tappable while session is still `ready` (timer not started). */
  allowReadyAnswer?: boolean;
  /** Feed card host: hold the opening frame until the player commits the first input. */
  previewFrozen?: boolean;
  /** Feed preview: vertical swipes page the feed instead of starting the game. */
  yieldFeedScroll?: boolean;
};

/** Feed cards stay playable in `ready` so the first tap can start the clock. */
export function feedCanAct(status: string, allowReadyAnswer?: boolean): boolean {
  return status === "playing" || (!!allowReadyAnswer && status === "ready");
}

export type EngineHowToProps = {
  onDone: () => void;
  title?: string;
};

export type EngineModule = {
  engine: AnyEngine;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  View: ComponentType<EngineViewProps<any, any>>;
  /** Comfortable response time for speed-aware difficulty (ms). */
  targetResponseMs?: number;
  /** Rapid-fire engines skip the host's per-outcome flash and haptic and give their own lighter feedback. */
  quietOutcomes?: boolean;
  /** Shown once before the countdown/start so rules are clear while the clock is still paused. */
  HowTo?: ComponentType<EngineHowToProps>;
};

export type { CompletedPlay } from "../session/types";
