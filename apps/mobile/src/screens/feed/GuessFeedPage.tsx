import Ionicons from "@expo/vector-icons/Ionicons";
import { Component, type ErrorInfo, type ReactNode, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { AppState, Pressable, StyleSheet, Text, View } from "react-native";
import Animated from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api, FeedGame, isApiError } from "../../api";
import { HintCoinsModal, HintConfirmModal } from "../../components/HintCoinModals";
import { GameFeedSocial } from "../../components/GameFeedSocial";
import { TimerPill } from "../../components/MajaLogo";
import { PrimaryButton } from "../../components/PrimaryButton";
import { ScreenLoading } from "../../components/ScreenLoading";
import { WalletSheet } from "../../components/WalletSheet";
import { useApp } from "../../context/AppContext";
import { useAuth } from "../../context/AuthContext";
import { useLanguage } from "../../context/LanguageContext";
import type { ContentBundle } from "../../game/content/types";
import { missingContent } from "../../game/content/query";
import { loadQuestionHistory, syncPendingQuestionHistory } from "../../game/platform/questionHistory";
import { clearInlineSession, loadInlineSession, saveInlineSession } from "../../game/platform/inlineSession";
import { createClock, type SessionClock } from "../../game/core/clock";
import type { GameDefinition } from "../../game/core/definition";
import { resolveGame } from "../../game/core/resolve";
import { randomSeed } from "../../game/core/rng";
import { engineRegistry } from "../../game/engines";
import { registerEngines } from "../../game/engines/manifest";
import { LEGACY_REPLACEMENTS } from "../../game/engines/replacements";
import { isInlineFeedGame } from "../../game/inlineFeed";
import { loadContent, resolveAsset } from "../../game/platform/content";
import { awaitEnginePrefetch, isEngineWarm, markEngineWarm, prefetchGame } from "../../game/platform/prefetchGame";
import { gameBus, levelStore, newSessionId } from "../../game/platform/services";
import { SessionRunner } from "../../game/session/runner";
import type { CompletedPlay } from "../../game/session/types";
import { feedback } from "../../game/ui/feedback";
import { Confetti, usePop } from "../../game/ui/motion";
import type { EngineModule } from "../../game/ui/types";
import { useEngineTicks } from "../../game/ui/useEngineTicks";
import type { Hint } from "../../game/core/types";
import { localizeChrome } from "../../i18n/chrome";
import { localizeGame } from "../../i18n/games";
import { fill } from "../../i18n/strings";
import { gameKeyAvailable } from "../../lib/categoryAvailability";
import { ensureCategoryAvailability } from "../../lib/categoryAvailabilityStore";
import { capture, gamePlayProps } from "../../lib/analytics";
import { gameCategoryIcon } from "../../lib/categoryIcons";
import { hintCoinCost } from "../../lib/economy";
import { FEED_CHROME, feedContentTop } from "../../lib/feedLayout";
import { feedHintChipLabel } from "../../lib/feedHelp";
import { inlineFeedSeed } from "../../lib/feedPages";
import { feedGameInstructions } from "../../lib/feedInstructions";
import { markEngineHowToSeen } from "../../lib/howtoStorage";
import { spendHint } from "../../lib/walletApi";
import { colors, feedSpec, radius, spacing } from "../../theme/colors";
import { feedCard, type } from "../../theme/typography";
import { completionHandoffPlan } from "./completionHandoff";
import { GameBlurbHowTo } from "./GameBlurbHowTo";

export { isInlineFeedGame } from "../../game/inlineFeed";

/** @deprecated Prefer `isInlineFeedGame` — kept for FeedScreen import stability. */
export const isInlineGuessGame = isInlineFeedGame;

type Props = {
  item: FeedGame;
  height: number;
  isActive: boolean;
  /** False while the feed is mid-swipe so a stray touch cannot start the round. */
  inputEnabled?: boolean;
  /** Current scroll guard, checked when the player acts. */
  inputOpen?: () => boolean;
  /** Stable FlatList key for this occurrence (`g:flag`, `g:flag:1`, …). */
  cardKey: string;
  /** Replace-only feed epoch — swipe-away must not mint a new preview seed. */
  feedRevision: number;
  onComplete?: (play: CompletedPlay) => void;
  /** True while an in-feed round is live — parent can lock the paging feed. */
  onPlayingChange?: (playing: boolean) => void;
  onChallengeStart?: (challenge: { id: string; seed: string }) => void;
  onSignIn?: () => void;
};

type ReadyBoot = {
  mod: EngineModule;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  runner: SessionRunner<any, any, unknown>;
  clock: SessionClock;
  content: ContentBundle;
  definition: GameDefinition;
  sessionKey: number;
  feedRevision: number;
  cardKey: string;
  closed?: boolean;
};

type Boot =
  | { phase: "idle" }
  | { phase: "loading" }
  | { phase: "error"; message: string }
  | ({ phase: "ready" } & ReadyBoot);

export function GuessFeedPage({
  item: raw,
  height,
  isActive,
  inputEnabled = true,
  inputOpen,
  cardKey,
  feedRevision,
  onComplete,
  onPlayingChange,
  onChallengeStart,
  onSignIn,
}: Props) {
  const { language, t, fonts: ui } = useLanguage();
  const insets = useSafeAreaInsets();
  const item = localizeGame(raw, language);
  const tag =
    typeof item.config?.tag === "string" && item.config.tag.trim()
      ? String(item.config.tag).toUpperCase()
      : t("gameTag");

  const [boot, setBoot] = useState<Boot>({ phase: "idle" });
  const bootRef = useRef(boot);
  bootRef.current = boot;
  const [sessionKey, setSessionKey] = useState(0);
  /** Bottom TimerPill — count-up from soft-start / first input (ranking base). */
  const [elapsedSec, setElapsedSec] = useState(0);
  /** True once the player commits input (or the round ends) — swipe-away may abandon. */
  const committedRef = useRef(false);

  useEffect(() => {
    committedRef.current = false;
  }, [sessionKey, cardKey, feedRevision]);

  useEffect(() => {
    if (!isActive) return;
    prefetchGame(raw);
  }, [isActive, raw.key, raw.engine, raw.variation]);

  // Swipe-away: keep an unplayed preview (same question). Only abandon after the player committed.
  // Mid-play uses a long debounce: locking the feed / RefreshControl can flicker viewability
  // on the first PLAY tap; a short teardown remounted as loading (blank) then idle PLAY again.
  // Keep a just-finished session mounted so the complete→submit timeout can still fire.
  useEffect(() => {
    if (isActive) {
      const prev = bootRef.current;
      // Preview time must not advance the session clock. Resume only a session that already started.
      if (prev.phase === "ready" && prev.clock.paused) {
        const status = prev.runner.getSnapshot().status;
        if (status === "playing" || status === "roundOver") prev.clock.resume();
      }
      return;
    }
    const prev = bootRef.current;
    if (prev.phase !== "ready") return;
    const status = prev.runner.getSnapshot().status;
    if (status === "completed") return;

    // Accidental swipe past an unplayed card — pause and keep the same question mounted.
    if (!committedRef.current) {
      prev.clock.pause();
      return;
    }

    const live = status === "playing" || status === "roundOver" || status === "paused";
    // A card that is off screen must not keep running its round clock.
    if (live) prev.clock.pause();
    const timer = setTimeout(() => {
      const latest = bootRef.current;
      if (latest.phase !== "ready") return;
      const now = latest.runner.getSnapshot().status;
      if (now === "completed") return;
      if (now === "ready" || now === "abandoned") {
        setBoot({ phase: "idle" });
        return;
      }
      if (now === "playing" || now === "roundOver" || now === "paused") {
        // Swiping away pauses the session and keeps its progress for the next visit.
        if (now === "playing" || now === "roundOver") latest.runner.pause();
        void saveInlineSession(raw.key, cardKey, latest.runner.serialize(), false);
      }
    }, live ? 1800 : 450);
    return () => clearTimeout(timer);
  }, [isActive, raw.key]);

  useEffect(() => {
    // Mounted neighbour cards load before they scroll into view, so a swipe does not reveal a loader.
    const prev = bootRef.current;
    if (
      prev.phase === "ready" &&
      prev.sessionKey === sessionKey &&
      prev.feedRevision === feedRevision &&
      prev.cardKey === cardKey
    ) {
      const status = prev.runner.getSnapshot().status;
      // Keep live / finished sessions — never rebuild mid-play (that made PLAY "vanish").
      if (
        status === "ready" ||
        status === "completed" ||
        status === "playing" ||
        status === "roundOver" ||
        status === "paused"
      ) {
        return;
      }
    }

    let cancelled = false;
    setBoot({ phase: "loading" });
    (async () => {
      registerEngines();
      await ensureCategoryAvailability();
      if (!gameKeyAvailable(raw.key)) throw new Error("unavailable");
      const resolved = resolveGame(raw, {
        hasEngine: (id) => engineRegistry.has(id),
        replacements: LEGACY_REPLACEMENTS,
      });
      if (resolved.kind !== "sdk") throw new Error("unavailable");
      const def = resolved.definition;
      await awaitEnginePrefetch(def.engine, def.variation);
      const mod = await engineRegistry.load(def.engine);
      const checked = mod.engine.checkDefinition(def);
      if (!checked.ok) throw new Error(checked.error);
      // Use the same definition as GameHost so multi-round sessions (1/3) match Play Again.
      const definition = checked.value;
      const needs = mod.engine.contentNeeds(definition);
      const warmed = isEngineWarm(definition.engine, definition.variation);
      const content = await loadContent(needs, definition, { assetBudgetMs: warmed ? 0 : 400 });
      if (missingContent(content, needs)) throw new Error("content");
      markEngineWarm(definition.engine, definition.variation);
      const startLevel = await levelStore.get(definition.engine, definition.variation).catch(() => undefined);
      // Same recent-ids avoidance as GameHost so in-feed Play Again / restarts skip the last set.
      const avoidIds = await loadQuestionHistory(definition.engine, definition.variation);
      const saved = sessionKey > 0 ? null : await loadInlineSession(raw.key, cardKey);
      if (cancelled) return;

      const clock = createClock({ paused: true });
      // Preview seed is stable across swipe-away remounts; Play Again (sessionKey>0) reshuffles.
      const seed = sessionKey > 0 ? randomSeed() : inlineFeedSeed(feedRevision, cardKey);
      const runner = new SessionRunner({
        engine: mod.engine,
        definition,
        content,
        gameKey: raw.key,
        sessionId: newSessionId(),
        seed,
        clock,
        bus: gameBus,
        startLevel,
        targetResponseMs: mod.targetResponseMs,
        avoidIds,
        restore: saved && saved.session.engineId === definition.engine ? saved.session : undefined,
      });

      setBoot({
        phase: "ready",
        closed: Boolean(saved?.closed && saved.session.engineId === definition.engine),
        mod,
        runner,
        clock,
        content,
        definition,
        sessionKey,
        feedRevision,
        cardKey,
      });
    })().catch((e: unknown) => {
      if (cancelled) return;
      if (__DEV__) console.warn(`[inline-feed] ${raw.key} failed`, e);
      setBoot({
        phase: "error",
        message:
          e instanceof Error && e.message === "content_exhausted"
            ? "exhausted"
            : e instanceof Error && e.message === "content"
              ? "content"
              : "start",
      });
    });

    return () => {
      cancelled = true;
    };
  // Rebuild when Settings language changes so pack locale + chrome stay in sync.
  }, [isActive, sessionKey, language, raw.key, raw.engine, raw.variation, cardKey, feedRevision]);

  const restartPreview = useCallback(() => {
    setElapsedSec(0);
    setSessionKey((n) => n + 1);
  }, []);

  useEffect(() => {
    if (!isActive) setElapsedSec(0);
  }, [isActive, raw.key]);

  return (
    <View style={[styles.page, { height, paddingTop: feedContentTop(insets.top) }]}>
      <View style={styles.card}>
        {boot.phase === "loading" || boot.phase === "idle" ? (
          <ScreenLoading label={t("loadingGame")} style={{ flex: 1, backgroundColor: "transparent" }} />
        ) : null}
        {boot.phase === "error" ? (
          <View style={styles.errorBox}>
            <Text style={[type.bodyLg, { color: colors.paper, textAlign: "center", fontFamily: ui.bodyBold }]}>
              {boot.message === "exhausted" ? t("caughtUpTitle") : t("couldntStart")}
            </Text>
            <Text style={[type.bodySm, { color: colors.lilac, textAlign: "center", fontFamily: ui.body }]}>
              {boot.message === "exhausted"
                ? language === "hi"
                  ? "इस गेम के सभी सवाल पूरे हो चुके हैं। नए सवाल आने पर यह गेम फिर दिखेगा।"
                  : "You've answered every question in this game. It will return when new questions are available."
                : boot.message === "content"
                  ? t("contentUnavailable")
                  : t("couldntStartBody")}
            </Text>
            {boot.message === "exhausted" ? null : (
              <PrimaryButton label={t("retry")} onPress={restartPreview} style={{ marginTop: spacing.md }} />
            )}
          </View>
        ) : null}
        {boot.phase === "ready" ? (
          <ActiveGuess
            key={boot.runner.sessionId}
            boot={boot}
            gameKey={raw.key}
            cardKey={cardKey}
            title={item.title}
            blurb={item.blurb}
            isActive={isActive}
            inputEnabled={inputEnabled}
            inputOpen={inputOpen}
            onComplete={onComplete}
            onRestart={restartPreview}
            onPlayingChange={onPlayingChange}
            onSignIn={onSignIn}
            onElapsedSec={setElapsedSec}
            onCommitted={() => {
              committedRef.current = true;
            }}
          />
        ) : null}
      </View>

      <GameFeedSocial item={item} onSignIn={onSignIn} onChallengeStart={onChallengeStart} />

      <View style={styles.editorial}>
        <View style={styles.editorialLeft}>
          <View style={styles.editorialBadge}>
            <Text style={styles.editorialBadgeText}>{gameCategoryIcon(raw)}</Text>
          </View>
          <View style={styles.editorialCopy}>
            <Text style={[styles.editorialTitle, { fontFamily: ui.display }]} numberOfLines={1}>
              {item.title}
            </Text>
            <Text style={[styles.editorialSubtitle, { fontFamily: ui.displaySemiBold }]} numberOfLines={1}>
              {tag}
            </Text>
          </View>
        </View>
        <TimerPill active={isActive} resetKey={raw.key} seconds={elapsedSec} />
      </View>
    </View>
  );
}

function ActiveGuess({
  boot,
  gameKey,
  cardKey,
  title,
  blurb,
  isActive,
  inputEnabled,
  inputOpen,
  onComplete,
  onRestart,
  onPlayingChange,
  onElapsedSec,
  onCommitted,
  onSignIn,
}: {
  boot: ReadyBoot;
  gameKey: string;
  cardKey: string;
  title: string;
  blurb: string;
  isActive: boolean;
  inputEnabled: boolean;
  inputOpen?: () => boolean;
  onComplete?: (play: CompletedPlay) => void;
  onRestart: () => void;
  onPlayingChange?: (playing: boolean) => void;
  onElapsedSec?: (sec: number) => void;
  onCommitted?: () => void;
  onSignIn?: () => void;
}) {
  const { t, language, fonts: ui } = useLanguage();
  const { isSignedIn } = useAuth();
  const { wallet, applyWallet } = useApp();
  const { runner, clock, mod, definition, content } = boot;
  const EngineView = mod.View;
  const quiet = !!mod.quietOutcomes;
  const snap = useSyncExternalStore(runner.subscribe, runner.getSnapshot);
  const scorePop = usePop(snap.score);
  const finished = useRef(false);
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;
  const startedRef = useRef(false);
  /** Sheet: game_started = "User starts playing" — not the soft auto clock. */
  const startedAnalyticsRef = useRef(false);
  /** First real input — lock feed + mark committed play. Soft timer alone does not lock. */
  const [engaged, setEngaged] = useState(false);
  const [howToOpen, setHowToOpen] = useState(false);
  const [pendingHint, setPendingHint] = useState<Hint | null>(null);
  const [hintBusy, setHintBusy] = useState(false);
  const [coinError, setCoinError] = useState<{ hint: Hint; cost: number } | null>(null);
  const [shopOpen, setShopOpen] = useState(false);
  const hintKey = useRef<string | null>(null);
  const now = useCallback(() => clock.now(), [clock]);

  const sessionLive =
    snap.status === "playing" ||
    snap.status === "roundOver" ||
    snap.status === "paused" ||
    snap.status === "completed";
  // Keep the feed locked through "completed" until the result handoff fires — unlocking
  // earlier re-rendered the parent and used to clear the onComplete timeout.
  const lockFeed = engaged && sessionLive && !snap.error;

  useEffect(() => {
    startedRef.current = false;
    startedAnalyticsRef.current = false;
    setEngaged(false);
    onElapsedSec?.(0);
  }, [boot.sessionKey, onElapsedSec]);

  // Timeout / round end without a tap still needs the lock so completion handoff is stable.
  useEffect(() => {
    if (snap.status === "roundOver" || snap.status === "completed") setEngaged(true);
  }, [snap.status]);

  const emitGameStarted = useCallback(() => {
    if (startedAnalyticsRef.current) return;
    startedAnalyticsRef.current = true;
    capture("game_started", {
      game_id: gameKey,
      game_type: definition.engine,
      source: "feed_inline",
      ...gamePlayProps(),
    });
  }, [gameKey, definition.engine]);

  useEffect(() => {
    if (!engaged) return;
    emitGameStarted();
    onCommitted?.();
  }, [engaged, emitGameStarted, onCommitted]);

  // Only the engaged card toggles the feed lock. Soft-started timer still allows scroll-away.
  useEffect(() => {
    if (!lockFeed) return;
    onPlayingChange?.(true);
    return () => onPlayingChange?.(false);
  }, [lockFeed, onPlayingChange]);

  const beginClock = useCallback(
    (source: "auto" | "input") => {
      if (runner.getSnapshot().status !== "ready" || startedRef.current) return false;
      startedRef.current = true;
      if (source === "input") feedback("select");
      runner.start();
      return true;
    },
    [runner],
  );

  const holdPreview =
    definition.engine === "tap" ||
    definition.engine === "tap_dont_tap" ||
    definition.engine === "lane_dash";
  const reactionStart = definition.engine === "tap" && definition.variation === "reaction";
  // Every inline session waits for the first input, so time spent viewing the card is not play time.
  const previewWaiting = !engaged;

  // Drive bottom TimerPill from session clock (0 → more). Ranking uses the same durationMs.
  useEffect(() => {
    if (!isActive || snap.status === "ready" || snap.status === "abandoned" || previewWaiting) {
      onElapsedSec?.(0);
      return;
    }
    const push = () => onElapsedSec?.(Math.floor(clock.now() / 1000));
    push();
    const id = setInterval(push, 250);
    return () => clearInterval(id);
  }, [isActive, snap.status, clock, onElapsedSec, boot.sessionKey, previewWaiting]);

  const dispatch = useCallback(
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (action: any) => {
      if ((!inputEnabled || (inputOpen && !inputOpen())) && !engaged) return { accepted: false as const, reason: "feed-scroll" };
      const startingReaction = reactionStart && !engaged && runner.getSnapshot().status === "ready";
      beginClock("input");
      if (holdPreview && !engaged) runner.rebaseToNow();
      if (!engaged) setEngaged(true);
      // The tap that starts Reaction begins the wait for green; it is not a reaction response.
      if (startingReaction) return { accepted: true as const };
      return runner.dispatch(action);
    },
    [runner, beginClock, engaged, holdPreview, inputEnabled, inputOpen, reactionStart],
  );

  const requestHint = useCallback(
    (id: string) => {
      if ((!inputEnabled || (inputOpen && !inputOpen())) && !engaged) return;
      const hint = runner.getSnapshot().hints.find((h) => h.id === id);
      if (!hint) return;
      if (!isSignedIn) {
        onSignIn?.();
        return;
      }
      const cost = hintCoinCost(definition.engine, id);
      if (cost != null && wallet && wallet.balance < cost) {
        setCoinError({ hint, cost });
        return;
      }
      setPendingHint(hint);
    },
    [runner, inputEnabled, inputOpen, engaged, isSignedIn, onSignIn, definition.engine, wallet],
  );

  const confirmHint = useCallback(async () => {
    if (!pendingHint || hintBusy) return;
    const id = pendingHint.id;
    setHintBusy(true);
    beginClock("input");
    if (!engaged) setEngaged(true);
    const key = hintKey.current ?? `${runner.sessionId}:${id}:${Date.now()}`;
    hintKey.current = key;
    try {
      const available = runner.getSnapshot();
      if (available.status === "ready") beginClock("input");
      const live = runner.getSnapshot();
      if (live.status !== "playing" || !live.hints.some((h) => h.id === id)) {
        setPendingHint(null);
        return;
      }
      const res = await spendHint(definition.engine, id, key);
      hintKey.current = null;
      applyWallet(res);
      const applied = runner.useHint(id);
      if (!applied.accepted && __DEV__) console.warn("[hint] charged but not applied", applied.reason);
      capture("hint_unlocked", {
        game_id: gameKey,
        coin_cost: res.coinsSpent,
        balance_after: res.balance,
      });
      if (res.coinsSpent > 0) {
        capture("coin_spent", { amount: res.coinsSpent, reason: "hint", item_id: id });
      }
      setPendingHint(null);
    } catch (e) {
      const refused = isApiError(e) && (e.code === "insufficient_coins" || e.status === 422);
      if (refused) hintKey.current = null;
      if (isApiError(e) && e.code === "insufficient_coins") {
        const cost = hintCoinCost(definition.engine, id) ?? 0;
        setPendingHint(null);
        setCoinError({ hint: pendingHint, cost });
      }
    } finally {
      setHintBusy(false);
    }
  }, [pendingHint, hintBusy, beginClock, engaged, runner, definition.engine, applyWallet, gameKey]);

  const instructionBody = feedGameInstructions(blurb, t("playInstructionsTip"));

  const openInstructions = useCallback(() => {
    capture("game_instructions_opened", {
      game_id: gameKey,
      game_type: definition.engine,
      source: "guess_feed",
    });
    setHowToOpen(true);
  }, [definition.engine, gameKey]);

  const dismissHowTo = useCallback(() => {
    setHowToOpen(false);
    void markEngineHowToSeen(definition.engine);
  }, [definition.engine]);

  useEffect(() => {
    if (snap.status === "completed") setHowToOpen(false);
  }, [snap.status]);

  // Only engines that declare tickMs (e.g. memory flip unlock). No deadline-driven auto-timeout.
  const tickMs = mod.engine.meta.tickMs ?? 0;
  const tick = useCallback(() => runner.tick(), [runner]);
  const ticking = isActive && !snap.error && snap.status === "playing" && !!tickMs && !previewWaiting;
  useEngineTicks(ticking, tickMs, tick);

  useEffect(() => {
    if (snap.status !== "roundOver") return;
    const id = setTimeout(() => runner.advance(), mod.engine.meta.roundEndDelayMs ?? 900);
    return () => clearTimeout(id);
  }, [snap.status, snap.round, runner, mod.engine.meta.roundEndDelayMs]);

  const seq = snap.lastOutcome?.seq;
  const correct = snap.lastOutcome?.correct;
  useEffect(() => {
    if (quiet || seq === undefined) return;
    feedback(correct ? "success" : "error");
  }, [quiet, seq, correct]);

  // Completion handoff: unlocking the feed (live→false) re-renders FeedScreen with a new
  // onComplete identity. If we clearTimeout on that churn while finished stays true, the
  // result screen never opens — same pattern as GameHost (ref + status-only deps).
  useEffect(() => {
    const plan = completionHandoffPlan(snap.status, finished.current);
    if (!plan.scheduleHandoff) return;
    if (plan.runSideEffects) {
      finished.current = true;
      feedback("complete");
      void levelStore.set(definition.engine, definition.variation, snap.level).catch(() => {});
      // Answered questions are recorded from answer events as they happen.
      // Questions that were only displayed stay available.
    }
    const r = snap.result;
    const serialized = runner.serialize();
    const play: CompletedPlay = {
      gameKey,
      score: snap.score,
      durationMs: Math.round(runner.durationMs),
      sessionId: runner.sessionId,
      engine: mod.engine.meta.id,
      variation: definition.variation,
      engineVersion: mod.engine.meta.version,
      seed: serialized.seed,
      level: snap.level,
      correct: r?.correct,
      attempts: r?.attempts,
      breakdown: r?.breakdown,
      rounds: runner.rounds,
    };
    const id = setTimeout(() => onCompleteRef.current?.(play), 900);
    return () => clearTimeout(id);
    // Snapshot is final once status is "completed"; identity churn must not drop the handoff.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [snap.status]);

  const [closed, setClosed] = useState(Boolean(boot.closed));

  const saveProgress = useCallback(
    (closedState: boolean) => {
      const status = runner.getSnapshot().status;
      if (status === "completed") {
        void clearInlineSession(gameKey, cardKey);
        return;
      }
      void saveInlineSession(gameKey, cardKey, runner.serialize(), closedState);
    },
    [runner, gameKey, cardKey],
  );

  useEffect(() => {
    const sub = AppState.addEventListener("change", (state) => {
      if (state !== "active") saveProgress(closed);
    });
    return () => sub.remove();
  }, [saveProgress, closed]);

  useEffect(() => {
    if (snap.status === "completed") {
      void clearInlineSession(gameKey, cardKey);
      return;
    }
    if (snap.status === "playing" || snap.status === "roundOver" || snap.status === "paused") {
      void saveInlineSession(gameKey, cardKey, runner.serialize(), closed);
    }
  }, [snap.status, snap.round, snap.score, gameKey, cardKey, runner, closed]);

  useEffect(() => {
    // A session restored after backgrounding or reopening stays paused until the card is active.
    // A session closed with X stays paused behind its Resume control.
    if (!isActive || closed) return;
    if (runner.getSnapshot().status === "paused") runner.resume();
  }, [isActive, closed, runner, snap.status]);

  useEffect(() => {
    return () => {
      const status = runner.getSnapshot().status;
      if (status === "playing" || status === "roundOver" || status === "paused" || status === "abandoned") {
        void saveInlineSession(gameKey, cardKey, runner.serialize(), closed);
      }
    };
  }, [runner, gameKey, cardKey, closed]);

  const leave = useCallback(() => {
    // Keep the finished card alive until the delayed result handoff.
    if (runner.getSnapshot().status === "completed") return;
    capture("game_paused", {
      game_id: gameKey,
      elapsed_seconds: Math.round(runner.durationMs / 1000),
    });
    const status = runner.getSnapshot().status;
    if (status === "playing" || status === "roundOver") runner.pause();
    clock.pause();
    // Feed X pauses this card. The session stays saved for Resume, answered
    // questions remain consumed, and no completion reward is submitted.
    void syncPendingQuestionHistory();
    setClosed(true);
    saveProgress(true);
    onPlayingChange?.(false);
  }, [runner, gameKey, clock, onPlayingChange, saveProgress]);

  const resumeClosed = useCallback(() => {
    capture("game_resumed", {
      game_id: gameKey,
      elapsed_seconds: Math.round(runner.durationMs / 1000),
    });
    setClosed(false);
    saveProgress(false);
    if (runner.getSnapshot().status === "paused") runner.resume();
    if (engaged) clock.resume();
  }, [runner, clock, engaged, gameKey]);

  if (snap.error) {
    return (
      <View style={styles.errorBox}>
        <Text style={[type.bodyLg, { color: colors.paper, textAlign: "center", fontFamily: ui.bodyBold }]}>
          {snap.error === "content_exhausted" ? t("caughtUpTitle") : t("somethingWrong")}
        </Text>
        <Text style={[type.bodySm, { color: colors.lilac, textAlign: "center", fontFamily: ui.body }]}>
          {snap.error === "content_exhausted"
            ? language === "hi"
              ? "इस गेम के सभी सवाल पूरे हो चुके हैं। नए सवाल आने पर यह गेम फिर दिखेगा।"
              : "You've answered every question in this game. It will return when new questions are available."
            : t("gameStopped")}
        </Text>
        {snap.error === "content_exhausted" ? null : (
          <PrimaryButton label={t("retry")} onPress={leave} style={{ marginTop: spacing.md }} />
        )}
      </View>
    );
  }

  const total = snap.totalRounds;
  const showRound = total == null || total > 1;
  const roundLabel = total
    ? `${Math.min(snap.round || 1, total)}/${total}`
    : fill(t("roundOnly"), { round: Math.max(1, snap.round) });
  // Round/streak chrome is independent of the soft timer — show as soon as the card is mounted.
  const showHudChrome = snap.status !== "abandoned";
  const hintsOpen = snap.status === "ready" || snap.status === "playing";
  const playInput = inputEnabled || engaged;

  return (
    <View style={styles.playRoot}>
      <View style={styles.hud}>
        {showHudChrome && showRound ? (
          <View style={styles.progressPill}>
            <Text style={[styles.progressText, { fontFamily: ui.displaySemiBold }]} numberOfLines={1}>
              {roundLabel.replace("/", " / ")}
            </Text>
          </View>
        ) : (
          <View style={styles.hudSpacer} />
        )}
        <View style={styles.hudRight}>
          <Text style={[styles.scoreLabel, { fontFamily: ui.bodyMedium }]}>{t("statScore")}</Text>
          <Animated.Text style={[styles.scoreValue, scorePop, { fontFamily: ui.bodyBold }]}>{snap.score}</Animated.Text>
          <Pressable
            onPress={leave}
            disabled={snap.status === "completed"}
            accessibilityRole="button"
            accessibilityLabel={t("leaveTrivia")}
            hitSlop={10}
            style={({ pressed }) => [styles.leaveBtn, engaged && styles.leaveBtnPlaying, pressed && { opacity: 0.85 }]}
          >
            <Ionicons name="close" size={16} color="rgba(245,240,255,0.72)" />
          </Pressable>
        </View>
      </View>

      <View style={styles.playfield} pointerEvents={playInput ? "auto" : "none"}>
        <InlinePlayErrorBoundary onReset={onRestart} title={t("couldntStart")} retryLabel={t("retry")}>
          <EngineView
            snapshot={snap}
            state={snap.state}
            dispatch={dispatch}
            requestHint={requestHint}
            now={now}
            definition={definition}
            content={content}
            resolveAsset={resolveAsset}
            compact
            hideHints
            allowReadyAnswer={playInput}
            previewFrozen={holdPreview && !engaged}
            yieldFeedScroll={!engaged}
          />
        </InlinePlayErrorBoundary>
      </View>

      {snap.status === "completed" ? null : (
        <View style={styles.helpRow} pointerEvents={playInput ? "auto" : "none"}>
          {hintsOpen
            ? snap.hints.map((hint) => (
                <FeedHintChip
                  key={hint.id}
                  hint={hint}
                  label={localizeChrome(feedHintChipLabel(hint.id, hint.label), language)}
                  fontFamily={ui.displayMedium}
                  onPress={() => requestHint(hint.id)}
                />
              ))
            : null}
          <Pressable
            onPress={openInstructions}
            accessibilityRole="button"
            accessibilityLabel={t("rulesChip")}
            hitSlop={8}
            style={({ pressed }) => [styles.helpChip, pressed && { opacity: 0.85 }]}
          >
            <Ionicons name="help-circle-outline" size={14} color={feedSpec.lavender} />
            <Text style={[styles.helpLabel, { fontFamily: ui.displayMedium }]} numberOfLines={1}>
              {t("rulesChip")}
            </Text>
          </Pressable>
        </View>
      )}

      {closed ? (
        <View style={styles.closedOverlay}>
          <Text style={[styles.closedTitle, { fontFamily: ui.display }]}>{t("leaveTrivia")}</Text>
          <PrimaryButton label={t("resume")} onPress={resumeClosed} />
        </View>
      ) : null}

      <Confetti active={snap.status === "completed"} />

      <GameBlurbHowTo
        visible={howToOpen}
        title={title}
        blurb={instructionBody}
        extra={snap.hints.length ? t("hintRulesLine") : undefined}
        onDone={dismissHowTo}
      />
      <HintConfirmModal
        hint={pendingHint}
        engine={definition.engine}
        busy={hintBusy}
        onCancel={() => setPendingHint(null)}
        onConfirm={() => void confirmHint()}
      />
      <HintCoinsModal
        error={coinError}
        balance={wallet?.balance ?? 0}
        onCancel={() => setCoinError(null)}
        onEarn={() => {
          setCoinError(null);
          setShopOpen(true);
        }}
      />
      <WalletSheet visible={shopOpen} onClose={() => setShopOpen(false)} onSignIn={onSignIn} />
    </View>
  );
}

function hintIcon(id: string): "cut-outline" | "bulb-outline" {
  return id === "fifty" ? "cut-outline" : "bulb-outline";
}

function FeedHintChip({
  hint,
  label,
  fontFamily,
  onPress,
}: {
  hint: Hint;
  label: string;
  fontFamily: string;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={label}
      hitSlop={8}
      style={({ pressed }) => [styles.helpChip, pressed && { opacity: 0.85 }]}
    >
      <Ionicons name={hintIcon(hint.id)} size={14} color={feedSpec.lavender} />
      <Text style={[styles.helpLabel, { fontFamily }]} numberOfLines={1}>
        {label}
      </Text>
    </Pressable>
  );
}

/** Keeps an engine render crash from blanking the whole feed page. */
class InlinePlayErrorBoundary extends Component<
  { onReset: () => void; title: string; retryLabel: string; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    if (__DEV__) console.warn("[inline-feed] view crash", error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <View style={styles.errorBox}>
        <Text style={[type.bodyLg, { color: colors.paper, textAlign: "center" }]}>{this.props.title}</Text>
        <PrimaryButton
          label={this.props.retryLabel}
          onPress={() => {
            this.setState({ failed: false });
            this.props.onReset();
          }}
        />
      </View>
    );
  }
}

const styles = StyleSheet.create({
  page: {
    backgroundColor: feedSpec.screen,
    paddingHorizontal: FEED_CHROME.pagePadH,
    paddingBottom: FEED_CHROME.pagePadBottom,
  },
  card: {
    flex: 1,
    minHeight: 0,
    backgroundColor: feedSpec.card,
    borderRadius: FEED_CHROME.cardRadius,
    borderWidth: 1,
    borderColor: feedSpec.cardBorder,
    paddingHorizontal: FEED_CHROME.cardPadH,
    paddingTop: FEED_CHROME.cardPadTop,
    paddingBottom: FEED_CHROME.cardPadBottom,
    overflow: "hidden",
  },
  editorial: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    marginTop: FEED_CHROME.editorialMarginTop,
  },
  editorialLeft: { flexDirection: "row", alignItems: "center", gap: 12, flex: 1, minWidth: 0 },
  editorialBadge: {
    width: 40,
    height: 40,
    borderRadius: 12,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.lime,
  },
  editorialBadgeText: { fontSize: 20, lineHeight: 24 },
  editorialCopy: { flex: 1, minWidth: 0, gap: 2 },
  editorialTitle: { color: feedSpec.text, ...feedCard.editorialTitle },
  editorialSubtitle: { color: feedSpec.muted, ...feedCard.editorialSubtitle },
  errorBox: { flex: 1, justifyContent: "center", gap: spacing.sm, paddingHorizontal: spacing.sm },
  closedOverlay: {
    ...StyleSheet.absoluteFill,
    backgroundColor: feedSpec.card,
    alignItems: "center",
    justifyContent: "center",
    gap: spacing.md,
    zIndex: 5,
  },
  closedTitle: { color: colors.paper, fontSize: 22, textAlign: "center" },
  playRoot: { flex: 1, minHeight: 0, gap: FEED_CHROME.cardGap },
  hud: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    minHeight: 32,
    paddingHorizontal: spacing.xs,
  },
  hudLabel: { lineHeight: 14, includeFontPadding: false },
  hudRight: { marginLeft: "auto", flexDirection: "row", alignItems: "center", gap: spacing.sm },
  hudSpacer: { width: 28 },
  progressPill: {
    paddingHorizontal: 12,
    paddingVertical: 4,
    borderRadius: radius.pill,
    backgroundColor: feedSpec.well,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.10)",
  },
  progressText: { color: feedSpec.lavender, ...feedCard.progress },
  scoreLabel: { color: "rgba(255,255,255,0.50)", fontSize: 11, letterSpacing: 0.8, textTransform: "uppercase" },
  scoreValue: { color: colors.lime, fontSize: 18, lineHeight: 22 },
  leaveBtn: {
    width: 32,
    height: 32,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: radius.pill,
    backgroundColor: "#342059",
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.10)",
  },
  leaveBtnPlaying: {
    backgroundColor: colors.pink,
    borderColor: colors.pink,
  },
  helpRow: {
    flexDirection: "row",
    alignItems: "stretch",
    gap: 8,
    paddingTop: 10,
    borderTopWidth: 1,
    borderTopColor: "rgba(255,255,255,0.10)",
  },
  helpChip: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 9999,
    backgroundColor: feedSpec.well,
    borderWidth: 1,
    borderColor: feedSpec.helperBorder,
    minWidth: 0,
  },
  helpLabel: { color: feedSpec.lavender, ...feedCard.helper },
  playfield: { flex: 1, minHeight: 0, overflow: "hidden" },
});
