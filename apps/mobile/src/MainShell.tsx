import { useCallback, useEffect, useRef, useState, type ComponentType, type ReactNode } from "react";
import {
  Alert,
  BackHandler,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import Animated, { FadeIn } from "react-native-reanimated";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { api, FeedGame, isApiError, type OnlineMatch } from "./api";
import { BottomNav, TabKey } from "./components/BottomNav";
import { CloseButton } from "./components/CloseButton";
import { CoinToast } from "./components/CoinToast";
import { ErrorState } from "./components/ErrorState";
import { MajaLogo } from "./components/MajaLogo";
import { PrimaryButton } from "./components/PrimaryButton";
import { ScreenLoading } from "./components/ScreenLoading";
import { StreakLaunchModal } from "./components/StreakLaunchModal";
import { StreakPledgeModal } from "./components/StreakPledgeModal";
import { WalletSheet } from "./components/WalletSheet";
import { useApp } from "./context/AppContext";
import { useLanguage } from "./context/LanguageContext";
import { localizeGame } from "./i18n/games";
import { nextGame } from "./game/discovery";
import { startGameAnalytics } from "./game/platform/analytics";
import { startQuestionHistoryRecording } from "./game/platform/questionHistory";
import { randomSeed } from "./game/core/rng";
import { sessionStore, submitQueue } from "./game/platform/services";
import { savePlay as submitAndDescribe, type SaveOutcome } from "./game/session/submitQueue";
import type { CompletedPlay, GameSession } from "./game/session/types";
import { GameHost } from "./game/ui/GameHost";
import { FeedScreen } from "./screens/feed/FeedScreen";
import { PostGameResultScreen } from "./screens/feed/PostGameResultScreen";
import { StreakScreen } from "./screens/feed/StreakScreen";
import { RewardsScreen } from "./screens/feed/RewardsScreen";
import { LeaderboardScreen } from "./screens/friends/LeaderboardScreen";
import { BattleFlow } from "./screens/battle/BattleFlow";
import {
  DailyCompeteFlow,
  type DailyFocusRequest,
} from "./screens/daily/DailyCompeteFlow";
import { DailyGameBoardScreen } from "./screens/daily/DailyGameBoardScreen";
import { pickDailyGameKeyForCategory, resolveDailyEntry } from "./lib/dailyCategoryPick";
import { visibleCategories } from "./lib/categoryAvailability";
import { BATTLE_CATEGORIES, DAILY_CATEGORIES } from "./screens/battle/categories";
import { InterestsScreen } from "./screens/onboarding/InterestsScreen";
import { LanguageScreen } from "./screens/onboarding/LanguageScreen";
import { ProfileSetupScreen } from "./screens/onboarding/ProfileSetupScreen";
import { WelcomeScreen } from "./screens/onboarding/WelcomeScreen";
import { NotificationsScreen } from "./screens/profile/NotificationsScreen";
import { SettingsScreen } from "./screens/profile/SettingsScreen";
import { WeeklyRecapScreen } from "./screens/profile/WeeklyRecapScreen";
import { SignInScreen } from "./screens/auth/SignInScreen";
import { useAuth } from "./context/AuthContext";
import { isSupabaseConfigured } from "./lib/supabase";
import {
  capture,
  gamePlayProps,
  markOnboardingStart,
  noteGameCompletedAnalytics,
  trackScreen,
} from "./lib/analytics";
import { getGamesCompletedLifetime, markDay0AppointmentShown, shouldShowDay0Appointment } from "./lib/retentionStorage";
import {
  ensureFcmPushRegistration,
  startFcmForegroundListener,
  startFcmTokenRefreshListener,
} from "./lib/pushTokens";
import { startStreakReminderListener } from "./lib/streakReminders";
import {
  getStreakDays,
  markPledgeOffered,
  markStreakLaunchShown,
  markStreakRepaired,
  pledgeAlreadyOffered,
  saveStreakPledge,
  shouldShowStreakLaunch,
  streakWeekCells,
} from "./lib/streakCalendar";
import { repairStreak } from "./lib/walletApi";
import { useFriendInvite } from "./lib/useFriendInvite";
import { colors, feedSpec, spacing } from "./theme/colors";
import { type } from "./theme/typography";

type DuelOpponent = { displayName: string; avatarKey: string | null };
type ActiveChallenge = { id: string; seed: string; opponent?: DuelOpponent };
type ActiveMatch = { id: string; seed: string; opponent?: DuelOpponent };
type GameResult = SaveOutcome & { game: FeedGame; play: CompletedPlay };

function rivalFromMatch(m: OnlineMatch | ActiveMatch | null | undefined): DuelOpponent | undefined {
  if (!m) return undefined;
  if ("opponent" in m && m.opponent) {
    return { displayName: m.opponent.displayName, avatarKey: m.opponent.avatarKey ?? null };
  }
  return undefined;
}

type MatchmakingSheetProps = {
  visible: boolean;
  gameKey: string;
  gameTitle: string;
  signedIn: boolean;
  onNeedSignIn: () => void;
  onClose: () => void;
  onMatched: (match: OnlineMatch) => void;
};

/** Lazy so a matchmaking module fault cannot take down cold start. */
function LazyMatchmakingSheet(props: MatchmakingSheetProps) {
  const [Sheet, setSheet] = useState<ComponentType<MatchmakingSheetProps> | null>(null);
  useEffect(() => {
    if (!props.visible || Sheet) return;
    let alive = true;
    void import("./components/MatchmakingSheet")
      .then((m) => {
        if (alive) setSheet(() => m.MatchmakingSheet);
      })
      .catch((e) => console.error("MatchmakingSheet load failed", e));
    return () => {
      alive = false;
    };
  }, [props.visible, Sheet]);
  if (!Sheet) return null;
  return <Sheet {...props} />;
}

type IntroSlidesProps = {
  page: number;
  onPageChange: (page: number) => void;
  onBack: () => void;
  onNext: () => void;
};

/** Defers Skia-heavy preview cards until the intro step actually opens. */
function LazyIntroSlides(props: IntroSlidesProps) {
  const { t } = useLanguage();
  const [Screen, setScreen] = useState<ComponentType<IntroSlidesProps> | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    let alive = true;
    void import("./screens/onboarding/IntroSlidesScreen")
      .then((m) => {
        if (alive) setScreen(() => m.IntroSlidesScreen);
      })
      .catch((e) => {
        console.error("IntroSlidesScreen load failed", e);
        if (alive) setUnavailable(true);
      });
    return () => {
      alive = false;
    };
  }, []);
  if (unavailable) {
    return (
      <ErrorState
        message="The intro preview couldn't load. You can still continue to sign in."
        retryLabel={t("continue")}
        onRetry={props.onNext}
        secondaryLabel={t("goBack")}
        onSecondary={props.onBack}
      />
    );
  }
  if (!Screen) {
    return (
      <View style={styles.center}>
        <ScreenLoading style={{ flex: 0 }} />
      </View>
    );
  }
  return <Screen {...props} />;
}

function BootLoading({ onRetry }: { onRetry: () => void }) {
  const { t } = useLanguage();
  const [showRetry, setShowRetry] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setShowRetry(true), 8_000);
    return () => clearTimeout(timer);
  }, []);

  return (
    <View style={styles.center}>
      <MajaLogo size="lg" />
      <ScreenLoading style={{ flex: 0, paddingTop: spacing.md }} />
      {showRetry ? (
        <View style={{ marginTop: 24, paddingHorizontal: 32, alignItems: "center", gap: 12 }}>
          <Text style={[type.bodySm, { color: colors.lilac, textAlign: "center" }]}>
            Still starting up. You can retry without signing out.
          </Text>
          <PrimaryButton label={t("retry")} onPress={onRetry} />
        </View>
      ) : null}
    </View>
  );
}

export function MainShell() {
  const {
    ready,
    bootError,
    onboardingDone,
    onboardingStep,
    setOnboardingStep,
    tab,
    setTab,
    promptSave,
    setPromptSave,
    completeOnboarding,
    resumeOnboarding,
    refreshFeed,
    retryBoot,
    items,
    noteEarn,
    refreshWallet,
    refreshFriends,
    refreshFriendRequests,
    me,
    streak,
    wallet,
    applyWallet,
    streakLaunch,
    clearStreakLaunch,
  } = useApp();
  const { googleAvailable, signInWithGoogle, isSignedIn, user } = useAuth();
  const { t, language, fonts: ui } = useLanguage();
  const [playing, setPlaying] = useState<FeedGame | null>(null);
  /** Fresh each solo start so remounts and procedural generators never reuse the prior set. */
  const [playSeed, setPlaySeed] = useState<string | undefined>(undefined);
  const [activeChallenge, setActiveChallenge] = useState<ActiveChallenge | null>(null);
  const [activeMatch, setActiveMatch] = useState<ActiveMatch | null>(null);
  const [onlineSearchGame, setOnlineSearchGame] = useState<FeedGame | null>(null);
  const [gameResult, setGameResult] = useState<GameResult | null>(null);
  const [retryingSave, setRetryingSave] = useState(false);
  const [showNotif, setShowNotif] = useState(false);
  const [showInterests, setShowInterests] = useState(false);
  /** Signed-in accounts with no saved picks must choose at least one category. */
  const [needsInterests, setNeedsInterests] = useState(false);
  const [showRecap, setShowRecap] = useState(false);
  const [showStreak, setShowStreak] = useState(false);
  const [showRewards, setShowRewards] = useState(false);
  const [showWallet, setShowWallet] = useState(false);
  const [showSignIn, setShowSignIn] = useState(false);
  const [signInEntryPoint, setSignInEntryPoint] = useState("unknown");
  const [showLeaderboard, setShowLeaderboard] = useState(false);
  /** Compete friends hub → challenge flow: preselect this friend. */
  const [battleFriendId, setBattleFriendId] = useState<string | null>(null);
  /** Invite accepted → open Compete friends hub. */
  const [openCompeteFriends, setOpenCompeteFriends] = useState(false);
  /** Active Daily Compete attempt (one lock per game per Daily Arena day). */
  const [activeDaily, setActiveDaily] = useState(false);
  /** Bumped after a daily play so Daily Compete boards reload ranks. */
  const [dailyRefreshNonce, setDailyRefreshNonce] = useState(0);
  /** Deep-link Daily tab to home or a specific board after a result dismiss. */
  const [dailyFocusRequest, setDailyFocusRequest] = useState<DailyFocusRequest | null>(null);
  const [gameSubmitting, setGameSubmitting] = useState(false);
  const [resumable, setResumable] = useState<GameSession | null>(null);
  const [restoring, setRestoring] = useState<GameSession | undefined>(undefined);
  const [welcomeAuthBusy, setWelcomeAuthBusy] = useState(false);
  const checkingOnboarding = useRef(false);
  const [checkingInterests, setCheckingInterests] = useState(false);
  const [signInError, setSignInError] = useState("");
  const [introPage, setIntroPage] = useState(0);
  const [finishingOnboarding, setFinishingOnboarding] = useState(false);
  /** Bumped when Feed is tapped while already on Feed — scroll the pager to the first card. */
  const [feedTopNonce, setFeedTopNonce] = useState(0);
  const wasSignedIn = useRef<boolean | null>(null);
  const [pledgeOpen, setPledgeOpen] = useState(false);
  const [launchOpen, setLaunchOpen] = useState(false);
  const [launchWeek, setLaunchWeek] = useState<ReturnType<typeof streakWeekCells>>([]);
  const [freezeBusy, setFreezeBusy] = useState(false);
  const [repairError, setRepairError] = useState("");
  const [pledgeHandled, setPledgeHandled] = useState(false);
  const freezeKey = useRef(`freeze-${Date.now()}`);

  useEffect(() => {
    if (!ready || !onboardingDone || playing || gameResult) return;
    let cancelled = false;
    void (async () => {
      try {
        if (!pledgeHandled) {
          const offered = await pledgeAlreadyOffered();
          if (cancelled) return;
          if (!offered) {
            setPledgeOpen(true);
            return;
          }
        }
        if (!streakLaunch || launchOpen) return;
        if (!(await shouldShowStreakLaunch()) || cancelled) return;
        const days = await getStreakDays();
        if (cancelled) return;
        setLaunchWeek(
          streakWeekCells({
            streak: streakLaunch.kind === "missed" ? streakLaunch.previous : streakLaunch.streak,
            claimedDays: days,
            missed: streakLaunch.kind === "missed",
          }),
        );
        setLaunchOpen(true);
        await markStreakLaunchShown();
      } catch {
        /* storage failure — skip the popup */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [ready, onboardingDone, playing, gameResult, streakLaunch, pledgeHandled, launchOpen]);

  const showNewFriend = useCallback(() => {
    void refreshFriends(true);
    void refreshFriendRequests(true);
    setOpenCompeteFriends(true);
    setTab("compete");
  }, [refreshFriends, refreshFriendRequests, setTab]);
  const invite = useFriendInvite({ active: ready && onboardingDone, isSignedIn, onAdded: showNewFriend });

  useEffect(() => {
    if (!ready) return;
    return startStreakReminderListener();
  }, [ready]);

  useEffect(() => {
    if (!ready || !isSignedIn) return;
    void ensureFcmPushRegistration();
    const stopRefresh = startFcmTokenRefreshListener();
    const stopForeground = startFcmForegroundListener();
    return () => {
      stopRefresh();
      stopForeground();
    };
  }, [ready, isSignedIn]);

  // Once the app is up: start analytics, retry plays that failed to submit and offer to resume an interrupted game.
  useEffect(() => {
    if (!ready || !onboardingDone) return;
    startGameAnalytics();
    startQuestionHistoryRecording();
    void submitQueue
      .flush()
      .then((sent) => {
        if (sent > 0) void refreshWallet();
      })
      .catch(() => {});
    void sessionStore
      .load()
      .then(setResumable)
      .catch(() => {});
  }, [ready, onboardingDone, refreshWallet]);

  const maybeDay0Appointment = useCallback(async () => {
    try {
      const plays = await getGamesCompletedLifetime();
      if (!(await shouldShowDay0Appointment(plays))) return;
      await markDay0AppointmentShown();
      Alert.alert(t("yourStreak"), t("day0Appointment"));
    } catch {
      /* ignore */
    }
  }, [t]);

  const dismissOverlays = useCallback(() => {
    setShowSignIn(false);
    setSignInError("");
    setShowLeaderboard(false);
    setShowNotif(false);
    setShowInterests(false);
    setShowRecap(false);
    setShowStreak(false);
    setDailyFocusRequest(null);
    setPlaying(null);
    setActiveChallenge(null);
    setActiveMatch(null);
    setOnlineSearchGame(null);
    setRestoring(undefined);
    setGameResult(null);
  }, []);

  const isSignedInRef = useRef(isSignedIn);
  isSignedInRef.current = isSignedIn;

  // After logout / session loss: drop overlays and require sign-in again.
  // Debounce so a brief null user during token refresh does not bounce to Welcome.
  useEffect(() => {
    if (wasSignedIn.current === null) {
      wasSignedIn.current = isSignedIn;
      return;
    }
    if (wasSignedIn.current && !isSignedIn) {
      const timer = setTimeout(() => {
        if (isSignedInRef.current) {
          wasSignedIn.current = true;
          return;
        }
        wasSignedIn.current = false;
        dismissOverlays();
        setTab("feed");
        setPromptSave(false);
        void resumeOnboarding("signup");
      }, 750);
      return () => clearTimeout(timer);
    }
    wasSignedIn.current = isSignedIn;
  }, [isSignedIn, dismissOverlays, setTab, setPromptSave, resumeOnboarding]);

  useEffect(() => {
    if (!ready || !onboardingDone || !isSignedIn) {
      setNeedsInterests(false);
      return;
    }
    let cancelled = false;
    void api<{ categories: unknown[] }>("/v1/me/interests")
      .then((r) => {
        if (!cancelled) setNeedsInterests(!(r.categories?.length));
      })
      .catch(() => {
        /* keep the feed reachable if interests can't load */
      });
    return () => {
      cancelled = true;
    };
  }, [ready, onboardingDone, isSignedIn, user?.id]);

  // Legacy guest installs finished onboarding without an account — send them to signup.
  useEffect(() => {
    if (!ready || !onboardingDone || isSignedIn) return;
    const timer = setTimeout(() => {
      if (isSignedInRef.current) return;
      void resumeOnboarding("signup");
    }, 750);
    return () => clearTimeout(timer);
  }, [ready, isSignedIn, onboardingDone, resumeOnboarding]);

  /**
   * After Google sign-in: returning accounts already have categories on the
   * server — skip create-profile / pick-categories and enter the app. New
   * accounts (or incomplete ones) continue at profile setup.
   * Onboarding completion is device-local, so a reinstall or sign-out would
   * otherwise show the full create-account flow again.
   */
  const requestSignIn = useCallback((entryPoint: string) => {
    setSignInEntryPoint(entryPoint);
    capture("sign_in_requested", { entry_point: entryPoint });
    setShowSignIn(true);
  }, []);

  const continueAfterAuth = useCallback(async () => {
    if (checkingOnboarding.current) return;
    checkingOnboarding.current = true;
    setCheckingInterests(true);
    try {
      const r = await api<{ categories: unknown[] }>("/v1/me/interests");
      if (!Array.isArray(r.categories)) throw new Error("Missing interests in account response");
      if (r.categories.length) {
        capture("onboarding_auth_routed", {
          next_step: "app",
          reason: "interests_complete",
        });
        if (!onboardingDone) await completeOnboarding();
        else void refreshFeed();
        return;
      }
      capture("onboarding_auth_routed", {
        next_step: "profile",
        reason: "needs_profile",
      });
      if (onboardingDone) await resumeOnboarding("profile");
      else setOnboardingStep("profile");
    } catch (e) {
      // A server error does not imply a new account. Let the signed-in user retry.
      if (!onboardingDone) {
        Alert.alert(
          "Couldn't verify your account setup",
          isApiError(e) ? e.userMessage : "Check your connection, then continue with your account.",
        );
      }
    } finally {
      checkingOnboarding.current = false;
      setCheckingInterests(false);
    }
  }, [onboardingDone, completeOnboarding, refreshFeed, resumeOnboarding, setOnboardingStep]);

  const welcomeGoogle = useCallback(async () => {
    if (welcomeAuthBusy) return;
    setWelcomeAuthBusy(true);
    const startedAt = Date.now();
    const attemptId = `si_${Date.now().toString(36)}`;
    capture("sign_in_started", {
      provider: "google",
      entry_point: "onboarding_welcome",
      attempt_id: attemptId,
    });
    try {
      await signInWithGoogle();
      capture("sign_in_completed", {
        provider: "google",
        entry_point: "onboarding_welcome",
        attempt_id: attemptId,
        elapsed_ms: Date.now() - startedAt,
      });
      await continueAfterAuth();
    } catch (e) {
      const message = e instanceof Error ? e.message : "Google Sign-In failed";
      if (message.toLowerCase().includes("cancelled")) {
        capture("sign_in_cancelled", {
          provider: "google",
          entry_point: "onboarding_welcome",
          attempt_id: attemptId,
          elapsed_ms: Date.now() - startedAt,
        });
      } else {
        capture("sign_in_failed", {
          provider: "google",
          entry_point: "onboarding_welcome",
          attempt_id: attemptId,
          elapsed_ms: Date.now() - startedAt,
          error_code: "google_failed",
        });
        setSignInError(message);
        setSignInEntryPoint("onboarding_welcome");
        setShowSignIn(true);
      }
    } finally {
      setWelcomeAuthBusy(false);
    }
  }, [signInWithGoogle, welcomeAuthBusy, continueAfterAuth]);

  const startGame = useCallback(
    (
      game: FeedGame,
      source: "feed" | "replay" | "next" | "resume" | "challenge" | "online" | "daily" = "feed",
      challenge?: ActiveChallenge | null,
      match?: ActiveMatch | null,
    ) => {
      setGameResult(null);
      setRestoring(undefined);
      setResumable(null);
      setActiveChallenge(challenge ?? null);
      setActiveMatch(match ?? null);
      setActiveDaily(source === "daily");
      setPlaySeed(match?.seed ?? challenge?.seed ?? randomSeed());
      void sessionStore.clear().catch(() => {});
      capture("game_started", {
        game_id: game.key,
        game_type: game.engine ?? game.key,
        source,
        match_id: match?.id ?? null,
        challenge_id: challenge?.id ?? null,
        entry_point:
          source === "online"
            ? "compete"
            : source === "challenge"
              ? "challenge"
              : source === "daily"
                ? "daily"
                : source,
        ...gamePlayProps(),
      });
      setPlaying(game);
    },
    [],
  );

  const resumeGame = useCallback((session: GameSession) => {
    const def = session.definition;
    setResumable(null);
    setActiveChallenge(null);
    setActiveMatch(null);
    setActiveDaily(false);
    setPlaySeed(session.seed);
    setRestoring(session);
    capture("game_started", {
      game_id: session.gameKey,
      game_type: def.engine,
      source: "resume",
      ...gamePlayProps(),
    });
    setPlaying({
      type: "mini_game",
      key: session.gameKey,
      title: session.title ?? session.gameKey,
      blurb: "",
      engine: def.engine,
      variation: def.variation,
      config: { ...def },
    });
  }, []);

  const dismissResume = useCallback(() => {
    if (resumable) {
      capture("game_resume_dismissed", {
        game_id: resumable.gameKey,
        source: "resume_banner",
      });
    }
    setResumable(null);
    void sessionStore.clear().catch(() => {});
  }, [resumable]);

  const openWallet = useCallback((entryPoint: string, reason = "balance_check") => {
    capture("wallet_opened", {
      entry_point: entryPoint,
      reason,
      is_signed_in: isSignedIn,
    });
    setShowWallet(true);
  }, [isSignedIn]);

  const cancelGame = useCallback(() => {
    setPlaying(null);
    setPlaySeed(undefined);
    setActiveChallenge(null);
    setActiveMatch(null);
    setActiveDaily(false);
    setRestoring(undefined);
    setGameSubmitting(false);
  }, []);

  // A failed save never hides the result: the play stays in the persisted queue unless the server rejected it.
  const savePlay = useCallback(
    async (play: CompletedPlay): Promise<SaveOutcome> => {
      const { promptAccountCreation, ...outcome } = await submitAndDescribe(submitQueue, play, (e) =>
        isApiError(e) ? e.userMessage : undefined,
      );
      if (promptAccountCreation) setPromptSave(true);
      return outcome;
    },
    [setPromptSave],
  );

  const finishPlay = useCallback(
    async (
      game: FeedGame,
      play: CompletedPlay,
      challenge?: ActiveChallenge | null,
      match?: ActiveMatch | null,
    ) => {
      let tagged = play;
      if (challenge && !tagged.challengeId) tagged = { ...tagged, challengeId: challenge.id };
      if (match && !tagged.matchId) tagged = { ...tagged, matchId: match.id };
      setGameSubmitting(true);
      const outcome = await savePlay(tagged);
      await noteGameCompletedAnalytics({
        gameId: game.key || tagged.gameKey,
        score: tagged.score,
        durationSeconds: Math.round(tagged.durationMs / 1000),
      });
      // Seed duel meta from the live session so the result screen has PFPs even before poll.
      const seededMatch = outcome.match
        ? {
            ...outcome.match,
            opponentName: outcome.match.opponentName ?? match?.opponent?.displayName,
            opponentAvatarKey: outcome.match.opponentAvatarKey ?? match?.opponent?.avatarKey ?? null,
            myScore: outcome.match.myScore ?? tagged.score,
          }
        : match
          ? {
              id: match.id,
              status: "playing",
              myScore: tagged.score,
              theirScore: null as number | null,
              opponentName: match.opponent?.displayName,
              opponentAvatarKey: match.opponent?.avatarKey ?? null,
            }
          : undefined;
      const seededChallenge = outcome.challenge
        ? {
            ...outcome.challenge,
            opponentName: outcome.challenge.opponentName ?? challenge?.opponent?.displayName,
            opponentAvatarKey:
              outcome.challenge.opponentAvatarKey ?? challenge?.opponent?.avatarKey ?? null,
            myScore: outcome.challenge.myScore ?? tagged.score,
          }
        : challenge
          ? {
              id: challenge.id,
              status: "active",
              myScore: tagged.score,
              theirScore: null as number | null,
              opponentName: challenge.opponent?.displayName,
              opponentAvatarKey: challenge.opponent?.avatarKey ?? null,
            }
          : undefined;

      // Result screen before clearing submitting so inline Guess never flashes the feed.
      // HowTo lives on the play card (Instructions) — never block the score screen.
      setGameResult({
        ...outcome,
        game,
        play: tagged,
        match: seededMatch ?? outcome.match,
        challenge: seededChallenge ?? outcome.challenge,
      });
      setPlaying(null);
      setPlaySeed(undefined);
      setActiveChallenge(null);
      setActiveMatch(null);
      setActiveDaily(false);
      setRestoring(undefined);
      setGameSubmitting(false);
      if (tagged.daily) {
        setDailyRefreshNonce((n) => n + 1);
        capture("daily_score_saved", {
          game_id: game.key,
          save_state: outcome.saveState,
          daily_rank: outcome.dailyRank ?? null,
          score: tagged.score,
        });
        trackScreen("daily_result");
      }
      noteEarn(outcome.balance, outcome.coinsEarned ?? 0, "game", {
        gameId: game.key,
        playId: tagged.sessionId,
      });
    },
    [savePlay, noteEarn],
  );

  const submitGamePlay = useCallback(
    async (play: CompletedPlay) => {
      if (!playing) return;
      const tagged = activeDaily ? { ...play, daily: true } : play;
      await finishPlay(playing, tagged, activeChallenge, activeMatch);
    },
    [playing, activeChallenge, activeMatch, finishPlay, activeDaily],
  );

  const submitInlineGuess = useCallback(
    async (game: FeedGame, play: CompletedPlay) => {
      await finishPlay(game, play, null, null);
    },
    [finishPlay],
  );

  const retrySave = useCallback(async () => {
    if (!gameResult || retryingSave) return;
    const { sessionId } = gameResult.play;
    setRetryingSave(true);
    const outcome = await savePlay(gameResult.play);
    setGameResult((r) => {
      if (!r || r.play.sessionId !== sessionId) return r;
      return {
        ...r,
        ...outcome,
        // Keep the first successful "+N coins" badge if a replay returns 0.
        coinsEarned: outcome.coinsEarned || r.coinsEarned,
      };
    });
    noteEarn(outcome.balance, outcome.coinsEarned ?? 0, "game", {
      gameId: gameResult.game.key,
      playId: sessionId,
    });
    if (gameResult.play.daily && outcome.saveState === "saved") {
      setDailyRefreshNonce((n) => n + 1);
    }
    setRetryingSave(false);
  }, [gameResult, retryingSave, savePlay, noteEarn]);

  const goBackOnboarding = useCallback(() => {
    if (onboardingStep === "ready") return;
    if (onboardingStep === "interests") setOnboardingStep("profile");
    else if (onboardingStep === "profile") setOnboardingStep("signup");
    else if (onboardingStep === "signup") {
      setIntroPage(1);
      setOnboardingStep("intro");
    } else if (onboardingStep === "intro") {
      if (introPage > 0) setIntroPage(introPage - 1);
      else setOnboardingStep("language");
    }
  }, [onboardingStep, setOnboardingStep, introPage]);

  const finishOnboarding = useCallback(async () => {
    if (finishingOnboarding) return;
    setFinishingOnboarding(true);
    try {
      await completeOnboarding();
    } finally {
      setFinishingOnboarding(false);
    }
  }, [completeOnboarding, finishingOnboarding]);

  useEffect(() => {
    if (!onboardingDone && onboardingStep === "ready") void finishOnboarding();
  }, [onboardingDone, onboardingStep, finishOnboarding]);

  // Android system back — unwind overlays / onboarding; home from other tabs; confirm exit on Feed.
  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      if (showSignIn) {
        setSignInError("");
        setShowSignIn(false);
        return true;
      }
      if (!onboardingDone) {
        if (onboardingStep === "language") return false;
        goBackOnboarding();
        return true;
      }
      if (playing) {
        if (gameSubmitting) return true;
        // GameHost owns back while a game is on screen (pause menu / exit).
        return false;
      }
      if (gameResult) {
        setGameResult(null);
        return true;
      }
      if (showLeaderboard) {
        setShowLeaderboard(false);
        return true;
      }
      if (showNotif) {
        setShowNotif(false);
        return true;
      }
      if (needsInterests) {
        return true;
      }
      if (showInterests) {
        setShowInterests(false);
        return true;
      }
      if (showRecap) {
        setShowRecap(false);
        return true;
      }
      if (showRewards) {
        setShowRewards(false);
        return true;
      }
      if (showStreak) {
        setShowStreak(false);
        return true;
      }
      if (pledgeOpen) {
        setPledgeOpen(false);
        void markPledgeOffered();
        setPledgeHandled(true);
        return true;
      }
      if (launchOpen) {
        setLaunchOpen(false);
        clearStreakLaunch();
        return true;
      }
      if (showWallet) {
        setShowWallet(false);
        return true;
      }
      if (onlineSearchGame) {
        setOnlineSearchGame(null);
        return true;
      }
      // Other tabs → Feed (home).
      if (tab !== "feed") {
        setTab("feed");
        return true;
      }
      // Feed (home) → confirm before closing the app.
      Alert.alert(t("exitAppTitle"), t("exitAppBody"), [
        { text: t("cancel"), style: "cancel" },
        { text: t("exitAppConfirm"), style: "destructive", onPress: () => BackHandler.exitApp() },
      ]);
      return true;
    });
    return () => sub.remove();
  }, [
    showSignIn,
    onboardingDone,
    onboardingStep,
    goBackOnboarding,
    playing,
    gameSubmitting,
    gameResult,
    showLeaderboard,
    showNotif,
    needsInterests,
    showInterests,
    showRecap,
    showRewards,
    showStreak,
    pledgeOpen,
    launchOpen,
    clearStreakLaunch,
    showWallet,
    onlineSearchGame,
    tab,
    setTab,
    t,
  ]);

  useEffect(() => {
    if (!ready) {
      trackScreen("boot");
      return;
    }
    if (showSignIn) {
      trackScreen("sign_in");
      return;
    }
    if (!onboardingDone) {
      markOnboardingStart();
      trackScreen(`onboarding_${onboardingStep}`);
      return;
    }
    if (playing) {
      trackScreen("game");
      return;
    }
    if (gameResult) {
      trackScreen("game_result");
      return;
    }
    if (showLeaderboard) {
      trackScreen("leaderboard");
      return;
    }
    if (showNotif) {
      trackScreen("notifications");
      return;
    }
    if (needsInterests || showInterests) {
      trackScreen("edit_interests");
      return;
    }
    if (showRecap) {
      trackScreen("weekly_recap");
      return;
    }
    if (showRewards) {
      trackScreen("rewards");
      return;
    }
    if (showStreak) {
      trackScreen("streak");
      return;
    }
    if (showWallet) {
      trackScreen("wallet");
      return;
    }
    trackScreen(tab);
  }, [
    ready,
    showSignIn,
    onboardingDone,
    onboardingStep,
    playing,
    gameResult,
    showLeaderboard,
    showNotif,
    needsInterests,
    showInterests,
    showRecap,
    showRewards,
    showStreak,
    showWallet,
    tab,
  ]);

  if (!ready) {
    return (
      <BootLoading onRetry={() => void retryBoot()} />
    );
  }

  // Sign-in overlay can appear during onboarding or from the main app.
  if (showSignIn) {
    return (
      <SignInScreen
        initialError={signInError}
        entryPoint={signInEntryPoint}
        onClose={() => {
          setSignInError("");
          setShowSignIn(false);
        }}
        onSuccess={() => {
          setPromptSave(false);
          setSignInError("");
          void continueAfterAuth();
        }}
      />
    );
  }

  // Onboarding before feed boot errors — first-time users must not be trapped.
  if (!onboardingDone) {
    let screen: ReactNode;
    if (onboardingStep === "language") {
      screen = (
        <LanguageScreen
          onNext={() => {
            setIntroPage(0);
            setOnboardingStep("intro");
          }}
        />
      );
    } else if (onboardingStep === "intro") {
      screen = (
        <LazyIntroSlides
          page={introPage}
          onPageChange={setIntroPage}
          onBack={goBackOnboarding}
          onNext={() => setOnboardingStep("signup")}
        />
      );
    } else if (onboardingStep === "signup") {
      screen = (
        <WelcomeScreen
          onBack={goBackOnboarding}
          googleAvailable={googleAvailable}
          onGoogleSignIn={() => void welcomeGoogle()}
          busy={welcomeAuthBusy || checkingInterests}
          signedInAs={isSignedIn ? (user?.email ?? t("yourAccount")) : null}
          onContinueSignedIn={() => void continueAfterAuth()}
        />
      );
    } else if (onboardingStep === "profile") {
      screen = <ProfileSetupScreen onBack={goBackOnboarding} onNext={() => setOnboardingStep("interests")} />;
    } else if (onboardingStep === "interests") {
      screen = (
        <InterestsScreen
          onBack={goBackOnboarding}
          onDone={() => void finishOnboarding()}
        />
      );
    } else {
      screen = null;
    }
    return (
      <Animated.View key={onboardingStep} entering={FadeIn.duration(220)} style={styles.root}>
        {screen}
      </Animated.View>
    );
  }

  if (bootError) {
    return (
      <ErrorState
        title={t("couldntReachFeed")}
        message={bootError}
        onRetry={() => void retryBoot()}
      />
    );
  }

  if (playing) {
    const rival = activeMatch?.opponent ?? activeChallenge?.opponent;
    return (
      <View style={{ flex: 1 }} collapsable={false}>
        <GameHost
          card={playing}
          restore={restoring}
          seed={playSeed}
          sharedSeed={!!activeChallenge || !!activeMatch}
          duel={
            rival
              ? {
                  you: {
                    displayName: me?.displayName ?? "You",
                    avatarKey: me?.avatarKey ?? null,
                  },
                  opponent: rival,
                }
              : null
          }
          onComplete={(play) => void submitGamePlay(play)}
          onExit={cancelGame}
        />
        {gameSubmitting ? (
          <View style={styles.submitOverlay} pointerEvents="none" collapsable={false}>
            <ScreenLoading
              label={t("savingScore")}
              style={styles.submitLoader}
              labelStyle={styles.submitLabel}
            />
          </View>
        ) : null}
      </View>
    );
  }

  if (gameSubmitting) {
    return (
      <View style={{ flex: 1, backgroundColor: feedSpec.screen }}>
        <ScreenLoading label={t("savingScore")} />
      </View>
    );
  }

  if (gameResult?.play.daily) {
    const dailyTitle = localizeGame(gameResult.game, language).title;
    const dailyCategories = visibleCategories(DAILY_CATEGORIES);
    const dailyCategory =
      dailyCategories.find((c) => c.gameKeys.includes(gameResult.game.key)) ??
      visibleCategories(BATTLE_CATEGORIES).find(
        (c) => c.id !== "mixed" && c.gameKeys.includes(gameResult.game.key),
      ) ??
      dailyCategories[0] ??
      DAILY_CATEGORIES[0]!;
    const dismissDailyResult = (focus: DailyFocusRequest) => {
      setGameResult(null);
      setDailyFocusRequest(focus);
      setTab("daily");
      void refreshWallet();
      void maybeDay0Appointment();
    };
    const dailyIndex = dailyCategories.findIndex((c) => c.id === dailyCategory.id);
    const nextDailyCategory =
      dailyCategories[(Math.max(dailyIndex, 0) + 1) % Math.max(dailyCategories.length, 1)] ?? dailyCategory;
    return (
      <View style={{ flex: 1 }}>
        <DailyGameBoardScreen
          gameKey={gameResult.game.key}
          gameTitle={dailyTitle}
          category={dailyCategory}
          signedIn={isSignedIn}
          onSignIn={() => requestSignIn("daily_result")}
          resultMode
          refreshNonce={dailyRefreshNonce}
          pendingResult={{
            score: gameResult.score,
            durationMs: gameResult.play.durationMs,
            rank: gameResult.dailyRank,
          }}
          saveState={gameResult.saveState}
          saveMessage={gameResult.saveMessage}
          onRetrySave={() => void retrySave()}
          retryingSave={retryingSave}
          nextChallengeTitle={nextDailyCategory.label}
          onPlayNext={async (signal) => {
            const gameKey = pickDailyGameKeyForCategory(nextDailyCategory);
            if (!gameKey) return;
            const entry = await resolveDailyEntry(gameKey);
            if (signal.aborted) return;
            if (entry.kind === "play") {
              startGame(entry.game, "daily");
            } else {
              dismissDailyResult({
                kind: "board",
                nonce: Date.now(),
                gameKey,
                gameTitle: nextDailyCategory.label,
                categoryId: nextDailyCategory.id,
              });
            }
          }}
          onBack={() =>
            dismissDailyResult({
              kind: "board",
              nonce: Date.now(),
              gameKey: gameResult.game.key,
              gameTitle: dailyTitle,
              categoryId: dailyCategory.id,
            })
          }
          onBackHome={() => dismissDailyResult({ kind: "home", nonce: Date.now() })}
          onPlay={(game) => {
            setGameResult(null);
            startGame(game, "daily");
          }}
        />
      </View>
    );
  }

  if (gameResult) {
    const upNext = nextGame(
      items.filter((i): i is FeedGame => i.type === "mini_game"),
      gameResult.game.key,
    );
    return (
      <View style={{ flex: 1 }}>
        <PostGameResultScreen
          gameKey={gameResult.game.key}
          gameTitle={localizeGame(gameResult.game, language).title}
          score={gameResult.score}
          percentile={gameResult.percentile}
          shareTier={gameResult.shareTier}
          dailyRank={gameResult.dailyRank}
          correct={gameResult.play.correct}
          attempts={gameResult.play.attempts}
          rounds={gameResult.play.rounds}
          scoreBreakdown={gameResult.play.breakdown}
          coinsEarned={gameResult.coinsEarned}
          saveState={gameResult.saveState}
          saveMessage={gameResult.saveMessage}
          playId={gameResult.playId}
          playSeed={gameResult.play.seed}
          challengeSummary={gameResult.challenge}
          matchSummary={gameResult.match}
          onMatchUpdated={(match) => {
            setGameResult((r) => (r ? { ...r, match } : r));
          }}
          onRetrySave={() => void retrySave()}
          retryingSave={retryingSave}
          onPlayAgain={
            gameResult.match || gameResult.challenge
              ? undefined
              : () => startGame(gameResult.game, "replay")
          }
          onPlayOnline={
            gameResult.match || gameResult.challenge
              ? undefined
              : () => setOnlineSearchGame(gameResult.game)
          }
          onRematch={
            gameResult.match
              ? async () => {
                  capture("result_action_clicked", { action: "rematch" });
                  try {
                    const { rematch } = await import("./lib/matchmaking");
                    const m = await rematch(gameResult.match!.id);
                    capture("battle_rematch_result", {
                      previous_match_id: gameResult.match!.id,
                      match_id: m.id,
                      game_id: gameResult.game.key,
                      outcome: "success",
                    });
                    startGame(gameResult.game, "online", null, {
                      id: m.id,
                      seed: m.seed,
                      opponent: rivalFromMatch(m),
                    });
                  } catch {
                    capture("battle_rematch_result", {
                      previous_match_id: gameResult.match!.id,
                      game_id: gameResult.game.key,
                      outcome: "failed",
                    });
                  }
                }
              : undefined
          }
          onNextGame={
            gameResult.match || gameResult.challenge
              ? undefined
              : upNext
                ? () => startGame(upNext, "next")
                : undefined
          }
          onBackToFeed={() => {
            setGameResult(null);
            void refreshWallet();
            void maybeDay0Appointment();
          }}
          onSignIn={() => requestSignIn("game_result")}
          enableShare
        />
        <LazyMatchmakingSheet
          visible={!!onlineSearchGame}
          gameKey={onlineSearchGame?.key ?? gameResult.game.key}
          gameTitle={localizeGame(onlineSearchGame ?? gameResult.game, language).title}
          signedIn={isSignedIn}
          onNeedSignIn={() => requestSignIn("matchmaking")}
          onClose={() => setOnlineSearchGame(null)}
          onMatched={(match) => {
            const game = onlineSearchGame ?? gameResult.game;
            setOnlineSearchGame(null);
            setGameResult(null);
            startGame(game, "online", null, {
              id: match.id,
              seed: match.seed,
              opponent: rivalFromMatch(match),
            });
          }}
        />
      </View>
    );
  }

  if (showLeaderboard) {
    return (
      <LeaderboardScreen
        onBack={() => setShowLeaderboard(false)}
        onSignIn={() => {
          setShowLeaderboard(false);
          requestSignIn("leaderboard");
        }}
      />
    );
  }

  if (showNotif) {
    return (
      <NotificationsScreen
        onBack={() => setShowNotif(false)}
        onSignIn={() => {
          setShowNotif(false);
          requestSignIn("notifications");
        }}
      />
    );
  }

  if (needsInterests || showInterests) {
    return (
      <InterestsScreen
        mode="settings"
        required={needsInterests}
        onBack={needsInterests ? undefined : () => setShowInterests(false)}
        onDone={() => {
          setNeedsInterests(false);
          setShowInterests(false);
          void refreshFeed(true, { replace: true, interestsChanged: true });
        }}
      />
    );
  }

  if (showRecap) {
    return (
      <WeeklyRecapScreen
        onBack={() => setShowRecap(false)}
        onSignIn={() => {
          setShowRecap(false);
          requestSignIn("weekly_recap");
        }}
      />
    );
  }

  if (showRewards) {
    return <RewardsScreen onBack={() => setShowRewards(false)} />;
  }

  if (showStreak) {
    return (
      <StreakScreen
        onBack={() => setShowStreak(false)}
        onOpenRewards={() => setShowRewards(true)}
      />
    );
  }

  return (
    <View style={styles.root}>
      <View style={styles.body}>
        <View style={[styles.tabPane, tab !== "feed" && styles.hidden]}>
          <FeedScreen
            feedTopNonce={feedTopNonce}
            onPlayGame={startGame}
            onChallengeGame={(game, challenge) => startGame(game, "challenge", challenge)}
            onChallengeFriend={(friendId) => {
              setBattleFriendId(friendId);
              setTab("compete");
            }}
            onGuessComplete={(game, play) => void submitInlineGuess(game, play)}
            onOpenProfile={() => setTab("vault")}
            onOpenStreak={() => setShowStreak(true)}
            onOpenWallet={() => openWallet("feed")}
            onSignIn={isSupabaseConfigured() ? () => requestSignIn("feed") : undefined}
          />
        </View>
        <View style={[styles.tabPane, tab !== "compete" && styles.hidden]}>
          <BattleFlow
            active={tab === "compete"}
            signedIn={isSignedIn}
            onNeedSignIn={() => requestSignIn("compete")}
            onProfile={() => setTab("vault")}
            onOpenLeaderboard={() => setShowLeaderboard(true)}
            initialOpenFriends={openCompeteFriends}
            onConsumedOpenFriends={() => setOpenCompeteFriends(false)}
            initialFriendId={battleFriendId}
            onConsumedInitialFriend={() => setBattleFriendId(null)}
            onStartMatch={(game, match) => {
              startGame(game, "online", null, match);
            }}
            onStartChallenge={(game, challenge) => {
              startGame(game, "challenge", challenge);
            }}
          />
        </View>
        <View style={[styles.tabPane, tab !== "daily" && styles.hidden]}>
          <DailyCompeteFlow
            key={user?.id ?? "signed-out"}
            active={tab === "daily"}
            signedIn={isSignedIn}
            onSignIn={() => requestSignIn("daily")}
            onProfile={() => setTab("vault")}
            onPlayDaily={(game) => startGame(game, "daily")}
            refreshNonce={dailyRefreshNonce}
            focusRequest={dailyFocusRequest}
          />
        </View>
        <View style={[styles.tabPane, tab !== "vault" && styles.hidden]}>
          <SettingsScreen
            onOpenNotifications={() => setShowNotif(true)}
            onOpenInterests={() => setShowInterests(true)}
            onOpenRecap={() => setShowRecap(true)}
            onSignIn={() => requestSignIn("vault")}
            onOpenStreak={() => setShowStreak(true)}
            onOpenWallet={() => openWallet("vault")}
          />
        </View>
      </View>

      {resumable ? (
        <View style={[styles.banner, styles.resumeBanner]}>
          <Pressable style={{ flex: 1 }} onPress={() => resumeGame(resumable)} accessibilityRole="button">
            <Text style={[type.bodySm, { color: colors.paper }]}>
              Resume {resumable.title ?? "your game"}? Score {resumable.score}
            </Text>
          </Pressable>
          <CloseButton onPress={dismissResume} />
        </View>
      ) : null}
      {invite.notice ? (
        <View
          style={[
            styles.banner,
            styles.inviteBanner,
            { borderColor: invite.notice.kind === "error" ? colors.pink : colors.lime },
          ]}
        >
          <Pressable
            style={{ flex: 1 }}
            disabled={invite.notice.kind !== "signin"}
            onPress={() => requestSignIn("friend_invite")}
            accessibilityRole={invite.notice.kind === "signin" ? "button" : "alert"}
          >
            <Text style={[type.bodySm, { color: colors.paper }]}>{invite.notice.text}</Text>
          </Pressable>
          <CloseButton onPress={invite.dismiss} />
        </View>
      ) : null}
      {promptSave ? (
        <Pressable style={styles.banner} onPress={() => requestSignIn("save_progress")}>
          <Text style={[type.bodySm, { color: colors.paper }]}>
            Save your progress — tap to sign in.
          </Text>
        </Pressable>
      ) : null}

      <StreakPledgeModal
        visible={pledgeOpen}
        onClose={() => {
          setPledgeOpen(false);
          void markPledgeOffered();
          setPledgeHandled(true);
        }}
        onPledge={(days) => {
          void saveStreakPledge(days);
          setPledgeOpen(false);
          setPledgeHandled(true);
          capture("streak_pledge_taken", { challenge_days: days, streak_count: streak });
        }}
      />
      <StreakLaunchModal
        visible={launchOpen && !!streakLaunch}
        kind={streakLaunch?.kind ?? "continued"}
        streak={streakLaunch?.streak ?? streak}
        previous={streakLaunch?.previous ?? 0}
        week={launchWeek}
        freezeCost={wallet?.repairCost ?? 50}
        canBuyFreeze={Boolean(isSignedIn && wallet)}
        busy={freezeBusy}
        error={repairError}
        onPlay={() => {
          setLaunchOpen(false);
          clearStreakLaunch();
          setTab("feed");
        }}
        onProtect={() => {
          if (freezeBusy) return;
          if (!isSignedIn) {
            setRepairError(t("streakRepairSignIn"));
            return;
          }
          setFreezeBusy(true);
          setRepairError("");
          void repairStreak(freezeKey.current)
            .then(async (next) => {
              applyWallet(next);
              await markStreakRepaired();
              freezeKey.current = `freeze-${Date.now()}`;
              setLaunchOpen(false);
              clearStreakLaunch();
            })
            .catch((e) => {
              setRepairError(isApiError(e) ? e.userMessage : t("streakRepairFailed"));
            })
            .finally(() => setFreezeBusy(false));
        }}
        onClose={() => {
          setLaunchOpen(false);
          clearStreakLaunch();
        }}
      />
      <BottomNav
        active={tab}
        onChange={(next: TabKey) => {
          if (next === "feed" && tab === "feed") {
            setFeedTopNonce((n) => n + 1);
            return;
          }
          setTab(next);
        }}
      />
      <WalletSheet
        visible={showWallet}
        onClose={() => setShowWallet(false)}
        onSignIn={
          isSupabaseConfigured()
            ? () => {
                setShowWallet(false);
                requestSignIn("wallet");
              }
            : undefined
        }
      />
    </View>
  );
}

function GlobalCoinCredit() {
  const { coinCredit } = useApp();
  return <CoinToast credit={coinCredit} />;
}

export default function AppRoot() {
  return (
    <SafeAreaProvider>
      <View style={{ flex: 1 }}>
        <MainShell />
        <GlobalCoinCredit />
      </View>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: feedSpec.screen },
  body: { flex: 1 },
  tabPane: { flex: 1 },
  hidden: { display: "none" },
  center: { flex: 1, backgroundColor: feedSpec.screen, alignItems: "center", justifyContent: "center" },
  centerPad: { flex: 1, backgroundColor: feedSpec.screen, padding: 24, justifyContent: "center", gap: spacing.md },
  banner: {
    backgroundColor: colors.cardAlt,
    marginHorizontal: spacing.md,
    marginBottom: spacing.sm,
    padding: 12,
    borderRadius: 12,
    zIndex: 100,
  },
  resumeBanner: { flexDirection: "row", alignItems: "center", gap: spacing.sm, borderWidth: 1, borderColor: colors.lime },
  inviteBanner: { flexDirection: "row", alignItems: "center", gap: spacing.sm, borderWidth: 1 },
  submitOverlay: {
    position: "absolute",
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    backgroundColor: "transparent",
    alignItems: "center",
    justifyContent: "center",
    zIndex: 10,
    elevation: 10,
  },
  submitLoader: {
    flex: 0,
    padding: 0,
    backgroundColor: "transparent",
  },
  submitLabel: {
    color: colors.paper,
    fontWeight: "600",
  },
});
