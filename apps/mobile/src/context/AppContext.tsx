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
  FEED_PREFETCH_AHEAD,
  alignFeedPage,
  prioritizeUnansweredFeed,
} from "../lib/feedPages";
import { readFeedSnapshot, writeFeedSnapshot } from "../lib/feedCache";
import type { CoinCredit, CoinCreditReason, WalletSnapshot } from "../lib/economy";
import {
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
  | { ok: true; result: CrowdSnapshot | null }
  | { ok: false; message: string };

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
  /** Soft-continues by default so a content refresh stitches new cards onto the end. Pass `replace` to jump to a fresh first page. */
  refreshFeed: (force?: boolean, opts?: { replace?: boolean }) => Promise<void>;
  loadMoreFeed: (viewerIndex?: number) => Promise<void>;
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
   * Bumped only when the feed list is replaced (pull-to-refresh, language, sign-in).
   * Inline games key preview seeds off this so swipe-away does not reshuffle questions.
   */
  feedRevision: number;
  /** Latest like / share / comment counts per moment; falls back to the feed payload. */
  engagementFor: (moment: FeedMoment) => MomentEngagement;
  engagementForGame: (game: FeedGame) => MomentEngagement;
  updateEngagement: (momentId: string, patch: Partial<MomentEngagement>) => void;
  wallet: WalletSnapshot | null;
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
  const base = `/v1/feed?limit=20&lang=${encodeURIComponent(lang)}`;
  return cursor ? `${base}&cursor=${encodeURIComponent(cursor)}` : base;
}
/** Pages fetched in one go while the viewer is short of cards ahead (pages can add few once repeats are dropped). */
const MAX_PAGES_PER_LOAD = 4;
/** Failed page fetches retried with doubling backoff, so a viewer parked on the last card is not stranded. */
const MAX_FEED_RETRIES = 4;
const FEED_RETRY_MS = 1000;

type FeedPage = { items: FeedItem[]; cursor: string | null };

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
  const [wallet, setWallet] = useState<WalletSnapshot | null>(null);
  const [coinCredit, setCoinCredit] = useState<CoinCredit | null>(null);
  const creditSeq = useRef(0);
  /** Dedupe toasts / daily progress bumps when a game or poll submit is retried. */
  const creditedEarnKeys = useRef(new Set<string>());
  const [promptSave, setPromptSave] = useState(false);
  const [feedIndex, setFeedIndex] = useState(0);
  const feedIndexRef = useRef(feedIndex);
  feedIndexRef.current = feedIndex;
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

  const feedInflight = useRef<Promise<void> | null>(null);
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
  const friendsFetchedAt = useRef<number | null>(null);
  const friendRequestsFetchedAt = useRef<number | null>(null);
  const wasSignedIn = useRef<boolean | null>(null);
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
      setWallet(next);
      setStreak(next.streak);
      if (earned > 0) {
        showCoinCredit(earned, reason);
        capture("coin_earned", { amount: earned, reason, game_id: null });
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
              freeHintsPerDay: 3,
              freezeCost: 40,
              todayReward: 0,
              streakClaimed: false,
              nextMilestone: null,
              gamesRewarded: kind === "game" && applyEarned > 0 ? 1 : 0,
              gamesRewardCap: 8,
              momentsRewarded: kind === "moment" && applyEarned > 0 ? 1 : 0,
              momentsRewardCap: 10,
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

  const applyFeedPage = useCallback((page: FeedItem[], cursor: string | null, localAnswers: Record<string, string>) => {
    feedGeneration.current += 1;
    feedCursor.current = cursor;
    setFeedRevision((n) => n + 1);
    // Local answers can mark cards played before the server page does — sink those to the tail.
    const hydrated = prioritizeUnansweredFeed(withLocalAnswers(page, localAnswers));
    setItems(hydrated);
    itemsRef.current = hydrated;
    setEngagement({});
    hasLoadedFeed.current = true;
    for (const item of page) {
      if (item.type !== "moment" || item.myOptionId) continue;
      const optionId = localAnswers[item.id];
      if (optionId) void respondRef.current(item.id, optionId);
    }
  }, []);

  const stitchFeedPage = useCallback((page: FeedItem[], cursor: string | null, localAnswers: Record<string, string>) => {
    const wasGamesOnly = !itemsRef.current.some((i) => i.type === "moment");
    const hydrated = alignFeedPage(wasGamesOnly ? [] : itemsRef.current, withLocalAnswers(page, localAnswers));
    const continued = continueFeedRefresh(itemsRef.current, hydrated);
    if (!continued) return false;
    feedGeneration.current += 1;
    feedCursor.current = cursor;
    // Games-only recovery replaces visible cards — reshuffle inline seeds with the new list.
    if (wasGamesOnly && continued.some((i) => i.type === "moment")) {
      setFeedRevision((n) => n + 1);
      setFeedIndex(0);
    }
    setItems(continued);
    itemsRef.current = continued;
    hasLoadedFeed.current = true;
    for (const item of page) {
      if (item.type !== "moment" || item.myOptionId) continue;
      const optionId = localAnswers[item.id];
      if (optionId) void respondRef.current(item.id, optionId);
    }
    return true;
  }, []);

  const hydrateFeedFromCache = useCallback(async (forLang?: string): Promise<boolean> => {
    const lang = forLang ?? languageRef.current;
    const [snap, localAnswers] = await Promise.all([
      readFeedSnapshot(lang),
      getLocalResponses(),
    ]);
    if (languageRef.current !== lang) return false;
    if (!snap?.items.length) return false;
    const page = snap.items.filter(isShowable);
    // Ignore games-only cache (readFeedSnapshot already drops these; keep the guard local too).
    if (!page.length || !page.some((i) => i.type === "moment")) return false;
    applyFeedPage(page, snap.cursor, localAnswers);
    setFeedLoading(false);
    return true;
  }, [applyFeedPage]);

  const loadFeed = useCallback(async (opts?: { force?: boolean; refreshing?: boolean; replace?: boolean }) => {
    const force = opts?.force ?? false;
    const refreshing = opts?.refreshing ?? false;
    const replace = opts?.replace ?? false;

    if (feedInflight.current && !force) return feedInflight.current;

    const requestId = ++feedRequestId.current;
    const requestedLang = languageRef.current;

    const run = (async () => {
      if (refreshing) setFeedRefreshing(true);
      else if (!hasLoadedFeed.current) setFeedLoading(true);
      setFeedError("");

      try {
        const [feed, localAnswers] = await Promise.all([
          api<FeedPage>(feedPath(requestedLang)),
          getLocalResponses(),
        ]);
        if (requestId !== feedRequestId.current || languageRef.current !== requestedLang) return;
        const page = feed.items.filter(isShowable);
        const soft = !replace && hasLoadedFeed.current && itemsRef.current.length > 0;
        if (soft && stitchFeedPage(page, feed.cursor, localAnswers)) {
          void writeFeedSnapshot({
            lang: requestedLang,
            items: itemsRef.current,
            cursor: feed.cursor,
          });
        } else if (soft) {
          // Keep the in-progress feed when the server briefly has no moments.
          void writeFeedSnapshot({
            lang: requestedLang,
            items: itemsRef.current,
            cursor: feedCursor.current,
          });
        } else {
          applyFeedPage(page, feed.cursor, localAnswers);
          void writeFeedSnapshot({
            lang: requestedLang,
            items: itemsRef.current,
            cursor: feed.cursor,
          });
        }
      } catch (e) {
        if (requestId !== feedRequestId.current || languageRef.current !== requestedLang) return;
        const message = isApiError(e) ? e.userMessage : e instanceof Error ? e.message : tRef.current("couldNotLoadFeed");
        setFeedError(message);
        throw e;
      } finally {
        if (requestId === feedRequestId.current) {
          setFeedLoading(false);
          setFeedRefreshing(false);
        }
      }
    })();

    feedInflight.current = run;
    try {
      await run;
    } finally {
      if (feedInflight.current === run) feedInflight.current = null;
    }
  }, [applyFeedPage, stitchFeedPage]);

  const refreshFeed = useCallback(
    async (force = false, opts?: { replace?: boolean }) => {
      await loadFeed({ force, refreshing: hasLoadedFeed.current, replace: opts?.replace });
    },
    [loadFeed],
  );

  /** Drop mismatched-language cards, show loading, then hydrate cache + network for the new lang. */
  const reloadFeedForLanguage = useCallback(async () => {
    const lang = languageRef.current;
    feedRequestId.current += 1;
    feedGeneration.current += 1;
    feedCursor.current = null;
    hasLoadedFeed.current = false;
    setFeedError("");
    setFeedIndex(0);
    setItems([]);
    itemsRef.current = [];
    setFeedLoading(true);

    const cached = await hydrateFeedFromCache(lang).catch(() => false);
    if (languageRef.current !== lang) return;
    try {
      await loadFeed({ force: true, refreshing: cached, replace: true });
      setFeedIndex(0);
    } catch {
      /* feedError set inside loadFeed when this request is still current */
    }
  }, [hydrateFeedFromCache, loadFeed]);

  const loadMoreFeed = useCallback(async (viewerIndex?: number) => {
    if (!hasLoadedFeed.current || feedInflight.current || moreInflight.current) return;
    const generation = feedGeneration.current;
    const run = (async () => {
      let list = itemsRef.current;
      const shortOfCards = () =>
        list.length - 1 - Math.max(feedIndexRef.current, viewerIndex ?? 0) <= FEED_PREFETCH_AHEAD;
      let pages = 0;
      let failures = 0;
      while (feedCursor.current && pages < MAX_PAGES_PER_LOAD && shortOfCards()) {
        try {
          const feed = await api<FeedPage>(feedPath(languageRef.current, feedCursor.current));
          if (generation !== feedGeneration.current) return;
          pages += 1;
          failures = 0;
          feedCursor.current = feed.cursor;
          const localAnswers = await getLocalResponses();
          const page = alignFeedPage(list, withLocalAnswers(feed.items.filter(isShowable), localAnswers));
          list = appendFeedPage(list, page);
          setItems((prev) => appendFeedPage(prev, page));
          void writeFeedSnapshot({
            lang: languageRef.current,
            items: list,
            cursor: feedCursor.current,
          });
        } catch {
          if (++failures > MAX_FEED_RETRIES) return;
          await new Promise((resolve) => setTimeout(resolve, FEED_RETRY_MS * 2 ** (failures - 1)));
          if (generation !== feedGeneration.current) return;
        }
      }
    })();
    moreInflight.current = run;
    try {
      await run;
    } finally {
      moreInflight.current = null;
    }
  }, []);

  useEffect(() => {
    if (!authReady) return;
    if (wasSignedIn.current === null) {
      wasSignedIn.current = isSignedIn;
      return;
    }
    if (wasSignedIn.current === isSignedIn) return;
    wasSignedIn.current = isSignedIn;
    if (isSignedIn) {
      void refreshFriends(true);
      void refreshFriendRequests(true);
      void refreshFeed(true, { replace: true });
    } else {
      clearUserScopedState();
    }
  }, [authReady, isSignedIn, refreshFriends, refreshFriendRequests, clearUserScopedState, refreshFeed]);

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
      // Feed needs a signed-in session; onboarding can render without it.
      if (!getUserAccessToken()) {
        setReady(true);
        return;
      }
      // Show last feed instantly (unplayed first via applyFeedPage). Replace once the
      // network page arrives — soft-stitch buried fresh trivia/games behind a poll-heavy
      // cache and only surfaced them after ~6–7 scrolls.
      const cached = await hydrateFeedFromCache().catch(() => false);
      if (cached) {
        setReady(true);
        void loadFeed({ refreshing: true, replace: true }).catch(() => {});
        return;
      }
      try {
        await loadFeed();
      } catch {
        /* feedError set inside loadFeed */
      }
      setReady(true);
    } catch (e) {
      const message = isApiError(e) ? e.userMessage : e instanceof Error ? e.message : tRef.current("couldNotStart");
      setBootError(message);
      setReady(true);
    }
  }, [loadFeed, hydrateFeedFromCache]);

  useEffect(() => {
    if (!authReady || !languageReady) return;
    void boot();
  }, [authReady, languageReady, boot]);

  useEffect(() => {
    if (!ready || !authReady) return;
    if (isSignedIn) void syncEconomy();
    else {
      setWallet(null);
      creditedEarnKeys.current.clear();
      void recordDailyVisit().then(setStreak);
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
    void reloadFeedForLanguage();
  }, [language, ready, languageReady, reloadFeedForLanguage]);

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
      else void recordDailyVisit().then(setStreak);
      const away = Date.now() - backgroundedAt;
      backgroundedAt = null;
      if (away < REOPEN_REFRESH_AFTER_MS) return;
      // At the top, replace so trivia/games are not stuck behind a stale poll run.
      // Mid-feed soft-continues so the viewer keeps their place.
      void refreshFeed(true, { replace: feedIndexRef.current <= 0 });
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
    try {
      await refreshFeed(true, { replace: true });
    } catch {
      // feedError already set — main app can retry; do not leave onboarding incomplete
    }
  }, [refreshFeed, language]);

  const resumeOnboarding = useCallback(async (step: OnboardingStep = "profile") => {
    await clearOnboardingDone();
    await persistOnboardingStep(step);
    setOnboardingDoneState(false);
    setOnboardingStepState(step);
  }, []);

  const respond = useCallback(
    async (momentId: string, optionId: string): Promise<RespondOutcome> => {
      if (respondingRef.current.has(momentId)) {
        return { ok: false, message: tRef.current("alreadySubmitting") };
      }
      respondingRef.current.add(momentId);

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
      void saveLocalResponse(momentId, optionId).catch(() => {});

      try {
        const res = await api<RespondResult>(`/v1/moments/${momentId}/responses`, {
          method: "POST",
          headers: { "Idempotency-Key": `${momentId}-${optionId}` },
          body: JSON.stringify({ optionId }),
        });
        setPromptSave(Boolean(res.promptAccountCreation));
        noteEarn(res.balance, res.coinsEarned ?? 0, "moment", { itemId: momentId });
        setItems((prev) =>
          patchMoment(prev, momentId, {
            myOptionId: res.optionId,
            result: res.result ?? undefined,
          }),
        );
        return { ok: true, result: res.result };
      } catch (e) {
        const message = isApiError(e) ? e.userMessage : e instanceof Error ? e.message : tRef.current("couldNotSubmit");
        // Keep the local pick + scored result so the card stays answered offline.
        if (current && !current.myOptionId && isScoredQuiz) {
          setItems((prev) => patchMoment(prev, momentId, scoreLocalVote(current, optionId)));
        }
        return { ok: false, message };
      } finally {
        respondingRef.current.delete(momentId);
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
        const fromFeed = items.find((i) => (i.type === "moment" ? i.id === momentId : i.key === momentId));
        const base = prev[momentId] ?? fromFeed?.engagement ?? EMPTY_ENGAGEMENT;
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
    [items],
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
      retryBoot,
      completeOnboarding,
      resumeOnboarding,
      setOnboardingStep,
      respond,
      jumpToMoment,
      feedIndex,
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
