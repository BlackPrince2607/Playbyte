import type { FeedMoment, FeedMomentOption, MomentImageMeta } from "../api";
import { FEED_CHROME, feedContentTop } from "./feedLayout";

export const IMAGE_RETRY_DELAYS_MS = [700, 2000] as const;
export const IMAGE_LOAD_TIMEOUT_MS = 12_000;
/** A URL that failed every attempt is left alone for this long. */
export const IMAGE_FAILURE_TTL_MS = 60_000;
const MEMORY_LIMIT = 200;

const MIN_FRAME = 64;
const MAX_FRAME = 220;
const FALLBACK_FRAME = 72;
const DEFAULT_RATIO = 16 / 9;

/** Accept only absolute http(s) URLs. Anything else would render an empty box. */
export function safeImageUrl(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const url = value.trim();
  return /^https?:\/\/[^\s/?#]+[^\s]*$/i.test(url) ? url : null;
}

function text(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() ? value.trim() : undefined;
}

export type ResolvedImage = {
  url: string;
  ratio: number;
  fit: "cover" | "contain";
  alt?: string;
  credit?: string;
  sourceUrl?: string;
};

export function imageCredit(meta: MomentImageMeta | null | undefined): string | undefined {
  if (!meta || meta.provider === "maja-design") return undefined;
  const parts = [text(meta.credit), text(meta.license)].filter(Boolean);
  return parts.length ? parts.join(" · ") : undefined;
}

export function resolveImage(url: unknown, meta: MomentImageMeta | null | undefined): ResolvedImage | null {
  const safe = safeImageUrl(url);
  if (!safe) return null;
  const info = meta && typeof meta === "object" ? meta : null;
  const ratio = info?.width && info?.height ? info.width / info.height : Number(info?.aspectRatio);
  const known = Number.isFinite(ratio) && ratio > 0.2 && ratio < 6;
  const source = safeImageUrl(info?.sourceUrl);
  return {
    url: safe,
    ratio: known ? ratio : DEFAULT_RATIO,
    // Pipeline images are pre-cropped to their frame. Older uploads have unknown shapes.
    fit: info && known && info.fit !== "contain" ? "cover" : "contain",
    alt: text(info?.alt) ?? text(info?.subject),
    credit: imageCredit(info),
    sourceUrl: source?.startsWith("https://") ? source : undefined,
  };
}

export type PromptMedia =
  | { kind: "image"; image: ResolvedImage }
  | { kind: "fallback"; required: boolean }
  | { kind: "none" };

/** What the card shows above its question. */
export function promptMedia(
  moment: Pick<FeedMoment, "promptImageUrl" | "promptImage" | "imageStatus" | "imageRequired" | "options">,
): PromptMedia {
  const image = resolveImage(moment.promptImageUrl, moment.promptImage);
  if (image) return { kind: "image", image };
  const required = moment.imageRequired === true;
  if (moment.options?.some((o) => safeImageUrl(o.imageUrl))) return { kind: "none" };
  if (required || moment.imageStatus === "fallback" || moment.imageStatus === "attached" || moment.promptImageUrl) {
    return { kind: "fallback", required };
  }
  return { kind: "none" };
}

export function optionMedia(option: Pick<FeedMomentOption, "imageUrl" | "image">): ResolvedImage | null {
  return resolveImage(option.imageUrl, option.image);
}

/** One credit line for the option tiles. */
export function optionsCredit(options: FeedMomentOption[]): string | undefined {
  const credits = options.map((o) => optionMedia(o)?.credit).filter((c): c is string => Boolean(c));
  return credits.length ? [...new Set(credits)].join(" / ") : undefined;
}

export type CreditLink = { credit: string; sourceUrl?: string };

export function optionsCreditLinks(options: FeedMomentOption[]): CreditLink[] {
  const links = new Map<string, CreditLink>();
  for (const option of options) {
    const image = optionMedia(option);
    if (image?.credit && !links.has(image.credit)) links.set(image.credit, { credit: image.credit, sourceUrl: image.sourceUrl });
  }
  return [...links.values()];
}

const NO_ATTRIBUTION = /^(cc0|cc[ -]zero|public domain|pd\b|pd-|no restrictions|copyrighted free use|generated-by-maja)/i;

/** Surfaces without a credit line, such as share posters, may only reuse images that need none. */
export function uncreditedImageUrl(url: unknown, meta: MomentImageMeta | null | undefined): string | null {
  if (meta && !NO_ATTRIBUTION.test(text(meta.license) ?? "")) return null;
  return safeImageUrl(url);
}

export function momentImageUrls(moment: Pick<FeedMoment, "promptImageUrl" | "options">): string[] {
  const urls = [moment.promptImageUrl, ...(moment.options ?? []).map((o) => o.imageUrl)]
    .map(safeImageUrl)
    .filter((u): u is string => Boolean(u));
  return [...new Set(urls)];
}

export type FrameInput = {
  pageWidth: number;
  pageHeight: number;
  insetTop: number;
  optionCount: number;
  promptLength: number;
  promptFontSize: number;
  promptLineHeight: number;
  extra?: number;
  /** Lengths of the answer labels, to allow for answers that wrap. */
  optionLengths?: number[];
  dense?: boolean;
};

/** Short screens tighten spacing so the picture and every answer fit. */
export function denseMediaLayout(pageHeight: number, optionCount: number): boolean {
  return pageHeight < 700 && optionCount > 2;
}

/** Height left for media once the question, answers and chrome are placed. */
export function mediaBudget(input: FrameInput): { width: number; free: number } {
  const c = FEED_CHROME;
  const width = Math.max(160, input.pageWidth - 2 * (c.pagePadH + c.cardPadH) - 2);
  const chrome = feedContentTop(input.insetTop) + c.pagePadBottom + c.railMarginTop + 40 + c.editorialMarginTop + 40;
  const pad = input.dense ? 24 : c.cardPadTop + c.cardPadBottom;
  const inner = input.pageHeight - chrome - pad - 2;
  const perLine = Math.max(10, Math.floor(width / (input.promptFontSize * 0.56)));
  const lines = Math.min(5, Math.max(1, Math.ceil(input.promptLength / perLine)));
  const question = lines * input.promptLineHeight + 8 + 24 + (input.dense ? 6 : 12);
  const row = input.dense ? 44 : input.optionCount > 3 ? 50 : 54;
  const gap = input.dense ? 6 : c.optionGap;
  // Leave room for the percentage shown once the card is answered.
  const fit = Math.floor((width - 90) / 8.8);
  const wrapped = (input.optionLengths ?? []).filter((n) => n > fit).length;
  const answers = input.optionCount * row + wrapped * 20 + Math.max(0, input.optionCount - 1) * gap;
  return { width, free: inner - question - answers - (input.dense ? 8 : 12) - (input.extra ?? 0) };
}

/**
 * Fixed frame chosen before the image loads, so loading never moves the layout.
 * When space is short the frame narrows to keep the picture's shape.
 */
export function promptFrame(input: FrameInput, ratio: number, required = true): { width: number; height: number } | null {
  const { width, free } = mediaBudget(input);
  // Answers matter more than decoration when both cannot fit.
  if (!required && free < MIN_FRAME) return null;
  const natural = Math.min(MAX_FRAME, width / ratio);
  const height = Math.round(Math.max(MIN_FRAME, Math.min(natural, free)));
  // Allow a little cropping before narrowing the frame.
  const widest = height * ratio * 1.2;
  return { width: Math.round(Math.min(width, widest)), height };
}

export function fallbackFrameHeight(input: FrameInput, required: boolean): number {
  const { free } = mediaBudget(input);
  if (required) return Math.round(Math.max(MIN_FRAME, Math.min(140, free)));
  return free >= FALLBACK_FRAME ? FALLBACK_FRAME : 0;
}

export function tileRowHeight(input: FrameInput): number {
  const rows = Math.max(1, Math.ceil(input.optionCount / 2));
  const { width, free } = mediaBudget({ ...input, optionCount: 0 });
  const each = (free - 34 - (rows - 1) * 12) / rows;
  return Math.round(Math.max(140, Math.min(width * 0.72, each)));
}

// ------------------------------------------------------------ load state

export type ImageLoadState = { url: string; status: "loading" | "loaded" | "retrying" | "failed"; attempt: number };

export type ImageLoadEvent =
  | { type: "load"; url: string }
  | { type: "error"; url: string }
  | { type: "retry"; url: string }
  | { type: "reset"; url: string; cached?: boolean; failed?: boolean };

export function initialLoadState(url: string, cached = false, failed = false): ImageLoadState {
  return { url, status: cached ? "loaded" : failed ? "failed" : "loading", attempt: 0 };
}

/** Events for an earlier URL are ignored, so a recycled card cannot show stale state. */
export function imageLoadReducer(state: ImageLoadState, event: ImageLoadEvent): ImageLoadState {
  if (event.type === "reset") return initialLoadState(event.url, event.cached, event.failed);
  if (event.url !== state.url) return state;
  switch (event.type) {
    case "load":
      return state.status === "loaded" ? state : { ...state, status: "loaded" };
    case "error":
      if (state.status === "retrying" || state.status === "failed") return state;
      return { ...state, status: state.attempt < IMAGE_RETRY_DELAYS_MS.length ? "retrying" : "failed" };
    case "retry":
      return state.status === "retrying" ? { ...state, status: "loading", attempt: state.attempt + 1 } : state;
  }
}

/** Bounded per-session memory of which URLs loaded or failed. */
export class ImageMemory {
  private loaded = new Map<string, true>();
  private failed = new Map<string, number>();
  private warming = new Set<string>();

  constructor(private now: () => number = Date.now, private limit = MEMORY_LIMIT) {}

  private put<T>(map: Map<string, T>, key: string, value: T) {
    map.delete(key);
    map.set(key, value);
    if (map.size > this.limit) map.delete(map.keys().next().value as string);
  }

  isLoaded(url: string) {
    return this.loaded.has(url);
  }

  hasFailed(url: string) {
    const at = this.failed.get(url);
    if (at === undefined) return false;
    if (this.now() - at < IMAGE_FAILURE_TTL_MS) return true;
    this.failed.delete(url);
    return false;
  }

  markLoaded(url: string) {
    this.failed.delete(url);
    this.put(this.loaded, url, true);
  }

  markFailed(url: string) {
    this.loaded.delete(url);
    this.put(this.failed, url, this.now());
  }

  /** Fetch each URL once. A failed prefetch may be tried again later. */
  warm(urls: string[], fetcher: (url: string) => Promise<unknown>) {
    for (const url of urls) {
      if (this.warming.has(url) || this.isLoaded(url) || this.hasFailed(url)) continue;
      this.warming.add(url);
      Promise.resolve()
        .then(() => fetcher(url))
        .then((ok) => {
          if (ok !== false) this.markLoaded(url);
        })
        .catch(() => undefined)
        .finally(() => this.warming.delete(url));
    }
  }
}

export const imageMemory = new ImageMemory();

const NUMERIC = /^[\d\s.,:%+\-−×/=₹$€£()°]+$/;

/** Years and scores read the same in every language. */
export function numericLabel(value: string | null | undefined): string {
  const raw = (value ?? "").trim();
  return /\d/.test(raw) && NUMERIC.test(raw) ? raw : "";
}
