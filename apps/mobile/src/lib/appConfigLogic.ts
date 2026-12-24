export type PlatformAppConfig = {
  package?: string | null;
  minVersionCode?: number | null;
  minVersion?: string | null;
  latestVersionCode?: number | null;
  latestVersion?: string | null;
  storeUrl?: string | null;
  message?: string | null;
};

export type AppConfig = {
  android: PlatformAppConfig;
  ios: PlatformAppConfig;
  disabledCategories?: string[];
};

export type ForceUpdateDecision = {
  required: boolean;
  storeUrl: string;
  message: string | null;
  minVersionCode: number;
  currentBuild: number;
};

export function compareSemver(a: string, b: string): number {
  const pa = a.split(".").map((p) => Number.parseInt(p, 10) || 0);
  const pb = b.split(".").map((p) => Number.parseInt(p, 10) || 0);
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i++) {
    const d = (pa[i] ?? 0) - (pb[i] ?? 0);
    if (d !== 0) return d < 0 ? -1 : 1;
  }
  return 0;
}

export function decideForceUpdateFor(
  config: AppConfig | null,
  opts: {
    platform: "android" | "ios" | string;
    build: number;
    version: string;
    fallbackStoreUrl: string;
  },
): ForceUpdateDecision {
  if (opts.platform === "ios") {
    const ios = config?.ios;
    const minVersion = ios?.minVersion?.trim() || "";
    const storeUrl = ios?.storeUrl?.trim() || "";
    const required = Boolean(minVersion && opts.version && storeUrl && compareSemver(opts.version, minVersion) < 0);
    return {
      required,
      storeUrl,
      message: ios?.message?.trim() || null,
      minVersionCode: 0,
      currentBuild: opts.build,
    };
  }

  const android = config?.android;
  const minCode = typeof android?.minVersionCode === "number" ? android.minVersionCode : 0;
  const storeUrl = android?.storeUrl?.trim() || opts.fallbackStoreUrl;
  const required = minCode > 0 && opts.build > 0 && opts.build < minCode;
  return {
    required,
    storeUrl,
    message: android?.message?.trim() || null,
    minVersionCode: minCode,
    currentBuild: opts.build,
  };
}

export function parseAppConfig(raw: unknown): AppConfig | null {
  if (!raw || typeof raw !== "object") return null;
  const o = raw as { android?: unknown; ios?: unknown };
  if (!o.android || typeof o.android !== "object") return null;
  return raw as AppConfig;
}
