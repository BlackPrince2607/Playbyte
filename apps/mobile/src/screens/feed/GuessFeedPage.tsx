import Ionicons from "@expo/vector-icons/Ionicons";
import { LinearGradient } from "expo-linear-gradient";
import { Component, type ErrorInfo, type ReactNode, useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Alert, Modal, Pressable, StyleSheet, Text, View } from "react-native";
import Animated from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { FeedGame, isApiError } from "../../api";
import { FriendPickerModal } from "../../components/FriendPickerModal";
import { TimerPill } from "../../components/MajaLogo";
import { PrimaryButton } from "../../components/PrimaryButton";
import { ScreenLoading } from "../../components/ScreenLoading";
import { useApp } from "../../context/AppContext";
import { useAuth } from "../../context/AuthContext";
import { useLanguage } from "../../context/LanguageContext";
import type { ContentBundle } from "../../game/content/types";
import { missingContent } from "../../game/content/query";
import { usedIdsFromState } from "../../game/content/recent";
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
import { gameBus, levelStore, newSessionId, recentIdsStore } from "../../game/platform/services";
import { SessionRunner } from "../../game/session/runner";
import type { CompletedPlay } from "../../game/session/types";
import { feedback } from "../../game/ui/feedback";
import { Confetti, FlashOverlay, StreakBadge, usePop } from "../../game/ui/motion";
import type { EngineModule } from "../../game/ui/types";
import { localizeGame } from "../../i18n/games";
import { fill } from "../../i18n/strings";
import { capture, gamePlayProps } from "../../lib/analytics";
import { createChallenge } from "../../lib/challenges";
import { inlineFeedSeed } from "../../lib/feedPages";
import { markEngineHowToSeen } from "../../lib/howtoStorage";
import { colors, radius, spacing } from "../../theme/colors";
import { type } from "../../theme/typography";
import { completionHandoffPlan } from "./completionHandoff";

export { isInlineFeedGame } from "../../game/inlineFeed";

/** Clears absolute FeedTopBar (avatar row ~40 + padding). */
const FEED_TOP_CLEARANCE = 56;

/** Board-style engines: one puzzle on the card (no multi-round 1/3 loop). */
const SINGLE_ROUND_INLINE_ENGINES = new Set([
  "word_search",
  "spot_difference",
  "memory",
  "maze",
  "connect_dots",
  "arrow_puzzle",
]);

/** Soft-start the count-up clock after landing; scroll stays free until first input. */
const AUTO_TIMER_MS = 2500;

/** @deprecated Prefer `isInlineFeedGame` — kept for FeedScreen import stability. */
export const isInlineGuessGame = isInlineFeedGame;

type Props = {
  item: FeedGame;
  height: number;
  isActive: boolean;
  /** Stable FlatList key for this occurrence (`g:flag`, `g:flag:1`, …). */
  cardKey: string;
  /** Replace-only feed epoch — swipe-away must not mint a new preview seed. */
  feedRevision: number;
  onComplete: (play: CompletedPlay) => void;
  onChallengeStart?: (challenge: { id: string; seed: string }) => void;
  onSignIn?: () => void;
  /** True while an in-feed round is live — parent can lock the paging feed. */
  onPlayingChange?: (playing: boolean) => void;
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
  cardKey,
  feedRevision,
  onComplete,
  onChallengeStart,
  onSignIn,
  onPlayingChange,
}: Props) {
  const { language, t, fonts: ui } = useLanguage();
  const { isSignedIn } = useAuth();
  const { friends, refreshFriends } = useApp();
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
  const [pickerOpen, setPickerOpen] = useState(false);
  const [busyFriend, setBusyFriend] = useState<string | null>(null);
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
      if (prev.phase === "ready" && prev.clock.paused) prev.clock.resume();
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
        capture("game_abandoned", {
          game_id: raw.key,
          elapsed_seconds: Math.round(latest.runner.durationMs / 1000),
        });
        latest.runner.abandon();
        setBoot({ phase: "idle" });
      }
    }, live ? 1800 : 450);
    return () => clearTimeout(timer);
  }, [isActive, raw.key]);

  useEffect(() => {
    if (!isActive) return;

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
      const definition = SINGLE_ROUND_INLINE_ENGINES.has(checked.value.engine)
        ? { ...checked.value, roundCount: 1 }
        : checked.value;
      const needs = mod.engine.contentNeeds(definition);
      const warmed = isEngineWarm(definition.engine, definition.variation);
      const content = await loadContent(needs, definition, { assetBudgetMs: warmed ? 0 : 400 });
      if (missingContent(content, needs)) throw new Error("content");
      markEngineWarm(definition.engine, definition.variation);
      const startLevel = await levelStore.get(definition.engine, definition.variation).catch(() => undefined);
      // Same recent-ids avoidance as GameHost so in-feed Play Again / restarts skip the last set.
      const avoidIds = await recentIdsStore.get(definition.engine, definition.variation).catch(() => [] as string[]);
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
      });

      setBoot({
        phase: "ready",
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
        message: e instanceof Error && e.message === "content" ? "content" : "start",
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

  async function challengeFriend(userId: string, name: string) {
    setBusyFriend(userId);
    try {
      const created = await createChallenge({ opponentUserId: userId, gameKey: raw.key });
      setPickerOpen(false);
      Alert.alert(t("challengeFriend"), fill(t("challengeSent"), { name }));
      onChallengeStart?.({ id: created.id, seed: created.seed });
    } catch (e) {
      Alert.alert(t("challengeFriend"), isApiError(e) ? e.userMessage : t("challengeSendFailed"));
    } finally {
      setBusyFriend(null);
    }
  }

  return (
    <View style={[styles.page, { height, paddingTop: insets.top + FEED_TOP_CLEARANCE }]}>
      <LinearGradient colors={["rgba(255,77,141,0.10)", "transparent", colors.background]} style={StyleSheet.absoluteFill} />
      <View style={styles.glow} />

      <View style={styles.card}>
        {boot.phase === "loading" || boot.phase === "idle" ? (
          <ScreenLoading label={t("loadingGame")} style={{ flex: 1, backgroundColor: "transparent" }} />
        ) : null}
        {boot.phase === "error" ? (
          <View style={styles.errorBox}>
            <Text style={[type.bodyLg, { color: colors.paper, textAlign: "center", fontFamily: ui.bodyBold }]}>
              {t("couldntStart")}
            </Text>
            <Text style={[type.bodySm, { color: colors.lilac, textAlign: "center", fontFamily: ui.body }]}>
              {boot.message === "content" ? t("contentUnavailable") : t("couldntStartBody")}
            </Text>
            <PrimaryButton label={t("retry")} onPress={restartPreview} style={{ marginTop: spacing.md }} />
          </View>
        ) : null}
        {boot.phase === "ready" ? (
          <ActiveGuess
            boot={boot}
            gameKey={raw.key}
            isActive={isActive}
            showChallenge={Boolean(onChallengeStart)}
            onOpenChallenge={() => {
              void refreshFriends();
              setPickerOpen(true);
            }}
            onComplete={onComplete}
            onRestart={restartPreview}
            onPlayingChange={onPlayingChange}
            onElapsedSec={setElapsedSec}
            onCommitted={() => {
              committedRef.current = true;
            }}
          />
        ) : null}
      </View>

      <View style={styles.editorial}>
        <View style={styles.editorialLeft}>
          <View style={styles.editorialBadge}>
            <Text style={styles.editorialBadgeText}>{item.title.slice(0, 1).toUpperCase()}</Text>
          </View>
          <View style={styles.editorialCopy}>
            <Text style={[styles.editorialTitle, { fontFamily: ui.bodyBold }]} numberOfLines={1}>
              {item.title}
            </Text>
            <Text style={[styles.editorialSubtitle, { fontFamily: ui.bodyMedium }]} numberOfLines={1}>
              {tag}
            </Text>
          </View>
        </View>
        <TimerPill active={isActive} resetKey={raw.key} seconds={elapsedSec} />
      </View>

      <FriendPickerModal
        visible={pickerOpen}
        friends={friends}
        signedIn={isSignedIn}
        busyUserId={busyFriend}
        onClose={() => setPickerOpen(false)}
        onSignIn={onSignIn}
        onSelect={(f) => void challengeFriend(f.userId, f.displayName)}
      />
    </View>
  );
}

function ActiveGuess({
  boot,
  gameKey,
  isActive,
  showChallenge,
  onOpenChallenge,
  onComplete,
  onRestart,
  onPlayingChange,
  onElapsedSec,
  onCommitted,
}: {
  boot: ReadyBoot;
  gameKey: string;
  isActive: boolean;
  showChallenge: boolean;
  onOpenChallenge: () => void;
  onComplete: (play: CompletedPlay) => void;
  onRestart: () => void;
  onPlayingChange?: (playing: boolean) => void;
  onElapsedSec?: (sec: number) => void;
  onCommitted?: () => void;
}) {
  const { t, fonts: ui } = useLanguage();
  const { runner, clock, mod, definition, content } = boot;
  const EngineView = mod.View;
  const HowTo = mod.HowTo;
  const quiet = !!mod.quietOutcomes;
  const snap = useSyncExternalStore(runner.subscribe, runner.getSnapshot);
  const scorePop = usePop(snap.score);
  const finished = useRef(false);
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;
  const startedRef = useRef(false);
  /** First real input — lock feed + mark committed play. Soft timer alone does not lock. */
  const [engaged, setEngaged] = useState(false);
  const [howToOpen, setHowToOpen] = useState(false);
  const now = useCallback(() => clock.now(), [clock]);

  const sessionLive =
    snap.status === "playing" ||
    snap.status === "roundOver" ||
    snap.status === "paused" ||
    snap.status === "completed";
  // Keep the feed locked through "completed" until the result handoff fires — unlocking
  // earlier re-rendered the parent and used to clear the onComplete timeout.
  const lockFeed = engaged && sessionLive;

  useEffect(() => {
    startedRef.current = false;
    setEngaged(false);
    onElapsedSec?.(0);
  }, [boot.sessionKey, onElapsedSec]);

  // Timeout / round end without a tap still needs the lock so completion handoff is stable.
  useEffect(() => {
    if (snap.status === "roundOver" || snap.status === "completed") setEngaged(true);
  }, [snap.status]);

  useEffect(() => {
    if (engaged) onCommitted?.();
  }, [engaged, onCommitted]);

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
      capture("game_started", {
        game_id: gameKey,
        game_type: definition.engine,
        source: source === "auto" ? "feed_inline_auto" : "feed_inline",
        ...gamePlayProps(),
      });
      runner.start();
      return true;
    },
    [runner, gameKey, definition.engine],
  );

  // Land → after a beat, start the count-up clock. Scroll stays free until first input.
  useEffect(() => {
    if (!isActive || snap.status !== "ready") return;
    const id = setTimeout(() => beginClock("auto"), AUTO_TIMER_MS);
    return () => clearTimeout(id);
  }, [isActive, snap.status, boot.sessionKey, beginClock]);

  // Drive bottom TimerPill from session clock (0 → more). Ranking uses the same durationMs.
  useEffect(() => {
    if (!isActive || snap.status === "ready" || snap.status === "abandoned") {
      onElapsedSec?.(0);
      return;
    }
    const push = () => onElapsedSec?.(Math.floor(clock.now() / 1000));
    push();
    const id = setInterval(push, 250);
    return () => clearInterval(id);
  }, [isActive, snap.status, clock, onElapsedSec, boot.sessionKey]);

  const dispatch = useCallback(
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (action: any) => {
      beginClock("input");
      if (!engaged) setEngaged(true);
      return runner.dispatch(action);
    },
    [runner, beginClock, engaged],
  );

  const requestHint = useCallback(
    (id: string) => {
      beginClock("input");
      if (!engaged) setEngaged(true);
      runner.useHint(id);
    },
    [runner, beginClock, engaged],
  );

  const openInstructions = useCallback(() => {
    if (HowTo) {
      setHowToOpen(true);
      return;
    }
    Alert.alert(t("instructions"), t("playInstructionsTip"));
  }, [HowTo, t]);

  const dismissHowTo = useCallback(() => {
    setHowToOpen(false);
    void markEngineHowToSeen(definition.engine);
  }, [definition.engine]);

  // Only engines that declare tickMs (e.g. memory flip unlock). No deadline-driven auto-timeout.
  const tickMs = mod.engine.meta.tickMs ?? 0;
  useEffect(() => {
    if (!isActive || snap.status !== "playing" || !tickMs) return;
    const id = setInterval(() => runner.tick(), tickMs);
    return () => clearInterval(id);
  }, [isActive, snap.status, tickMs, runner]);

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
      const seen = usedIdsFromState(snap.state);
      if (seen.length) {
        void recentIdsStore.record(definition.engine, definition.variation, seen).catch(() => {});
      }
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
    const id = setTimeout(() => onCompleteRef.current(play), 900);
    return () => clearTimeout(id);
    // Snapshot is final once status is "completed"; identity churn must not drop the handoff.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [snap.status]);

  const leave = useCallback(() => {
    capture("game_abandoned", {
      game_id: gameKey,
      elapsed_seconds: Math.round(runner.durationMs / 1000),
    });
    runner.abandon();
    onRestart();
  }, [runner, gameKey, onRestart]);

  const total = snap.totalRounds;
  const showRound = total == null || total > 1;
  const roundLabel = total
    ? `${Math.min(snap.round || 1, total)}/${total}`
    : fill(t("roundOnly"), { round: Math.max(1, snap.round) });
  const showHudChrome = engaged || sessionLive;

  return (
    <View style={styles.playRoot}>
      <View style={styles.hud}>
        {showHudChrome ? (
          <Pressable
            onPress={leave}
            accessibilityRole="button"
            accessibilityLabel={t("leaveTrivia")}
            hitSlop={10}
            style={styles.leaveBtn}
          >
            <Text style={[type.micro, { color: colors.lilac, fontFamily: ui.bodyMedium }]}>{t("leaveTrivia")}</Text>
          </Pressable>
        ) : (
          <View style={styles.hudSpacer} />
        )}
        {showHudChrome && showRound ? (
          <Text style={[type.micro, { color: colors.lilac, fontFamily: ui.bodyMedium }]}>{roundLabel}</Text>
        ) : null}
        <View style={styles.hudRight}>
          {showHudChrome ? <StreakBadge streak={snap.streak} /> : null}
          <Animated.Text style={[type.statsSm, scorePop, { color: colors.lime, fontFamily: ui.bodyBold }]}>
            {snap.score}
          </Animated.Text>
        </View>
      </View>

      {showHudChrome ? (
        <View style={styles.helpRow}>
          <Pressable
            onPress={openInstructions}
            accessibilityRole="button"
            accessibilityLabel={t("instructions")}
            hitSlop={8}
            style={({ pressed }) => [styles.helpChip, pressed && { opacity: 0.85 }]}
          >
            <Ionicons name="book-outline" size={13} color={colors.lilac} />
            <Text style={[type.micro, { color: colors.lilac, fontFamily: ui.bodyMedium }]}>{t("instructions")}</Text>
          </Pressable>
        </View>
      ) : null}

      <View style={styles.playfield}>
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
          />
        </InlinePlayErrorBoundary>
      </View>

      {showChallenge && !engaged ? (
        <View style={styles.challengeRow}>
          <Pressable
            onPress={onOpenChallenge}
            accessibilityRole="button"
            accessibilityLabel={t("challenge")}
            hitSlop={8}
            style={({ pressed }) => [styles.challengeChip, pressed && { opacity: 0.85 }]}
          >
            <Ionicons name="flash-outline" size={14} color={colors.paper} />
            <Text style={[type.micro, { color: colors.paper, fontFamily: ui.bodyMedium }]}>{t("challenge")}</Text>
          </Pressable>
        </View>
      ) : null}

      {quiet ? null : (
        <FlashOverlay seq={snap.lastOutcome?.seq} color={snap.lastOutcome?.correct ? colors.lime : colors.pink} />
      )}
      <Confetti active={snap.status === "completed"} />

      {HowTo ? (
        <Modal visible={howToOpen} animationType="slide" presentationStyle="fullScreen" onRequestClose={dismissHowTo}>
          <View style={{ flex: 1, backgroundColor: colors.background }}>
            <HowTo onDone={dismissHowTo} />
          </View>
        </Modal>
      ) : null}
    </View>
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
    backgroundColor: colors.background,
    paddingHorizontal: spacing.margin,
    paddingBottom: spacing.lg,
  },
  glow: {
    position: "absolute",
    top: 72,
    right: -36,
    width: 160,
    height: 160,
    borderRadius: 80,
    backgroundColor: "rgba(255,77,141,0.1)",
  },
  card: {
    flex: 1,
    minHeight: 0,
    backgroundColor: colors.card,
    borderRadius: 28,
    borderWidth: 1,
    borderColor: "rgba(42, 27, 78, 0.9)",
    paddingHorizontal: 20,
    paddingTop: 20,
    paddingBottom: 12,
    overflow: "hidden",
  },
  editorial: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    marginTop: 14,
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
  editorialBadgeText: { color: colors.background, fontSize: 16, fontWeight: "700" },
  editorialCopy: { flex: 1, minWidth: 0, gap: 2 },
  editorialTitle: { color: colors.paper, fontSize: 15, lineHeight: 18, fontWeight: "700" },
  editorialSubtitle: { color: "rgba(255,255,255,0.6)", fontSize: 12, lineHeight: 16 },
  errorBox: { flex: 1, justifyContent: "center", gap: spacing.sm, paddingHorizontal: spacing.sm },
  playRoot: { flex: 1, minHeight: 0 },
  hud: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    marginBottom: spacing.sm,
    minHeight: 32,
    paddingHorizontal: spacing.xs,
  },
  hudRight: { marginLeft: "auto", flexDirection: "row", alignItems: "center", gap: spacing.sm },
  hudSpacer: { width: 52 },
  leaveBtn: {
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.pill,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
  helpRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    marginBottom: spacing.xs,
    paddingHorizontal: spacing.xs,
  },
  helpChip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.pill,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
  playfield: { flex: 1, minHeight: 0, overflow: "hidden" },
  challengeRow: {
    alignItems: "center",
    paddingTop: spacing.sm,
    paddingBottom: spacing.xs,
  },
  challengeChip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: radius.pill,
    backgroundColor: "rgba(21,14,43,0.45)",
    borderWidth: 1,
    borderColor: "rgba(245,240,255,0.18)",
  },
});
