import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { AppState as RNAppState } from "react-native";
import {
  api,
  clearGuestToken,
  CrowdSnapshot,
  FeedItem,
  FeedGame,
  FeedMoment,
  Friend,
  FriendRequest,
  getUserAccessToken,
  isApiError,
  loadToken,
  MeProfile,
  MomentEngagement,
  RespondResult,
} from "../api";
import { isPlayable } from "../game/discovery";
import {
  appendFeedPage,
  continueFeedRefresh,
  alignFeedPage,
  feedCaughtUp,
  insertCaughtUpBreak,
  prioritizeUnansweredFeed,
  updateCaughtUpBreak,
} from "../lib/feedPages";
import { getSeenMomentIds, rememberSeenMoment, withoutRepeatedMoments } from "../lib/feedSeen";
import { isUsableFeedCard, readFeedSnapshot, writeFeedSnapshot } from "../lib/feedCache";
import { dropExhaustedAhead, ensureFeedExhaustion, onFeedExhaustionChange, refreshFeedExhaustion } from "../game/platform/feedExhaustion";
import { filterFeedByAvailability } from "../lib/categoryAvailability";
import { ensureCategoryAvailability } from "../lib/categoryAvailabilityStore";
import { feedPageSize, feedPrefetchAhead } from "../lib/runtimeSettings";
import { filterFeedByInterests } from "../lib/feedInterests";
import type { CoinCredit, CoinCreditReason, WalletSnapshot } from "../lib/economy";
import {
  canQueueMomentVote,
  discardLocalResponse,
  getLocalResponses,
  saveLocalResponse,
  scoreLocalVote,
  withLocalAnswers,
} from "../lib/localResponses";
import { initPurchases } from "../lib/purchases";
import { clearProfileCache, writeProfile } from "../lib/profileCache";
import {
  clearOnboardingDone,
  getOnboardingStep,
  getStreak,
  getStreakDate,
  isOnboardingDone,
  recordDailyVisit,
  setOnboardingDone,
  setOnboardingStep as persistOnboardingStep,
  type OnboardingStep,
} from "../lib/storage";
import {
  capture,
  markOnboardingStart,
  onboardingDurationSeconds,
  trackAppOpenedAsync,
} from "../lib/analytics";
import { isStreakReminderEnabled, noteStreakForAnalytics } from "../lib/retentionStorage";
import { momentGameId } from "../screens/feed/momentAnswer";
import { localDateString, previousLocalDate } from "../lib/dailyStreak";
import { recordRepairedDay, recordStreakDay, rememberStreakLaunchState } from "../lib/streakCalendar";
import { scheduleStreakReminder } from "../lib/streakReminders";
import { claimStreak, fetchWallet } from "../lib/walletApi";
import { useAuth } from "./AuthContext";
import { useLanguage } from "./LanguageContext";
import { isCacheFresh } from "../lib/cache";
import type { TabKey } from "../components/BottomNav";

export type { OnboardingStep };

export type FriendRequests = { incoming: FriendRequest[]; outgoing: FriendRequest[] };

export type MySummary = { displayName: string; avatarKey: string | null };

export type RespondOutcome =
  | { ok: true; optionId: string; result: CrowdSnapshot | null }
  | { ok: false; message: string; queued?: boolean };

type AppState = {
  ready: boolean;
  bootError: string;
  onboardingDone: boolean;
  onboardingStep: OnboardingStep;
  tab: TabKey;
  items: FeedItem[];
  feedLoading: boolean;
  feedRefreshing: boolean;
  feedError: string;
  streak: number;
  promptSave: boolean;
  /** Refreshes after the visible card by default. Replace only after a deliberate scope change. */
  refreshFeed: (force?: boolean, opts?: { replace?: boolean; interestsChanged?: boolean }) => Promise<void>;
  loadMoreFeed: (viewerIndex?: number) => Promise<void>;
  markFeedMomentSeen: (momentId: string) => void;
  retryBoot: () => Promise<void>;
  completeOnboarding: () => Promise<void>;
  /** Re-open profile/interests (or signup) when setup is incomplete or sign-in is required. */
  resumeOnboarding: (step?: OnboardingStep) => Promise<void>;
  setOnboardingStep: (step: OnboardingStep) => void;
  setTab: (t: TabKey) => void;
  setPromptSave: (v: boolean) => void;
  respond: (momentId: string, optionId: string) => Promise<RespondOutcome>;
  jumpToMoment: (id: string) => void;
  feedIndex: number;
  setFeedIndex: (i: number) => void;
  friends: Friend[];
  friendsLoading: boolean;
  friendsError: string;
  refreshFriends: (force?: boolean) => Promise<void>;
  friendRequests: FriendRequests;
  friendRequestsLoading: boolean;
  friendRequestsError: string;
  refreshFriendRequests: (force?: boolean) => Promise<void>;
  friendAvatars: { displayName: string; avatarKey: string | null }[];
  /** Signed-in player's name and photo for the top bars. */
  me: MySummary | null;
  updateMe: (patch: Partial<MySummary>) => void;
  isFeedTabActive: boolean;
  /**
   * Bumped only when the feed list is replaced (language, sign-in, interest changes).
   * Inline games key preview seeds off this so swipe-away does not reshuffle questions.
   */
  feedRevision: number;
  /** Latest like / share / comment counts per moment; falls back to the feed payload. */
  engagementFor: (moment: FeedMoment) => MomentEngagement;
  engagementForGame: (game: FeedGame) => MomentEngagement;
  updateEngagement: (momentId: string, patch: Partial<MomentEngagement>) => void;
  wallet: WalletSnapshot | null;
  /** One-shot daily streak popup after today's visit is recorded. */
  streakLaunch: { kind: "continued" | "missed"; streak: number; previous: number } | null;
  clearStreakLaunch: () => void;
  /** Latest coin credit for toast / wallet pulse; null when idle. */
  coinCredit: CoinCredit | null;
  applyWallet: (next: WalletSnapshot, earned?: number, reason?: CoinCreditReason) => void;
  refreshWallet: () => Promise<void>;
  noteBalance: (balance: number) => void;
  /** Apply a server earn (game / poll / streak / purchase) to the on-screen balance and toast. */
  noteEarn: (
    balance: number | null | undefined,
    earned?: number,
    kind?: CoinCreditReason,
    meta?: { gameId?: string; itemId?: string; playId?: string },
  ) => void;
};

const EMPTY_ENGAGEMENT: MomentEngagement = { likes: 0, shares: 0, comments: 0, likedByMe: false };

const Ctx = createContext<AppState | null>(null);

/** Coming back sooner than this (share sheet, Google sign-in) keeps the feed where it was. */
const REOPEN_REFRESH_AFTER_MS = 30_000;

function feedPath(lang: string, cursor?: string | null) {
  const base = `/v1/feed?limit=${feedPageSize()}&lang=${encodeURIComponent(lang)}`;
  return cursor ? `${base}&cursor=${encodeURIComponent(cursor)}` : base;
}
/** Pages fetched in one go while the viewer is short of cards ahead (pages can add few once repeats are dropped). */
const MAX_PAGES_PER_LOAD = 4;
/** Failed page fetches retried with doubling backoff, so a viewer parked on the last card is not stranded. */
const MAX_FEED_RETRIES = 4;
const FEED_RETRY_MS = 1000;

type FeedPage = { items: FeedItem[]; cursor: string | null; caughtUp?: boolean };

const isShowable = (i: FeedItem) => i.type !== "mini_game" || isPlayable(i);

function patchMoment(items: FeedItem[], momentId: string, patch: Partial<FeedMoment>): FeedItem[] {
  return items.map((i) => (i.type === "moment" && i.id === momentId ? { ...i, ...patch } : i));
}

export function AppProvider({ children }: { children: React.ReactNode }) {
  const { language, ready: languageReady, t } = useLanguage();
  const languageRef = useRef(language);
  languageRef.current = language;
  const tRef = useRef(t);
  tRef.current = t;
  const { ready: authReady, isSignedIn, user } = useAuth();
  const ownerId = user?.id ?? null;
  const ownerRef = useRef(ownerId);
  ownerRef.current = ownerId;
  const [ready, setReady] = useState(false);
  const [bootError, setBootError] = useState("");
  const [onboardingDone, setOnboardingDoneState] = useState(false);
  const [onboardingStep, setOnboardingStepState] = useState<OnboardingStep>("language");
  const [tab, setTab] = useState<TabKey>("feed");
  const [items, setItems] = useState<FeedItem[]>([]);
  const itemsRef = useRef(items);
  itemsRef.current = items;
  const [feedLoading, setFeedLoading] = useState(false);
  const [feedRefreshing, setFeedRefreshing] = useState(false);
  const [feedError, setFeedError] = useState("");
  const [streak, setStreak] = useState(0);
  const [streakLaunch, setStreakLaunch] = useState<{
    kind: "continued" | "missed";
    streak: number;
    previous: number;
  } | null>(null);
  const [wallet, setWallet] = useState<WalletSnapshot | null>(null);
  const walletRef = useRef<WalletSnapshot | null>(null);
  walletRef.current = wallet;
  const [coinCredit, setCoinCredit] = useState<CoinCredit | null>(null);
  const creditSeq = useRef(0);
  /** Dedupe toasts / daily progress bumps when a game or poll submit is retried. */
  const creditedEarnKeys = useRef(new Set<string>());
  const [promptSave, setPromptSave] = useState(false);
  const [feedIndex, setFeedIndexState] = useState(0);
  const feedIndexRef = useRef(feedIndex);
  const setFeedIndex = useCallback((index: number) => {
    feedIndexRef.current = index;
    setFeedIndexState(index);
  }, []);
  /** Replace-only counter for stable inline-game seeds (not bumped on soft stitch / load-more). */
  const [feedRevision, setFeedRevision] = useState(0);
  const [engagement, setEngagement] = useState<Record<string, MomentEngagement>>({});
  const [friends, setFriends] = useState<Friend[]>([]);
  const [friendsLoading, setFriendsLoading] = useState(false);
  const [friendsError, setFriendsError] = useState("");
  const [friendRequests, setFriendRequests] = useState<FriendRequests>({ incoming: [], outgoing: [] });
  const [friendRequestsLoading, setFriendRequestsLoading] = useState(false);
  const [friendRequestsError, setFriendRequestsError] = useState("");
  const [me, setMe] = useState<MySummary | null>(null);

  const interestSlugsRef = useRef<Set<string>>(new Set());
  const feedInflight = useRef<{ ownerId: string; lang: string; replace: boolean; run: Promise<void> } | null>(null);
  const moreInflight = useRef<Promise<void> | null>(null);
  /** Bumped whenever the feed is replaced, so a page fetched for the old feed is dropped. */
  const feedGeneration = useRef(0);
  /** Bumped at the start of each feed fetch so a superseded response never paints. */
  const feedRequestId = useRef(0);
  /** Where the server resumes the feed; null once it has nothing more to show. */
  const feedCursor = useRef<string | null>(null);
  const friendsInflight = useRef<Promise<void> | null>(null);
  const friendRequestsInflight = useRef<Promise<void> | null>(null);
  const hasLoadedFeed = useRef(false);
  const lastFeedFetchedAt = useRef<number | null>(null);
  const bootedFeedOwner = useRef<string | null>(null);
  const friendsFetchedAt = useRef<number | null>(null);
  const friendRequestsFetchedAt = useRef<number | null>(null);
  const respondingRef = useRef<Set<string>>(new Set());
  const respondRef = useRef<(momentId: string, optionId: string) => Promise<RespondOutcome>>(async () => ({
    ok: false,
    message: "",
  }));

  const clearUserScopedState = useCallback(() => {
    setFriends([]);
    setFriendsError("");
    setFriendRequests({ incoming: [], outgoing: [] });
    setFriendRequestsError("");
    setMe(null);
    setWallet(null);
    creditedEarnKeys.current.clear();
    friendsFetchedAt.current = null;
    friendRequestsFetchedAt.current = null;
    clearProfileCache();
  }, []);

  const updateMe = useCallback((patch: Partial<MySummary>) => {
    setMe((current) => (current ? { ...current, ...patch } : current));
  }, []);

  const showCoinCredit = useCallback((amount: number, reason: CoinCreditReason) => {
    if (amount <= 0) return;
    creditSeq.current += 1;
    setCoinCredit({ amount, reason, id: creditSeq.current });
  }, []);

  const applyWallet = useCallback(
    (next: WalletSnapshot, earned = 0, reason: CoinCreditReason = "reward") => {
      const previous = walletRef.current?.balance;
      walletRef.current = next;
      setWallet(next);
      setStreak(next.streak);
      if (earned > 0) {
        showCoinCredit(earned, reason);
        capture("coin_earned", { amount: earned, reason, game_id: null });
      } else if (typeof previous === "number" && typeof next.balance === "number" && next.balance < previous) {
        // Hint, freeze, and streak-repair payments lower the balance. Show the deduction.
        creditSeq.current += 1;
        setCoinCredit({
          amount: previous - next.balance,
          reason: "spent",
          id: creditSeq.current,
          balance: next.balance,
        });
      }
    },
    [showCoinCredit],
  );

  const noteBalance = useCallback((balance: number) => {
    setWallet((current) => (current ? { ...current, balance } : current));
  }, []);

  const noteEarn = useCallback(
    (
      balance: number | null | undefined,
      earned = 0,
      kind?: CoinCreditReason,
      meta?: { gameId?: string; itemId?: string; playId?: string },
    ) => {
      const creditKey =
        earned > 0 && kind === "game" && meta?.playId
          ? `game:${meta.playId}`
          : earned > 0 && kind === "moment" && meta?.itemId
            ? `moment:${meta.itemId}`
            : null;
      const applyEarned = creditKey && creditedEarnKeys.current.has(creditKey) ? 0 : earned;
      if (creditKey && applyEarned > 0) creditedEarnKeys.current.add(creditKey);

      if (typeof balance === "number" || applyEarned > 0) {
        setWallet((current) => {
          if (!current) {
            if (typeof balance !== "number") return current;
            return {
              balance,
              streak: 0,
              bestStreak: 0,
              freezes: 0,
              freeHintsLeft: 0,
              freeHintsPerDay: 1,
              freezeCost: 40,
              todayReward: 0,
              streakClaimed: false,
              nextMilestone: null,
              gamesRewarded: kind === "game" && applyEarned > 0 ? 1 : 0,
              gamesRewardCap: 5,
              momentsRewarded: kind === "moment" && applyEarned > 0 ? 1 : 0,
              momentsRewardCap: 5,
              packs: [],
            };
          }
          const next = { ...current };
          if (typeof balance === "number") next.balance = balance;
          if (applyEarned > 0 && kind === "game") {
            next.gamesRewarded = Math.min(current.gamesRewardCap, current.gamesRewarded + 1);
          }
          if (applyEarned > 0 && kind === "moment") {
            next.momentsRewarded = Math.min(current.momentsRewardCap, current.momentsRewarded + 1);
          }
          return next;
        });
      }
      if (applyEarned > 0) {
        const reason = kind ?? "reward";
        showCoinCredit(applyEarned, reason);
        capture("coin_earned", {
          amount: applyEarned,
          reason,
          game_id: meta?.gameId ?? null,
          item_id: meta?.itemId ?? null,
        });
      }
    },
    [showCoinCredit],
  );

  const refreshWallet = useCallback(async () => {
    if (!isSignedIn) return;
    try {
      const next = await fetchWallet();
      setWallet(next);
      setStreak(next.streak);
    } catch {
      /* keep the last balance on screen */
    }
  }, [isSignedIn]);

  const syncEconomy = useCallback(async () => {
    if (!isSignedIn) return;
    try {
      const [profile, count, storedDate] = await Promise.all([
        api<MeProfile>("/v1/me"),
        getStreak(),
        getStreakDate(),
      ]);
      setMe({ displayName: profile.displayName, avatarKey: profile.avatarKey });
      void writeProfile(profile.id, profile);
      void initPurchases(profile.id);
      const next = await claimStreak({
        migrateCount: count > 0 ? count : undefined,
        migrateDate: storedDate ?? undefined,
      });
      const { broken, previous } = await noteStreakForAnalytics(next.streak);
      void recordStreakDay();
      if (next.freezeUsed) void recordRepairedDay(previousLocalDate(localDateString()));
      const launch = await rememberStreakLaunchState({
        kind: broken ? "missed" : "continued",
        streak: next.streak,
        previous,
      });
      setStreakLaunch({ kind: launch.kind, streak: launch.streak, previous: launch.previous });
      if (broken) {
        capture("streak_broken", { streak_count: 1, previous_streak: previous });
      }
      if ((next.coinsEarned ?? 0) > 0 || next.streakClaimed) {
        capture("streak_claimed", {
          streak_count: next.streak,
          coins_earned: next.coinsEarned ?? 0,
          already_claimed: Boolean(next.streakClaimed && !(next.coinsEarned ?? 0)),
        });
      }
      applyWallet(next, next.coinsEarned ?? 0, "streak");
      if (await isStreakReminderEnabled()) {
        void scheduleStreakReminder();
      }
    } catch {
      const nextStreak = await recordDailyVisit();
      const { broken, previous } = await noteStreakForAnalytics(nextStreak);
      void recordStreakDay();
      const launch = await rememberStreakLaunchState({
        kind: broken ? "missed" : "continued",
        streak: nextStreak,
        previous,
      });
      setStreakLaunch({ kind: launch.kind, streak: launch.streak, previous: launch.previous });
      if (broken) capture("streak_broken", { streak_count: 1, previous_streak: previous });
      setStreak(nextStreak);
    }
  }, [isSignedIn, applyWallet]);

  useEffect(() => {
    if (!coinCredit) return;
    const id = setTimeout(() => setCoinCredit(null), 2200);
    return () => clearTimeout(id);
  }, [coinCredit]);

  const loadMe = useCallback(async () => {
    try {
      const profile = await api<MeProfile>("/v1/me");
      setMe({ displayName: profile.displayName, avatarKey: profile.avatarKey });
      if (user?.id) void writeProfile(user.id, profile);
    } catch {
      /* the top bar falls back to initials */
    }
  }, [user?.id]);

  const refreshFriends = useCallback(async (force = false) => {
    if (!isSignedIn) {
      clearUserScopedState();
      return;
    }
    if (!force && isCacheFresh(friendsFetchedAt.current) && friends.length > 0) return;
    if (friendsInflight.current) return friendsInflight.current;

    const run = (async () => {
      setFriendsLoading(true);
      setFriendsError("");
      try {
        const res = await api<{ friends: Friend[] }>("/v1/friends");
        setFriends(res.friends);
        friendsFetchedAt.current = Date.now();
      } catch (e) {
        const message = isApiError(e) ? e.userMessage : e instanceof Error ? e.message : "Could not load friends";
        setFriendsError(message);
      } finally {
        setFriendsLoading(false);
      }
    })();

    friendsInflight.current = run;
    try {
      await run;
    } finally {
      if (friendsInflight.current === run) friendsInflight.current = null;
    }
  }, [isSignedIn, friends.length, clearUserScopedState]);

  const refreshFriendRequests = useCallback(async (force = false) => {
    if (!isSignedIn) {
      setFriendRequests({ incoming: [], outgoing: [] });
      setFriendRequestsError("");
      friendRequestsFetchedAt.current = null;
      return;
    }
    if (!force && isCacheFresh(friendRequestsFetchedAt.current)) return;
    if (friendRequestsInflight.current) return friendRequestsInflight.current;

    const run = (async () => {
      setFriendRequestsLoading(true);
      setFriendRequestsError("");
      try {
        const res = await api<FriendRequests>("/v1/friends/requests");
        setFriendRequests(res);
        friendRequestsFetchedAt.current = Date.now();
      } catch (e) {
        const message = isApiError(e) ? e.userMessage : e instanceof Error ? e.message : "Could not load requests";
        setFriendRequestsError(message);
      } finally {
        setFriendRequestsLoading(false);
      }
    })();

    friendRequestsInflight.current = run;
    try {
      await run;
    } finally {
      if (friendRequestsInflight.current === run) friendRequestsInflight.current = null;
    }
  }, [isSignedIn]);

  useEffect(() => {
    if (!authReady) return;
    if (isSignedIn) {
      void refreshFriends();
      void refreshFriendRequests();
      void loadMe();
    } else {
      clearUserScopedState();
    }
  }, [authReady, isSignedIn, refreshFriends, refreshFriendRequests, loadMe, clearUserScopedState]);

  const friendAvatars = useMemo(
    () => friends.map((f) => ({ displayName: f.displayName, avatarKey: f.avatarKey })),
    [friends],
  );

  useEffect(() => {
    if (!items.length) return;
    refreshFeedExhaustion(items);
  }, [items]);

  useEffect(() => {
    return onFeedExhaustionChange(() => {
      const next = dropExhaustedAhead(itemsRef.current, feedIndexRef.current);
      if (next === itemsRef.current) return;
      itemsRef.current = next;
      setItems(next);
    });
  }, []);

  const applyFeedPage = useCallback((page: FeedItem[], cursor: string | null, localAnswers: Record<string, string>, replace: boolean, caughtUp: boolean) => {
    const hydrated = prioritizeUnansweredFeed(withLocalAnswers(page, localAnswers));
    const hasMoreNew = !caughtUp;
    const next = replace
      ? insertCaughtUpBreak(hydrated, hasMoreNew)
      : continueFeedRefresh(itemsRef.current, hydrated, feedIndexRef.current, hasMoreNew);
    feedGeneration.current += 1;
    feedCursor.current = cursor;
    if (replace) {
      setFeedRevision((n) => n + 1);
      setFeedIndex(0);
      setEngagement({});
    }
    itemsRef.current = next;
    setItems(next);
    hasLoadedFeed.current = true;
  }, [setFeedIndex]);

  const syncLocalAnswers = useCallback((page: FeedItem[], localAnswers: Record<string, string>) => {
    for (const item of page) {
      if (item.type !== "moment" || item.myOptionId) continue;
      const optionId = localAnswers[item.id];
      if (optionId && item.options.some((option) => option.id === optionId)) void respondRef.current(item.id, optionId);
    }
  }, []);

  const refreshInterestSlugs = useCallback(async (requestId: number) => {
    const owner = ownerRef.current;
    if (!owner || !getUserAccessToken()) return;
    try {
      const mine = await api<{ categories: { slug?: string }[] }>("/v1/me/interests");
      if (ownerRef.current !== owner || requestId !== feedRequestId.current) return;
      interestSlugsRef.current = new Set(
        (mine.categories ?? []).map((c) => c.slug).filter((slug): slug is string => Boolean(slug)),
      );
    } catch {
      /* keep the last known picks if interests can't load */
    }
  }, []);

  const scopedFeedItems = useCallback((items: FeedItem[]) => {
    return filterFeedByAvailability(
      filterFeedByInterests(items.filter(isUsableFeedCard).filter(isShowable), interestSlugsRef.current),
    );
  }, []);

  const hydrateFeedFromCache = useCallback(async (): Promise<boolean> => {
    const lang = languageRef.current;
    const owner = ownerRef.current;
    if (!owner) return false;
    const requestId = feedRequestId.current;
    const [snap, localAnswers, seenIds] = await Promise.all([
      readFeedSnapshot(owner, lang),
      getLocalResponses(owner),
      getSeenMomentIds(owner),
      ensureCategoryAvailability(),
      refreshInterestSlugs(requestId),
    ]);
    if (requestId !== feedRequestId.current || ownerRef.current !== owner || languageRef.current !== lang) return false;
    if (!snap?.items.length) return false;
    const page = withoutRepeatedMoments(scopedFeedItems(snap.items), seenIds, localAnswers);
    // Ignore games-only cache (readFeedSnapshot already drops these; keep the guard local too).
    if (!page.length || !page.some((i) => i.type === "moment")) return false;
    await ensureFeedExhaustion(page);
    if (requestId !== feedRequestId.current || ownerRef.current !== owner || languageRef.current !== lang) return false;
    applyFeedPage(page, snap.cursor, localAnswers, true, Boolean(snap.caughtUp) || !snap.cursor);
    lastFeedFetchedAt.current = snap.savedAt;
    setFeedLoading(false);
    return true;
  }, [applyFeedPage, scopedFeedItems]);

  const loadFeed = useCallback(async ({ force = false, replace = false, interestsChanged = false } = {}) => {
    const requestedLang = languageRef.current;
    const owner = ownerRef.current;
    if (!owner || !getUserAccessToken()) return;
    const inflight = feedInflight.current;
    if (!interestsChanged && inflight?.ownerId === owner && inflight.lang === requestedLang && (!replace || inflight.replace)) {
      return inflight.run;
    }
    if (interestsChanged) {
      // Show the loading screen instead of the previous categories while the new feed loads.
      itemsRef.current = [];
      setItems([]);
      setFeedIndex(0);
      setFeedLoading(true);
    }
    if (!force && !replace && isCacheFresh(lastFeedFetchedAt.current)) return;

    const requestId = ++feedRequestId.current;
    const isCurrent = () =>
      requestId === feedRequestId.current && ownerRef.current === owner && languageRef.current === requestedLang;
    const run = (async () => {
      const hadCards = itemsRef.current.length > 0;
      setFeedLoading(!hadCards);
      setFeedRefreshing(hadCards);
      setFeedError("");

      try {
        const [feed, localAnswers, seenIds] = await Promise.all([
          api<FeedPage>(feedPath(requestedLang)),
          getLocalResponses(owner),
          getSeenMomentIds(owner),
          refreshInterestSlugs(requestId),
          ensureCategoryAvailability(),
        ]);
        if (!isCurrent()) return;
        if (!Array.isArray(feed?.items)) throw new Error(tRef.current("couldNotLoadFeed"));
        const cursor = typeof feed.cursor === "string" ? feed.cursor : null;
        const caughtUp = feedCaughtUp({ items: feed.items, cursor, caughtUp: feed.caughtUp });
        const page = withoutRepeatedMoments(scopedFeedItems(feed.items), seenIds, localAnswers);
        if (feed.items.length && !page.length && !caughtUp) throw new Error(tRef.current("couldNotLoadFeed"));
        // A games-only refresh means this viewer's new cards are finished. Keep the current
        // session cards and show the caught-up tick instead of treating the pool as a failure.
        if (hadCards && (!page.length ||
            (!replace && itemsRef.current.some((item) => item.type === "moment") && !page.some((item) => item.type === "moment")))) {
          if (caughtUp) {
            const list = updateCaughtUpBreak(itemsRef.current, feedIndexRef.current, false);
            if (list !== itemsRef.current) {
              itemsRef.current = list;
              setItems(list);
            }
          }
          return;
        }
        await ensureFeedExhaustion(page);
        if (!isCurrent()) return;
        applyFeedPage(page, cursor, localAnswers, replace || !hadCards, caughtUp);
        lastFeedFetchedAt.current = Date.now();
        syncLocalAnswers(page, localAnswers);
        // Persist the fresh first page with its own cursor, not the viewer's stitched list.
        void writeFeedSnapshot({ ownerId: owner, lang: requestedLang, items: page, cursor, caughtUp });
      } catch (e) {
        if (!isCurrent()) return;
        const message = isApiError(e) ? e.userMessage : e instanceof Error ? e.message : tRef.current("couldNotLoadFeed");
        setFeedError(message);
      } finally {
        if (isCurrent()) {
          setFeedLoading(false);
          setFeedRefreshing(false);
        }
      }
    })();

    feedInflight.current = { ownerId: owner, lang: requestedLang, replace, run };
    try {
      await run;
    } finally {
      if (feedInflight.current?.run === run) feedInflight.current = null;
    }
  }, [applyFeedPage, refreshInterestSlugs, scopedFeedItems, syncLocalAnswers]);

  const markFeedMomentSeen = useCallback((momentId: string) => {
    const owner = ownerRef.current;
    if (!owner || !momentId) return;
    void rememberSeenMoment(owner, momentId).catch(() => {});
  }, []);

  const refreshFeed = useCallback(
    async (force = false, opts?: { replace?: boolean; interestsChanged?: boolean }) => {
      await loadFeed({ force, replace: opts?.replace, interestsChanged: opts?.interestsChanged });
    },
    [loadFeed],
  );

  const resetFeed = useCallback(() => {
    feedRequestId.current += 1;
    feedGeneration.current += 1;
    feedInflight.current = null;
    moreInflight.current = null;
    feedCursor.current = null;
    lastFeedFetchedAt.current = null;
    hasLoadedFeed.current = false;
    setFeedError("");
    setFeedIndex(0);
    setItems([]);
    itemsRef.current = [];
    setEngagement({});
    setFeedRefreshing(false);
    setFeedLoading(Boolean(ownerRef.current));
  }, [setFeedIndex]);

  const restoreFeed = useCallback(async () => {
    const requestId = feedRequestId.current;
    const owner = ownerRef.current;
    const lang = languageRef.current;
    await hydrateFeedFromCache().catch(() => false);
    if (requestId === feedRequestId.current && ownerRef.current === owner && languageRef.current === lang) {
      void loadFeed();
    }
  }, [hydrateFeedFromCache, loadFeed]);

  const loadMoreFeed = useCallback(async (viewerIndex?: number) => {
    const owner = ownerRef.current;
    if (!owner || !hasLoadedFeed.current || feedInflight.current || moreInflight.current) return;
    const lang = languageRef.current;
    const generation = feedGeneration.current;
    const isCurrent = () => generation === feedGeneration.current && ownerRef.current === owner && languageRef.current === lang;
    const run = (async () => {
      const shortOfCards = () =>
        itemsRef.current.length - 1 - Math.max(feedIndexRef.current, viewerIndex ?? 0) <= feedPrefetchAhead();
      let pages = 0;
      let failures = 0;
      while (feedCursor.current && pages < MAX_PAGES_PER_LOAD && shortOfCards()) {
        try {
          const previousCursor = feedCursor.current;
          const [feed, localAnswers, seenIds] = await Promise.all([
            api<FeedPage>(feedPath(lang, previousCursor)),
            getLocalResponses(owner),
            getSeenMomentIds(owner),
          ]);
          if (!isCurrent()) return;
          if (!Array.isArray(feed?.items)) throw new Error(tRef.current("couldNotLoadFeed"));
          pages += 1;
          failures = 0;
          feedCursor.current = typeof feed.cursor === "string" && feed.cursor !== previousCursor ? feed.cursor : null;
          const caughtUp = feedCaughtUp({ items: feed.items, cursor: feedCursor.current, caughtUp: feed.caughtUp });
          const current = itemsRef.current;
          const page = alignFeedPage(
            current,
            withoutRepeatedMoments(withLocalAnswers(scopedFeedItems(feed.items), localAnswers), seenIds, localAnswers),
          );
          const appended = appendFeedPage(current, page);
          const list = updateCaughtUpBreak(appended, feedIndexRef.current, !caughtUp);
          if (list !== current) {
            itemsRef.current = list;
            setItems(list);
          }
        } catch {
          if (!isCurrent()) return;
          if (++failures > MAX_FEED_RETRIES) return;
          await new Promise((resolve) => setTimeout(resolve, FEED_RETRY_MS * 2 ** (failures - 1)));
          if (!isCurrent()) return;
        }
      }
    })();
    moreInflight.current = run;
    try {
      await run;
    } finally {
      if (moreInflight.current === run) moreInflight.current = null;
    }
  }, [scopedFeedItems]);

  const boot = useCallback(async () => {
    setBootError("");
    try {
      await loadToken();
      clearGuestToken();
      const done = await isOnboardingDone();
      setOnboardingDoneState(done);
      if (!done) {
        setOnboardingStepState(await getOnboardingStep());
      }
      bootedFeedOwner.current = ownerRef.current;
      if (done && ownerRef.current && getUserAccessToken()) {
        setFeedLoading(true);
        await restoreFeed();
      }
      setReady(true);
    } catch (e) {
      const message = isApiError(e) ? e.userMessage : e instanceof Error ? e.message : tRef.current("couldNotStart");
      setBootError(message);
      setReady(true);
    }
  }, [restoreFeed]);

  useEffect(() => {
    if (!authReady || !languageReady) return;
    void boot();
  }, [authReady, languageReady, boot]);

  useEffect(() => {
    if (!ready || !authReady || bootedFeedOwner.current === ownerId) return;
    bootedFeedOwner.current = ownerId;
    interestSlugsRef.current = new Set();
    resetFeed();
    if (ownerId && onboardingDone) void restoreFeed();
  }, [authReady, onboardingDone, ownerId, ready, resetFeed, restoreFeed]);

  useEffect(() => {
    if (!ready || !authReady) return;
    if (isSignedIn) void syncEconomy();
    else {
      setWallet(null);
      creditedEarnKeys.current.clear();
      void recordDailyVisit().then(async (nextStreak) => {
        setStreak(nextStreak);
        const { broken, previous } = await noteStreakForAnalytics(nextStreak);
        void recordStreakDay();
        const launch = await rememberStreakLaunchState({
          kind: broken ? "missed" : "continued",
          streak: nextStreak,
          previous,
        });
        setStreakLaunch({ kind: launch.kind, streak: launch.streak, previous: launch.previous });
      });
    }
  }, [ready, authReady, isSignedIn, syncEconomy]);

  useEffect(() => {
    if (!ready) return;
    void trackAppOpenedAsync("cold", user?.id ?? null);
    if (!onboardingDone) markOnboardingStart();
  }, [ready, user?.id, onboardingDone]);

  const seenLang = useRef<string | null>(null);
  useEffect(() => {
    if (!ready || !languageReady) return;
    if (seenLang.current === null) {
      seenLang.current = language;
      return;
    }
    if (seenLang.current === language) return;
    seenLang.current = language;
    resetFeed();
    if (ownerId && onboardingDone) void restoreFeed();
  }, [language, ready, languageReady, onboardingDone, ownerId, resetFeed, restoreFeed]);

  // Warm reopen — track even during onboarding so early drop-offs are visible.
  // Feed refresh only runs after onboarding so we don't thrash boot.
  useEffect(() => {
    if (!ready) return;
    let backgroundedAt: number | null = null;
    const sub = RNAppState.addEventListener("change", (s) => {
      if (s === "background") {
        backgroundedAt = Date.now();
        return;
      }
      if (s !== "active" || backgroundedAt === null) return;
      void trackAppOpenedAsync("warm", user?.id ?? null);
      if (!onboardingDone) {
        backgroundedAt = null;
        return;
      }
      if (isSignedIn) void syncEconomy();
      else {
        void recordDailyVisit().then(async (nextStreak) => {
          setStreak(nextStreak);
          const { broken, previous } = await noteStreakForAnalytics(nextStreak);
          void recordStreakDay();
          const launch = await rememberStreakLaunchState({
            kind: broken ? "missed" : "continued",
            streak: nextStreak,
            previous,
          });
          setStreakLaunch({ kind: launch.kind, streak: launch.streak, previous: launch.previous });
        });
      }
      const away = Date.now() - backgroundedAt;
      backgroundedAt = null;
      if (away < REOPEN_REFRESH_AFTER_MS) return;
      void refreshFeed();
    });
    return () => sub.remove();
  }, [ready, onboardingDone, refreshFeed, isSignedIn, syncEconomy, user?.id]);

  const retryBoot = useCallback(async () => {
    setReady(false);
    setBootError("");
    await boot();
  }, [boot]);

  const setOnboardingStep = useCallback((step: OnboardingStep) => {
    setOnboardingStepState(step);
    void persistOnboardingStep(step);
  }, []);

  const completeOnboarding = useCallback(async () => {
    capture("onboarding_completed", {
      duration_seconds: onboardingDurationSeconds(),
      language,
    });
    await setOnboardingDone();
    setOnboardingDoneState(true);
    setOnboardingStepState("language");
    setBootError("");
    await refreshFeed(true, { replace: true });
  }, [refreshFeed, language]);

  const resumeOnboarding = useCallback(async (step: OnboardingStep = "profile") => {
    await clearOnboardingDone();
    await persistOnboardingStep(step);
    setOnboardingDoneState(false);
    setOnboardingStepState(step);
  }, []);

  const respond = useCallback(
    async (momentId: string, optionId: string): Promise<RespondOutcome> => {
      const owner = ownerRef.current;
      if (!owner || !getUserAccessToken()) return { ok: false, message: tRef.current("couldNotSubmit") };
      const responseKey = `${owner}:${momentId}`;
      if (respondingRef.current.has(responseKey)) {
        return { ok: false, message: tRef.current("alreadySubmitting") };
      }
      respondingRef.current.add(responseKey);

      const current = itemsRef.current.find(
        (i): i is FeedMoment => i.type === "moment" && i.id === momentId,
      );
      const isScoredQuiz =
        current?.scoringMode === "correct_option" ||
        Boolean(current?.tags?.some((t) => t.slug === "quiz" || t.slug === "trivia"));
      // Polls paint instantly. Quizzes wait for correctOptionId so UI can jump to correct/wrong.
      if (current && !current.myOptionId && !isScoredQuiz) {
        setItems((prev) => patchMoment(prev, momentId, scoreLocalVote(current, optionId)));
      } else if (current && current.myOptionId && current.myOptionId !== optionId) {
        setItems((prev) => patchMoment(prev, momentId, { myOptionId: optionId }));
      }
      try {
        const res = await api<RespondResult>(`/v1/moments/${momentId}/responses`, {
          method: "POST",
          headers: { "Idempotency-Key": `${momentId}-${optionId}` },
          body: JSON.stringify({ optionId }),
        });
        if (ownerRef.current !== owner) return { ok: false, message: tRef.current("couldNotSubmit") };
        if (typeof res?.optionId !== "string" || !res.optionId) throw new Error(tRef.current("couldNotSubmit"));
        void saveLocalResponse(owner, momentId, res.optionId).catch(() => {});
        void rememberSeenMoment(owner, momentId).catch(() => {});
        setPromptSave(Boolean(res.promptAccountCreation));
        noteEarn(res.balance, res.coinsEarned ?? 0, "moment", {
          itemId: momentId,
          gameId: current ? momentGameId(current) : "moment",
        });
        setItems((prev) =>
          patchMoment(prev, momentId, {
            myOptionId: res.optionId,
            result: res.result ?? undefined,
          }),
        );
        return { ok: true, optionId: res.optionId, result: res.result ?? null };
      } catch (e) {
        const message = isApiError(e) ? e.userMessage : tRef.current("couldNotSubmit");
        const queued = canQueueMomentVote(isApiError(e) ? e.status : undefined);
        if (queued) {
          void saveLocalResponse(owner, momentId, optionId).catch(() => {});
          if (ownerRef.current === owner && current && !current.myOptionId && isScoredQuiz) {
            setItems((prev) => patchMoment(prev, momentId, scoreLocalVote(current, optionId)));
          }
        } else {
          void discardLocalResponse(owner, momentId, optionId).catch(() => {});
          if (ownerRef.current === owner && current) {
            setItems((prev) => patchMoment(prev, momentId, {
              myOptionId: current.myOptionId === optionId ? null : current.myOptionId,
              result: current.result,
            }));
          }
        }
        return { ok: false, message, queued };
      } finally {
        respondingRef.current.delete(responseKey);
      }
    },
    [noteEarn],
  );
  respondRef.current = respond;

  const engagementFor = useCallback(
    (m: FeedMoment) => engagement[m.id] ?? m.engagement ?? EMPTY_ENGAGEMENT,
    [engagement],
  );

  const engagementForGame = useCallback(
    (g: FeedGame) => engagement[g.key] ?? g.engagement ?? EMPTY_ENGAGEMENT,
    [engagement],
  );

  const updateEngagement = useCallback(
    (momentId: string, patch: Partial<MomentEngagement>) => {
      setEngagement((prev) => {
        const fromFeed = items.find(
          (i) => (i.type === "moment" && i.id === momentId) || (i.type === "mini_game" && i.key === momentId),
        );
        const base =
          prev[momentId] ??
          (fromFeed && fromFeed.type !== "feed_break" ? fromFeed.engagement : undefined) ??
          EMPTY_ENGAGEMENT;
        return { ...prev, [momentId]: { ...base, ...patch } };
      });
    },
    [items],
  );

  const jumpToMoment = useCallback(
    (id: string) => {
      const idx = items.findIndex((i) => i.type === "moment" && i.id === id);
      if (idx >= 0) {
        setFeedIndex(idx);
        setTab("feed");
      }
    },
    [items, setFeedIndex],
  );

  const value = useMemo(
    () => ({
      ready,
      bootError,
      onboardingDone,
      onboardingStep,
      tab,
      items,
      feedLoading,
      feedRefreshing,
      feedError,
      streak,
      promptSave,
      refreshFeed,
      loadMoreFeed,
      markFeedMomentSeen,
      retryBoot,
      completeOnboarding,
      resumeOnboarding,
      setOnboardingStep,
      setTab,
      setPromptSave,
      respond,
      jumpToMoment,
      feedIndex,
      setFeedIndex,
      friends,
      friendsLoading,
      friendsError,
      refreshFriends,
      friendRequests,
      friendRequestsLoading,
      friendRequestsError,
      refreshFriendRequests,
      friendAvatars,
      me,
      updateMe,
      isFeedTabActive: tab === "feed",
      feedRevision,
      engagementFor,
      engagementForGame,
      updateEngagement,
      wallet,
      streakLaunch,
      clearStreakLaunch: () => setStreakLaunch(null),
      coinCredit,
      applyWallet,
      refreshWallet,
      noteBalance,
      noteEarn,
    }),
    [
      ready,
      bootError,
      onboardingDone,
      onboardingStep,
      tab,
      items,
      feedLoading,
      feedRefreshing,
      feedError,
      streak,
      promptSave,
      refreshFeed,
      loadMoreFeed,
      markFeedMomentSeen,
      retryBoot,
      completeOnboarding,
      resumeOnboarding,
      setOnboardingStep,
      respond,
      jumpToMoment,
      feedIndex,
      setFeedIndex,
      friends,
      friendsLoading,
      friendsError,
      refreshFriends,
      friendRequests,
      friendRequestsLoading,
      friendRequestsError,
      refreshFriendRequests,
      friendAvatars,
      me,
      updateMe,
      feedRevision,
      engagementFor,
      engagementForGame,
      updateEngagement,
      wallet,
      streakLaunch,
      coinCredit,
      applyWallet,
      refreshWallet,
      noteBalance,
      noteEarn,
    ],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp outside provider");
  return v;
}

export function isMoment(item: FeedItem): item is FeedMoment {
  return item.type === "moment";
}
