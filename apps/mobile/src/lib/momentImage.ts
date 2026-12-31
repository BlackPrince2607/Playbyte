import type { FeedMoment, FeedMomentOption, MomentImageMeta } from "../api";
import { FEED_CHROME, feedContentTop } from "./feedLayout";

export const IMAGE_RETRY_DELAYS_MS = [700, 2000] as const;
export const IMAGE_LOAD_TIMEOUT_MS = 12_000;
/** A URL that failed every attempt is left alone for this long. */
export const IMAGE_FAILURE_TTL_MS = 60_000;
const MEMORY_LIMIT = 200;

/** Corner radius of feed photos, as in the Stitch designs (`rounded-2xl`). */
export const MEDIA_RADIUS = 16;
const MIN_FRAME = 64;
const MAX_FRAME = 240;
/** Widest media on tablets and desktop previews. Phones stay below it. */
const MAX_MEDIA_WIDTH = 440;
/** Tallest frame used when only the blurred side bars of a picture are trimmed. */
const TALLEST_TRIMMED_RATIO = 4 / 3;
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

/** Everything needed to credit one image in full. */
export type ImageAttribution = {
  /** One-line form: "Author · Licence". */
  credit: string;
  author?: string;
  license?: string;
  licenseUrl?: string;
  sourceUrl?: string;
  /** Readable name of the site the image came from. */
  provider?: string;
  title?: string;
  /** True when the image was cropped or resized before it reached the app. */
  modified?: boolean;
  required: boolean;
};

export type ResolvedImage = {
  url: string;
  ratio: number;
  fit: "cover" | "contain";
  /** Share of the width the sharp, centred photo fills. The rest is blurred backdrop. */
  contentWidth?: number;
  alt?: string;
  credit?: string;
  sourceUrl?: string;
  attribution?: ImageAttribution;
};

const NO_ATTRIBUTION = /^(cc0|cc[ -]zero|public domain|pd\b|pd-|no restrictions|copyrighted free use|generated-by-maja)/i;
const PROVIDERS: Record<string, string> = { "wikimedia-commons": "Wikimedia Commons" };

function httpsUrl(value: unknown): string | undefined {
  const url = safeImageUrl(value);
  return url && /^https:\/\//i.test(url) ? url : undefined;
}

function hostOf(url: string | undefined): string | undefined {
  const host = url?.match(/^https:\/\/([^/?#:]+)/i)?.[1];
  return host?.replace(/^www\./i, "");
}

/** Mirrors `needs_attribution` in backend/app/modules/content/media.py. */
export function needsAttribution(meta: MomentImageMeta | null | undefined): boolean {
  return Boolean(meta) && !NO_ATTRIBUTION.test(text(meta?.license) ?? "");
}

function isOwnArtwork(meta: MomentImageMeta): boolean {
  return meta.provider === "maja-design" || /^generated-by-maja/i.test(text(meta.license) ?? "");
}

export function imageAttribution(meta: MomentImageMeta | null | undefined): ImageAttribution | undefined {
  if (!meta || typeof meta !== "object" || isOwnArtwork(meta)) return undefined;
  const license = text(meta.license);
  const sourceUrl = httpsUrl(meta.sourceUrl);
  const licenseUrl = httpsUrl(meta.licenseUrl);
  const known = text(meta.provider);
  const provider = (known && PROVIDERS[known]) || hostOf(sourceUrl);
  // Without a named author, the source site stands in for one.
  const author = text(meta.credit) ?? (license || sourceUrl ? provider : undefined);
  const credit = [author, license].filter(Boolean).join(" · ");
  if (!credit) return undefined;
  return {
    credit,
    author,
    license,
    licenseUrl,
    sourceUrl,
    provider,
    title: text(meta.alt) ?? text(meta.subject),
    modified: known === "wikimedia-commons",
    required: needsAttribution(meta),
  };
}

export function imageCredit(meta: MomentImageMeta | null | undefined): string | undefined {
  return imageAttribution(meta)?.credit;
}

export function resolveImage(url: unknown, meta: MomentImageMeta | null | undefined): ResolvedImage | null {
  const safe = safeImageUrl(url);
  if (!safe) return null;
  const info = meta && typeof meta === "object" ? meta : null;
  const ratio = info?.width && info?.height ? info.width / info.height : Number(info?.aspectRatio);
  const known = Number.isFinite(ratio) && ratio > 0.2 && ratio < 6;
  const attribution = imageAttribution(info);
  // Pipeline images are pre-cropped to their frame. Older uploads have unknown shapes.
  const fit = info && known && info.fit !== "contain" ? "cover" : "contain";
  const share = info?.contentWidth;
  const contentWidth = fit === "cover" && typeof share === "number" && share > 0 && share <= 1 ? share : undefined;
  return {
    url: safe,
    ratio: known ? ratio : DEFAULT_RATIO,
    fit,
    ...(contentWidth ? { contentWidth } : {}),
    alt: text(info?.alt) ?? text(info?.subject),
    credit: attribution?.credit,
    sourceUrl: httpsUrl(info?.sourceUrl),
    ...(attribution ? { attribution } : {}),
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

export type CreditLink = ImageAttribution & { urls: string[] };

/** Credits for the option tiles, in tile order. Two photos by one author keep their own source links. */
export function optionsCreditLinks(
  options: FeedMomentOption[],
  labelFor: (option: FeedMomentOption) => string = (o) => o.label ?? "",
): CreditLink[] {
  const links = new Map<string, CreditLink>();
  for (const option of options) {
    const image = optionMedia(option);
    const attribution = image?.attribution;
    if (!image || !attribution) continue;
    const key = `${attribution.credit}\n${attribution.sourceUrl ?? attribution.licenseUrl ?? ""}`;
    const seen = links.get(key);
    if (seen) {
      seen.urls.push(image.url);
      continue;
    }
    links.set(key, { ...attribution, title: labelFor(option) || attribution.title, urls: [image.url] });
  }
  return [...links.values()];
}

/** Surfaces without a credit line, such as share posters, may only reuse images that need none. */
export function uncreditedImageUrl(url: unknown, meta: MomentImageMeta | null | undefined): string | null {
  if (needsAttribution(meta)) return null;
  return safeImageUrl(url);
}

export const CREDIT_LINE_HEIGHT = 15;
export const CREDIT_GAP = 8;
const MAX_CREDIT_LINES = 2;

export type CreditSummary = { shown: CreditLink[]; more: number; moreLicenses: string };

/** At most two lines sit on the card. The rest are one tap away in the credits sheet. */
export function creditSummary(links: CreditLink[]): CreditSummary {
  if (links.length <= MAX_CREDIT_LINES) return { shown: links, more: 0, moreLicenses: "" };
  // Lead with a credit its licence requires.
  const lead = links.find((l) => l.required) ?? links[0];
  const rest = links.filter((l) => l !== lead);
  const licenses = [...new Set(rest.map((l) => l.license).filter((l): l is string => Boolean(l)))];
  return { shown: [lead], more: rest.length, moreLicenses: licenses.join(", ") };
}

export function creditBlockHeight(count: number): number {
  return count > 0 ? CREDIT_GAP + Math.min(count, MAX_CREDIT_LINES) * CREDIT_LINE_HEIGHT : 0;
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
  /** The question and answers themselves, for a closer estimate of how they wrap. */
  prompt?: string;
  optionLabels?: string[];
  /** Longest status line the card may show, so answering does not push content out. */
  status?: string;
  dense?: boolean;
};

/** Tighter spacing on short screens that show a picture. */
export const DENSE = { pad: 8, promptGap: 4, imageGap: 6, blockGap: 6, gap: 4, status: 20, minImage: 48 } as const;

/** Short screens tighten spacing so the picture and every answer fit. */
export function denseMediaLayout(pageHeight: number, optionCount: number): boolean {
  return pageHeight < 700 && optionCount > 2;
}

const INDIC = /[\u0900-\u0DFF]/;
/** Average advance per code point, in ems, measured on feed copy. Devanagari marks add little width. */
const charWidth = (value: string, bold: boolean) => (INDIC.test(value) ? (bold ? 0.47 : 0.42) : bold ? 0.5 : 0.52);

/** Height left for media once the question, answers and chrome are placed. */
export function mediaBudget(input: FrameInput): { width: number; free: number } {
  const c = FEED_CHROME;
  const width = Math.max(160, input.pageWidth - 2 * (c.pagePadH + c.cardPadH) - 2);
  const chrome = feedContentTop(input.insetTop) + c.pagePadBottom + c.railMarginTop + 44 + c.editorialMarginTop + 40;
  const pad = input.dense ? 2 * DENSE.pad : c.cardPadTop + c.cardPadBottom;
  const inner = input.pageHeight - chrome - pad - 2;
  const perLine = Math.max(10, Math.floor(width / (input.promptFontSize * 0.56)));
  const wrappedLines = input.prompt
    ? estimateLines(input.prompt, width / (input.promptFontSize * charWidth(input.prompt, true)))
    : Math.ceil(input.promptLength / perLine);
  const lines = Math.min(5, Math.max(1, wrappedLines));
  const statusLines = input.status ? estimateLines(input.status, width / (14 * (INDIC.test(input.status) ? 0.44 : 0.47))) : 1;
  const status = Math.max(input.dense ? DENSE.status : 24, Math.min(2, statusLines) * 20);
  const question = lines * input.promptLineHeight + (input.dense ? DENSE.promptGap + DENSE.blockGap : 20) + status;
  const row = input.dense ? 44 : input.optionCount > 3 ? 50 : 54;
  const gap = input.dense ? DENSE.gap : c.optionGap;
  // Leave room for the percentage shown once the card is answered.
  const fit = Math.floor((width - 90) / 8.8);
  let wrapped = (input.optionLengths ?? []).filter((n) => n > fit).length;
  if (input.optionLabels) {
    const wraps = (l: string, taken: number) => estimateLines(l, (width - taken) / (16 * charWidth(l, false))) > 1;
    wrapped = input.optionLabels.filter((l) => wraps(l, 74)).length;
  }
  const answers = input.optionCount * row + wrapped * 20 + Math.max(0, input.optionCount - 1) * gap;
  return { width, free: inner - question - answers - (input.dense ? DENSE.imageGap : 12) - (input.extra ?? 0) };
}

/** Tallest shape a picture's frame may grow to when the card has room to spare. */
export function tallestRatio(ratio: number, image?: Pick<ResolvedImage, "contentWidth">): number {
  // Only a recorded content width says which side bars are backdrop. Older wide photos keep their full width.
  if (image?.contentWidth) return Math.min(ratio, Math.max(TALLEST_TRIMMED_RATIO, ratio * image.contentWidth));
  return ratio;
}

/**
 * Fixed frame chosen before the image loads, so loading never moves the layout.
 * When space is short the frame narrows to keep the picture's shape.
 */
export function promptFrame(
  input: FrameInput,
  ratio: number,
  required = true,
  image?: Pick<ResolvedImage, "contentWidth">,
): { width: number; height: number } | null {
  const budget = mediaBudget(input);
  const width = Math.min(budget.width, MAX_MEDIA_WIDTH);
  const free = budget.free;
  // Answers matter more than decoration when both cannot fit.
  if (!required && free < MIN_FRAME) return null;
  const natural = Math.min(MAX_FRAME, width / tallestRatio(ratio, image));
  const height = Math.round(Math.max(MIN_FRAME, Math.min(natural, free)));
  // Allow a little cropping before narrowing the frame. A framed photo keeps the full width and is shown whole.
  const widest = image?.contentWidth && image.contentWidth < 1 ? width : height * ratio * 1.2;
  return { width: Math.round(Math.min(width, widest)), height };
}

/** A framed photo fills its full height, so a frame shorter than the picture shows it whole. */
export function promptFit(image: ResolvedImage, frame: { width: number; height: number }): "cover" | "contain" {
  const framed = image.contentWidth !== undefined && image.contentWidth < 1;
  return framed && frame.width > frame.height * image.ratio + 2 ? "contain" : image.fit;
}

export function fallbackFrameHeight(input: FrameInput, required: boolean): number {
  const { free } = mediaBudget(input);
  if (required) return Math.round(Math.max(MIN_FRAME, Math.min(140, free)));
  return free >= FALLBACK_FRAME ? FALLBACK_FRAME : 0;
}

/**
 * Shared measurements for image answer tiles. The border never changes width, so selecting a tile moves nothing.
 * The photo fills the tile edge to edge, and the grid reaches `bleed` into the card's side padding.
 */
export const TILE = {
  gap: 10, pad: 0, border: 2, labelGap: 8, labelPadH: 8, labelPadBottom: 10, bleed: 8, rowGap: 12, denseRowGap: 8, maxFontScale: 1.3,
} as const;
const MIN_TILE_IMAGE = 56;
const MAX_TILE_IMAGE = 260;
const MIN_TILE_FONT = 13;
/** Share of the picture that must stay visible before a tile stops cropping. */
const MIN_TILE_KEPT = 0.8;
/** Stacked tiles must show a clearly larger photo before they replace the side-by-side pair. */
const STACK_GAIN = 1.2;
const MIN_STACK_LABEL = 120;
const STACK_LABEL_PAD = 12;

export type TileLayout = {
  imageWidth: number;
  imageHeight: number;
  labelLines: number;
  labelFontSize: number;
  labelLineHeight: number;
  rowGap: number;
  dense: boolean;
  /** Width of the whole grid. */
  gridWidth: number;
  /** Width available to a label. */
  labelWidth: number;
  /** One tile per row, with the label beside the photo. */
  stacked: boolean;
};

/** Estimated wrapped lines for a label, breaking on spaces like the renderer does. */
export function estimateLines(label: string, perLine: number): number {
  const limit = Math.max(4, Math.floor(perLine));
  let lines = 1;
  let used = 0;
  for (const word of label.trim().split(/\s+/).filter(Boolean)) {
    const n = [...word].length;
    if (used && used + 1 + n <= limit) {
      used += 1 + n;
      continue;
    }
    if (used) lines += 1;
    lines += Math.floor((n - 1) / limit);
    used = ((n - 1) % limit) + 1;
  }
  return lines;
}

/** One shape for every tile on a card: the pictures' own when they agree, otherwise square. */
export function tileRatio(images: (ResolvedImage | null)[]): number {
  const ratios = images.filter((i): i is ResolvedImage => i?.fit === "cover").map((i) => i.ratio);
  if (!ratios.length || Math.max(...ratios) / Math.min(...ratios) > 1.1) return 1;
  return Math.max(0.8, Math.min(1.5, ratios[0]));
}

/**
 * One fixed image frame for every tile on a card. Labels get their own space beside or below it,
 * so a name that wraps makes its row taller and leaves both pictures the same size.
 */
export function tileLayout(
  input: FrameInput,
  opts: { labels: string[]; ratio?: number; credits?: number; fontScale?: number; labelFontSize?: number; labelLineHeight?: number },
): TileLayout {
  const rows = Math.max(1, Math.ceil(input.optionCount / 2));
  const scale = Math.max(1, Math.min(TILE.maxFontScale, opts.fontScale || 1));
  const baseFont = opts.labelFontSize ?? 16;
  const baseLine = opts.labelLineHeight ?? 22;
  const ratio = opts.ratio && opts.ratio > 0 ? opts.ratio : 1;
  const inset = 2 * (TILE.pad + TILE.border);
  const labelChrome = TILE.labelGap + TILE.labelPadBottom;
  // Combining marks, common in Devanagari, add little width.
  const longestWord = Math.max(1, ...opts.labels.flatMap((l) => l.split(/[\s-]+/)).map((w) => [...w.replace(/[\u0300-\u036f\u0900-\u0903\u093c-\u094d]/g, "")].length));
  const em = opts.labels.some((l) => INDIC.test(l)) ? 0.46 : 0.56;

  const measure = (dense: boolean) => {
    const { width, free } = mediaBudget({ ...input, dense, optionCount: 0, optionLengths: [], optionLabels: [] });
    const gridWidth = Math.min(width + 2 * TILE.bleed, MAX_MEDIA_WIDTH + 120);
    const imageWidth = Math.floor((gridWidth - TILE.gap) / 2 - inset);
    const labelWidth = imageWidth - 2 * TILE.labelPadH;
    // Shrink every label on the card a little before a long word has to break.
    const fitting = Math.floor((labelWidth / (longestWord * 0.58 * scale)) * 2) / 2;
    const labelFontSize = Math.min(baseFont, Math.max(Math.min(baseFont, MIN_TILE_FONT), fitting));
    const lineHeight = Math.round((baseLine * labelFontSize) / baseFont);
    const perLine = labelWidth / (labelFontSize * scale * em);
    const wanted = opts.labels.map((l) => estimateLines(l, perLine));
    const rowGap = dense ? TILE.denseRowGap : TILE.rowGap;
    // The status line under the question may wrap on narrow screens.
    const slack = input.status === undefined && width < 300 ? 16 : 0;
    const space = free - creditBlockHeight(opts.credits ?? 0) - slack;
    const room = space - (rows - 1) * rowGap;
    const fit = (labelLines: number) => {
      let text = 0;
      for (let r = 0; r < rows; r++) {
        text += Math.min(labelLines, Math.max(1, wanted[2 * r] ?? 1, wanted[2 * r + 1] ?? 1)) * lineHeight * scale;
      }
      return (room - text) / rows - inset - labelChrome;
    };
    return { gridWidth, imageWidth, labelWidth, rowGap, space, fit, dense, labelFontSize, lineHeight, longest: Math.max(1, ...wanted) };
  };

  let m = measure(Boolean(input.dense));
  const natural = Math.min(MAX_TILE_IMAGE, m.imageWidth / ratio);
  if (!m.dense && m.fit(Math.min(3, m.longest)) < natural - 8) m = measure(true);
  let labelLines = 2;
  // A fifth line is allowed when a long name still needs it and the photo stays readable.
  while (labelLines < Math.min(5, m.longest) && m.fit(labelLines + 1) >= Math.min(natural, labelLines >= 4 ? 72 : 80)) labelLines += 1;
  const room = m.fit(labelLines);
  // A few pixels short is not worth a crop: the card's padding absorbs it.
  const imageHeight = Math.floor(Math.max(MIN_TILE_IMAGE, room >= natural - 8 ? natural : room));
  const imageWidth = natural >= MAX_TILE_IMAGE ? Math.min(m.imageWidth, Math.floor(natural * ratio)) : m.imageWidth;

  // Tall screens have height to spare below a side-by-side pair. Stacking the pair turns it into larger photos.
  if (input.optionCount === 2 && !m.dense) {
    const widest = m.gridWidth - inset - MIN_STACK_LABEL - 2 * STACK_LABEL_PAD;
    const height = Math.floor(Math.min(MAX_TILE_IMAGE, (m.space - m.rowGap) / 2 - inset, widest / ratio));
    const width = Math.floor(height * ratio);
    if (height >= imageHeight * STACK_GAIN) {
      const labelWidth = m.gridWidth - inset - width - 2 * STACK_LABEL_PAD;
      const lines = Math.max(2, Math.min(5, Math.floor((height - 2 * TILE.labelGap) / (baseLine * scale))));
      return {
        imageWidth: width, imageHeight: height, labelLines: lines, labelFontSize: baseFont, labelLineHeight: baseLine,
        rowGap: m.rowGap, dense: false, gridWidth: m.gridWidth, labelWidth, stacked: true,
      };
    }
  }

  return {
    imageWidth, imageHeight, labelLines, labelFontSize: m.labelFontSize, labelLineHeight: m.lineHeight,
    rowGap: m.rowGap, dense: m.dense, gridWidth: 2 * (imageWidth + inset) + TILE.gap, labelWidth: imageWidth - 2 * TILE.labelPadH, stacked: false,
  };
}

/** Crop a little to fill the shared frame; show the whole picture when the frame is much shorter. */
export function tileFit(image: ResolvedImage, layout: Pick<TileLayout, "imageWidth" | "imageHeight">): "cover" | "contain" {
  if (image.fit === "contain") return "contain";
  const frame = layout.imageWidth / layout.imageHeight;
  return Math.min(frame, image.ratio) / Math.max(frame, image.ratio) >= MIN_TILE_KEPT ? "cover" : "contain";
}

/** Height a card's tiles need at their smallest, kept free when a prompt image sits above them. */
export function tileReserve(optionCount: number, credits = 0): number {
  const rows = Math.max(1, Math.ceil(optionCount / 2));
  const tile = MIN_TILE_IMAGE + 2 * (TILE.pad + TILE.border) + TILE.labelGap + TILE.labelPadBottom + 44;
  return rows * tile + (rows - 1) * TILE.rowGap + creditBlockHeight(credits);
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
