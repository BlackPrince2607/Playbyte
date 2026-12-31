import * as Application from "expo-application";
import { assertMobileEnv, getApiBaseUrl } from "./lib/env";
import { localDateString } from "./lib/dailyStreak";
import { setStoredGuestToken } from "./lib/storage";

assertMobileEnv();

const API_TIMEOUT_MS = 30_000;

let userAccessToken = "";

type ErrorBody = { code?: string; message?: string; requestId?: string };

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;

  constructor(status: number, code: string, message: string, requestId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }

  get userMessage(): string {
    return friendlyMessage(this.status, this.code, this.message);
  }
}

function friendlyMessage(status: number, code: string, backendMessage: string): string {
  if (status === 401) return "Your session expired. Sign in again.";
  if (status === 402) {
    if (code === "insufficient_coins") return "Not enough coins.";
    return backendMessage || "That purchase could not be verified.";
  }
  if (status === 403) return "You don't have permission to do that.";
  if (status === 404) {
    if (code === "user_not_found") return backendMessage || "No player has that ID.";
    return "That content is no longer available.";
  }
  if (status === 409) {
    if (code === "moment_closed") return "This moment is closed.";
    return backendMessage || "That action isn't available right now.";
  }
  if (status === 422) return backendMessage || "Check your input and try again.";
  if (status === 429) return "Too many requests — wait a moment and try again.";
  if (status >= 500) return "Something went wrong on our side. Try again shortly.";
  return backendMessage || `Request failed (${status}).`;
}

function parseErrorBody(data: unknown): ErrorBody {
  if (data && typeof data === "object") return data as ErrorBody;
  return {};
}

let unauthorizedHandler: (() => Promise<boolean>) | null = null;

export function setUnauthorizedHandler(handler: (() => Promise<boolean>) | null) {
  unauthorizedHandler = handler;
}

export function setUserAccessToken(value: string | null) {
  userAccessToken = value ?? "";
}

export function getUserAccessToken() {
  return userAccessToken || null;
}

export function clearGuestToken() {
  void setStoredGuestToken("");
}

/** Clears any legacy guest token from older builds. Sign-in is required for API auth. */
export async function loadToken() {
  clearGuestToken();
  return "";
}

async function authorizationHeader(): Promise<string | undefined> {
  if (userAccessToken) return `Bearer ${userAccessToken}`;
  return undefined;
}

async function fetchWithTimeout(url: string, init: RequestInit): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), API_TIMEOUT_MS);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (e) {
    if (e instanceof Error && e.name === "AbortError") {
      throw new ApiError(0, "timeout", "Request timed out. Check your connection and try again.");
    }
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

async function fetchApi<T>(path: string, init: RequestInit, authRetries: number): Promise<T> {
  // FormData needs fetch to set its own multipart boundary header.
  const headers: Record<string, string> = {
    ...(init.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
    "X-Local-Date": localDateString(),
    ...(Application.nativeApplicationVersion
      ? { "X-App-Version": Application.nativeApplicationVersion }
      : {}),
    ...(Application.nativeBuildVersion ? { "X-App-Build": Application.nativeBuildVersion } : {}),
    // This build shows image credits, so the API may send images whose licence requires one.
    "X-Image-Credits": "1",
    ...(init.headers as Record<string, string>),
  };
  const auth = await authorizationHeader();
  if (auth) headers.Authorization = auth;

  const res = await fetchWithTimeout(`${getApiBaseUrl()}${path}`, { ...init, headers });
  const data = await res.json().catch(() => ({}));
  const body = parseErrorBody(data);

  // Allow one refresh recovery before surfacing the 401.
  if (res.status === 401 && authRetries < 1 && unauthorizedHandler) {
    const recovered = await unauthorizedHandler();
    if (recovered) return fetchApi(path, init, authRetries + 1);
  }

  if (!res.ok) {
    throw new ApiError(
      res.status,
      body.code ?? "request_failed",
      body.message ?? `HTTP ${res.status}`,
      body.requestId,
    );
  }
  return data as T;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  return fetchApi(path, init, 0);
}

export type CrowdSnapshot = {
  totalResponses: number;
  optionCounts: Record<string, number>;
  joinedLastMinute?: number;
  volumeState?: string;
  correctOptionId?: string | null;
};

export type ContentTag = { slug: string; name: string };

export type MomentImageMeta = {
  subject?: string;
  alt?: string;
  credit?: string;
  license?: string;
  licenseUrl?: string;
  sourceUrl?: string;
  provider?: string;
  width?: number;
  height?: number;
  aspectRatio?: number;
  fit?: "cover" | "contain";
  focusY?: number;
  /** Share of the width filled by the centred photo; the rest is blurred backdrop. */
  contentWidth?: number;
};

export type FeedMomentOption = {
  id: string;
  label: string | null;
  imageUrl?: string | null;
  image?: MomentImageMeta | null;
  sortOrder: number;
};

export type FeedMoment = {
  type: "moment";
  id: string;
  cardType: string;
  prompt: string;
  promptImageUrl?: string | null;
  promptImage?: MomentImageMeta | null;
  imageStatus?: "attached" | "fallback" | "not-eligible" | "missing" | null;
  imageRequired?: boolean;
  contentFormat?: string | null;
  promptVideoUrl?: string | null;
  scoringMode?: string;
  tags?: ContentTag[];
  category: { slug: string; name: string } | null;
  status?: string;
  startsAt?: string | null;
  endsAt?: string | null;
  feedTier?: "fresh" | "backlog" | "seen" | "played" | null;
  options: FeedMomentOption[];
  myOptionId: string | null;
  result: CrowdSnapshot | null;
  friends?: { displayName: string; avatarKey: string | null; optionId: string }[];
  engagement?: MomentEngagement;
};

export type FeedBreak = {
  type: "feed_break";
  id: "caught-up";
};

export type MomentEngagement = { likes: number; shares: number; comments: number; likedByMe: boolean };

export type MomentComment = {
  id: string;
  body: string;
  createdAt: string | null;
  author: { userId: string; displayName: string; avatarKey: string | null };
  mine: boolean;
};

export type CommentsPage = { comments: MomentComment[]; nextCursor: string | null; total: number };

export type FeedGame = {
  type: "mini_game";
  key: string;
  title: string;
  blurb: string;
  config?: Record<string, unknown>;
  engine?: string;
  variation?: string;
  engagement?: MomentEngagement;
  /** Content genre, independent of the mini_game delivery format. */
  genre?: string;
  deliveryFormat?: "mini_game";
  /** Stable identity of this game card. */
  contentId?: string;
  /** False when the server's history check excludes this card for the viewer. */
  eligible?: boolean;
};

export type FeedItem = FeedMoment | FeedGame | FeedBreak;

export type RespondResult = {
  responseId: string;
  optionId: string;
  created: boolean;
  promptAccountCreation: boolean;
  result: CrowdSnapshot | null;
  coinsEarned?: number;
  balance?: number | null;
};

export function formatCount(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

export function isApiError(err: unknown): err is ApiError {
  return err instanceof ApiError;
}

export type Friend = {
  userId: string;
  displayName: string;
  avatarKey: string | null;
  status: string;
};

export type FriendRequest = {
  id: string;
  userId: string;
  displayName: string;
  avatarKey: string | null;
};

export type ChallengeStatus = "pending" | "active" | "completed" | "declined" | "expired";

export type ChallengePlayer = {
  userId: string;
  displayName: string;
  avatarKey: string | null;
};

export type Challenge = {
  id: string;
  status: ChallengeStatus;
  gameKey: string;
  gameTitle: string;
  gameBlurb?: string;
  engine?: string;
  variation?: string;
  config?: Record<string, unknown>;
  seed: string;
  createdAt: string | null;
  expiresAt: string | null;
  challenger: ChallengePlayer;
  opponent: ChallengePlayer;
  challengerScore: number | null;
  opponentScore: number | null;
  momentId: string | null;
  role?: "challenger" | "opponent";
  myScore?: number | null;
  theirScore?: number | null;
  iHavePlayed?: boolean;
  theyHavePlayed?: boolean;
};

export type ChallengeCreated = {
  id: string;
  status: ChallengeStatus;
  seed: string;
  createdAt: string | null;
  expiresAt: string | null;
};

export type MatchStatus = "ready" | "playing" | "completed" | "cancelled" | "forfeit" | "expired";
export type MatchmakingTicketStatus = "searching" | "matched" | "cancelled" | "expired";

export type MatchPlayer = {
  userId: string;
  displayName: string;
  avatarKey: string | null;
};

export type OnlineMatch = {
  id: string;
  status: MatchStatus;
  gameKey: string;
  gameTitle: string;
  /** Present on newer APIs — lets clients launch without a feed-cache hit. */
  gameBlurb?: string;
  engine?: string;
  variation?: string;
  config?: Record<string, unknown>;
  seed: string;
  foundAt: string | null;
  readyAt: string | null;
  playDeadlineAt: string | null;
  completedAt: string | null;
  countdownSeconds: number;
  playerA: MatchPlayer;
  playerB: MatchPlayer;
  scoreA: number | null;
  scoreB: number | null;
  rematchOfId: string | null;
  role?: "a" | "b";
  opponent?: MatchPlayer;
  myScore?: number | null;
  theirScore?: number | null;
  iHavePlayed?: boolean;
  theyHavePlayed?: boolean;
};

export type MatchmakingTicket = {
  id: string;
  status: MatchmakingTicketStatus;
  gameKey: string | null;
  category?: string | null;
  createdAt: string | null;
  expiresAt: string | null;
  matchId: string | null;
  code: string | null;
  match?: OnlineMatch;
};

export type MeProfile = {
  id: string;
  displayName: string;
  bio: string | null;
  avatarKey: string | null;
  defaultVisibility: "public" | "friends" | "private";
  ageVerified: boolean;
};

export type LeaderboardScope = "friends" | "global";
export type LeaderboardPeriod = "week" | "all";
export type DailyShareTier = "top1" | "top5" | "top10";

export type LeaderboardEntry = {
  rank: number | null;
  userId: string;
  displayName: string;
  avatarKey: string | null;
  points: number;
  isYou: boolean;
  hidden?: boolean;
};

export type Leaderboard = {
  scope: LeaderboardScope;
  period: LeaderboardPeriod;
  pointsPerAction: number;
  entries: LeaderboardEntry[];
  you: LeaderboardEntry | null;
};

export type DailyLeaderboardEntry = {
  rank: number | null;
  userId: string;
  displayName: string;
  avatarKey: string | null;
  score: number;
  durationMs?: number;
  isYou: boolean;
  hidden?: boolean;
  shareTier?: DailyShareTier | null;
};

export type DailyLeaderboard = {
  gameKey: string;
  period: "day";
  resetsAt: string;
  rankBy: string;
  scoreDirection: string;
  played: boolean;
  locked: boolean;
  totalPlayers: number;
  entries: DailyLeaderboardEntry[];
  you: DailyLeaderboardEntry | null;
};

export type DailyGameStatus = {
  played: boolean;
  locked: boolean;
  rank: number | null;
  score: number | null;
  players?: number;
  shareTier?: DailyShareTier | null;
};

export type DailyLeaderboardSummary = {
  resetsAt: string;
  games: Record<string, DailyGameStatus>;
};

export type NotificationPreferences = {
  liveNow: boolean;
  trending: boolean;
  friendActivity: boolean;
};

export type WeeklyRecap = {
  periodStart: string;
  periodEnd: string;
  momentsJoined: number;
  gamesPlayed: number;
  majorityMatchPercent: number;
  activeDays: number;
  uniquePeopleAlongside: number;
  badges: string[];
};

export type ShareCardResponse = {
  assetUrl: string;
  deepLink: string;
};

export function shareErrorMessage(err: unknown): string {
  if (isApiError(err)) {
    if (err.status === 403) {
      if (err.code === "forbidden" && /play/i.test(err.message)) {
        return "Share is available after your score is saved.";
      }
      return "Answer this moment first to share your card.";
    }
    return err.userMessage;
  }
  if (err instanceof Error) {
    const lower = err.message.toLowerCase();
    if (lower.includes("only local file") || lower.includes("expected scheme")) {
      return "Could not prepare the share image. Try again.";
    }
    return err.message;
  }
  return "Could not create share card.";
}

export function isShareCancelled(err: unknown): boolean {
  if (err && typeof err === "object" && "code" in err) {
    const code = String((err as { code?: string }).code).toUpperCase();
    if (code.includes("CANCEL") || code.includes("DISMISS")) return true;
  }
  if (!(err instanceof Error)) return false;
  const m = err.message.toLowerCase();
  return m.includes("cancel") || m.includes("dismiss") || m.includes("did not share");
}
