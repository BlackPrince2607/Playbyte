import { AppState } from "react-native";
import { Directory, File, Paths } from "expo-file-system";
import { packAllowed } from "../../lib/categoryAvailability";
import { getApiBaseUrl } from "../../lib/env";
import type { GameDefinition } from "../core/definition";
import { CachedPack, PackCache, PackResponse, createContentRepository } from "../content/repository";
import { FALLBACK_PACKS, FALLBACK_PACKS_HI } from "../content/packs";
import { ContentBundle, ContentQuery } from "../content/types";
import { getContentLocale, onContentLocaleChange } from "../../i18n/contentLocale";
import { prefetchAssets } from "./assetCache";

export { resolveAsset } from "./assetCache";

const safeName = (packId: string) => packId.replace(/[^a-z0-9_.-]/gi, "_");

/** Locale-scoped cache. v9: spot_pair gained eight new scenes. */
function cacheName(packId: string) {
  return `${safeName(packId)}__${getContentLocale()}__v9.json`;
}

function packDir(): Directory {
  const d = new Directory(Paths.cache, "game-content");
  d.create({ intermediates: true, idempotent: true });
  return d;
}

const fileCache: PackCache = {
  async read(packId) {
    if (!packAllowed(packId)) return null;
    const f = new File(packDir(), cacheName(packId));
    if (!f.exists) return null;
    return JSON.parse(await f.text()) as CachedPack;
  },
  async write(pack) {
    const f = new File(packDir(), cacheName(pack.packId));
    f.write(JSON.stringify(pack));
  },
};

async function requestPack(packId: string, etag: string | undefined, locale?: string): Promise<PackResponse> {
  if (!packAllowed(packId)) throw new Error(`pack ${packId}: unavailable`);
  const query = locale ? `?locale=${encodeURIComponent(locale)}` : "";
  const res = await fetch(`${getApiBaseUrl()}/v1/content/packs/${encodeURIComponent(packId)}${query}`, {
    headers: etag ? { "If-None-Match": etag } : {},
  });
  if (res.status === 304) return { status: 304 };
  if (!res.ok) throw new Error(`pack ${packId}: HTTP ${res.status}`);
  const body = (await res.json()) as { items?: unknown };
  return { status: 200, etag: res.headers.get("ETag") ?? undefined, items: body.items };
}

async function fetchPack(packId: string, etag?: string): Promise<PackResponse> {
  const locale = getContentLocale();
  if (locale === "hi-IN") {
    try {
      const hi = await requestPack(packId, etag, "hi-IN");
      if (hi.status === 304) return hi;
      if (hi.status === 200 && Array.isArray(hi.items) && hi.items.length > 0) return hi;
    } catch {
      // No hi-IN pack on the server yet — repository uses bundled HI seeds.
    }
    // Do not fetch/cache English under the hi-IN key.
    throw new Error(`pack ${packId}: hi-IN unavailable`);
  }
  // Always pin en-IN — omitting locale used to return EN+HI items of the same type.
  return requestPack(packId, etag, "en-IN");
}

function fallbackPack(packId: string): Promise<unknown | null> {
  if (!packAllowed(packId)) return Promise.resolve(null);
  if (getContentLocale() === "hi-IN") {
    const hi = FALLBACK_PACKS_HI[packId];
    if (hi) return hi();
  }
  const en = FALLBACK_PACKS[packId];
  return en ? en() : Promise.resolve(null);
}

const repository = createContentRepository({
  fetchPack,
  cache: fileCache,
  fallback: fallbackPack,
  packLocale: getContentLocale,
  onReject: (packId, rejected) => {
    if (__DEV__) console.warn(`[content] ${packId}: ${rejected.length} item(s) rejected`, rejected.slice(0, 3));
  },
});

/** Drops on-disk content packs + in-memory repository entries (used on native upgrade). */
export async function clearContentCache(): Promise<void> {
  repository.trim();
  try {
    const d = new Directory(Paths.cache, "game-content");
    if (d.exists) d.delete();
  } catch {
    /* already gone / permission */
  }
}

let memoryHook = false;
onContentLocaleChange(() => repository.trim());

export type LoadContentOpts = {
  /**
   * Max ms to wait on the first media URLs before starting play.
   * 0 = fire-and-forget (prefetch / already warm). Default 400.
   */
  assetBudgetMs?: number;
};

/** Remote spot packs can lag the app bundle. Keep bundled scenes whose art ships with the app. */
async function withBundledSpotPairs(bundle: ContentBundle): Promise<ContentBundle> {
  if (!bundle.packIds.includes("spot_pair")) return bundle;
  const raw = await fallbackPack("spot_pair").catch(() => null);
  if (!Array.isArray(raw)) return bundle;
  const have = new Set(bundle.items.map((item) => item.id));
  const extra = raw.filter(
    (item): item is ContentBundle["items"][number] =>
      !!item &&
      typeof item === "object" &&
      typeof (item as { id?: unknown }).id === "string" &&
      (item as { type?: unknown }).type === "spot_pair" &&
      !have.has((item as { id: string }).id),
  );
  return extra.length ? { ...bundle, items: [...bundle.items, ...extra] } : bundle;
}

/** Loads the content an engine needs, then warms the media cache for the first items. */
export async function loadContent(
  queries: ContentQuery[],
  def: GameDefinition,
  opts?: LoadContentOpts,
): Promise<ContentBundle> {
  if (!memoryHook) {
    memoryHook = true;
    AppState.addEventListener("memoryWarning", () => repository.trim());
  }
  const loaded = await repository.load(queries, def);
  const bundle = await withBundledSpotPairs(loaded);
  const urls = bundle.items.flatMap((i) => (i.media ?? []).flatMap((m) => (m.kind === "image" ? [m.thumbUrl ?? m.url] : [])));
  if (urls.length) {
    const budget = opts?.assetBudgetMs ?? 400;
    const head = prefetchAssets(urls.slice(0, 8));
    if (budget > 0) {
      // Cap so a slow network never blocks the start; rest continues in background.
      await Promise.race([head, new Promise((r) => setTimeout(r, budget))]);
    } else {
      void head;
    }
    void prefetchAssets(urls.slice(8, 60));
  }
  return bundle;
}
