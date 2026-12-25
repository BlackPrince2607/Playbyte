export type MixSlot = "quiz" | "game" | "poll";

export type RuntimeFlags = {
  feedEnabled: boolean;
  gamesEnabled: boolean;
  dailyFeaturedEnabled: boolean;
  maintenanceMode: boolean;
  matchmakingEnabled: boolean;
};

export type RuntimeFeedSettings = {
  pageSize: number;
  maxPageSize: number;
  mixCycle: MixSlot[];
  prefetchAhead: number;
  repeatGap: number;
  freshHours: number;
  cacheMaxItems: number;
  cacheMaxAgeHours: number;
};

const DEFAULT_FLAGS: RuntimeFlags = {
  feedEnabled: true,
  gamesEnabled: true,
  dailyFeaturedEnabled: false,
  maintenanceMode: false,
  matchmakingEnabled: true,
};

const DEFAULT_FEED: RuntimeFeedSettings = {
  pageSize: 20,
  maxPageSize: 20,
  mixCycle: ["quiz", "game", "poll"],
  prefetchAhead: 8,
  repeatGap: 20,
  freshHours: 24,
  cacheMaxItems: 40,
  cacheMaxAgeHours: 4,
};

let flags: RuntimeFlags = { ...DEFAULT_FLAGS };
let feed: RuntimeFeedSettings = { ...DEFAULT_FEED, mixCycle: [...DEFAULT_FEED.mixCycle] };
let disabledGames = new Set<string>();
let defaultDifficulty: "easy" | "normal" | "hard" = "normal";
let difficultyByGame: Record<string, "easy" | "normal" | "hard"> = {};

const DIFFICULTY_START = { easy: 0.2, normal: 0.4, hard: 0.7 } as const;

function asDifficulty(value: unknown, fallback: "easy" | "normal" | "hard"): "easy" | "normal" | "hard" {
  return value === "easy" || value === "normal" || value === "hard" ? value : fallback;
}

function asBool(value: unknown, fallback: boolean): boolean {
  return typeof value === "boolean" ? value : fallback;
}

function asInt(value: unknown, fallback: number, min: number, max: number): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return fallback;
  const n = Math.trunc(value);
  if (n < min || n > max) return fallback;
  return n;
}

function parseMixCycle(value: unknown): MixSlot[] {
  if (!Array.isArray(value) || value.length !== 3) return [...DEFAULT_FEED.mixCycle];
  const slots = value.filter((item): item is MixSlot => item === "quiz" || item === "game" || item === "poll");
  if (slots.length !== 3 || new Set(slots).size !== 3) return [...DEFAULT_FEED.mixCycle];
  return slots;
}

/** Apply additive /v1/app-config fields. Missing fields keep the current safe defaults. */
export function applyPublicRuntimeConfig(raw: unknown): void {
  if (!raw || typeof raw !== "object") return;
  const body = raw as {
    flags?: unknown;
    feed?: unknown;
    disabledGames?: unknown;
  };
  if (body.flags && typeof body.flags === "object") {
    const next = body.flags as Partial<RuntimeFlags>;
    flags = {
      feedEnabled: asBool(next.feedEnabled, flags.feedEnabled),
      gamesEnabled: asBool(next.gamesEnabled, flags.gamesEnabled),
      dailyFeaturedEnabled: asBool(next.dailyFeaturedEnabled, flags.dailyFeaturedEnabled),
      maintenanceMode: asBool(next.maintenanceMode, flags.maintenanceMode),
      matchmakingEnabled: asBool(next.matchmakingEnabled, flags.matchmakingEnabled),
    };
  }
  if (body.feed && typeof body.feed === "object") {
    const next = body.feed as Partial<RuntimeFeedSettings>;
    feed = {
      pageSize: asInt(next.pageSize, DEFAULT_FEED.pageSize, 1, 20),
      maxPageSize: asInt(next.maxPageSize, DEFAULT_FEED.maxPageSize, 1, 20),
      mixCycle: parseMixCycle(next.mixCycle),
      prefetchAhead: asInt(next.prefetchAhead, DEFAULT_FEED.prefetchAhead, 1, 20),
      repeatGap: asInt(next.repeatGap, DEFAULT_FEED.repeatGap, 1, 100),
      freshHours: asInt(next.freshHours, DEFAULT_FEED.freshHours, 1, 168),
      cacheMaxItems: asInt(next.cacheMaxItems, DEFAULT_FEED.cacheMaxItems, 5, 80),
      cacheMaxAgeHours: asInt(next.cacheMaxAgeHours, DEFAULT_FEED.cacheMaxAgeHours, 1, 48),
    };
  }
  if (Array.isArray(body.disabledGames)) {
    disabledGames = new Set(body.disabledGames.filter((key): key is string => typeof key === "string" && key.trim().length > 0));
  }
  const games = (raw as { games?: unknown }).games;
  if (games && typeof games === "object") {
    const next = games as { defaultDifficulty?: unknown; difficultyByGame?: unknown };
    defaultDifficulty = asDifficulty(next.defaultDifficulty, defaultDifficulty);
    if (next.difficultyByGame && typeof next.difficultyByGame === "object") {
      const mapped: Record<string, "easy" | "normal" | "hard"> = {};
      for (const [key, value] of Object.entries(next.difficultyByGame as Record<string, unknown>)) {
        if (key.trim()) mapped[key] = asDifficulty(value, defaultDifficulty);
      }
      difficultyByGame = mapped;
    }
  }
}

export function resetRuntimeSettings(): void {
  flags = { ...DEFAULT_FLAGS };
  feed = { ...DEFAULT_FEED, mixCycle: [...DEFAULT_FEED.mixCycle] };
  disabledGames = new Set();
  defaultDifficulty = "normal";
  difficultyByGame = {};
}

export function gameDifficulty(key: string): "easy" | "normal" | "hard" {
  return difficultyByGame[key] ?? defaultDifficulty;
}

export function applyRuntimeDifficulty(key: string, config: Record<string, unknown>): Record<string, unknown> {
  const label = gameDifficulty(key);
  const current = config.difficulty && typeof config.difficulty === "object" ? { ...(config.difficulty as Record<string, unknown>) } : {};
  return { ...config, difficulty: { ...current, start: DIFFICULTY_START[label] }, runtimeDifficulty: label };
}

export function runtimeFlags(): RuntimeFlags {
  return flags;
}

export function feedEnabled(): boolean {
  return flags.feedEnabled && !flags.maintenanceMode;
}

export function gamesEnabled(): boolean {
  return flags.gamesEnabled && !flags.maintenanceMode;
}

export function dailyFeaturedEnabled(): boolean {
  return flags.dailyFeaturedEnabled && gamesEnabled();
}

export function matchmakingEnabled(): boolean {
  return flags.matchmakingEnabled && !flags.maintenanceMode;
}

export function gameRemotelyDisabled(key: string): boolean {
  return !gamesEnabled() || disabledGames.has(key);
}

export function feedPageSize(): number {
  return Math.min(feed.pageSize, feed.maxPageSize);
}

export function feedPrefetchAhead(): number {
  return feed.prefetchAhead;
}

export function feedRepeatGap(): number {
  return feed.repeatGap;
}

export function feedFreshMs(): number {
  return feed.freshHours * 3600_000;
}

export function feedCacheMaxItems(): number {
  return feed.cacheMaxItems;
}

export function feedCacheMaxAgeMs(): number {
  return feed.cacheMaxAgeHours * 3600_000;
}

export function feedMixCycle(): MixSlot[] {
  return [...feed.mixCycle];
}
