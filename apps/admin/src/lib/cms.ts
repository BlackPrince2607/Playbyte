export const CATEGORY_LABELS: Record<string, string> = {
  bollywood: "Bollywood",
  mythology: "Mythology",
  "tv-serials": "TV Serials",
  cricket: "Cricket",
  "indian-foods": "Indian Foods",
  football: "Football",
  "general-knowledge": "General Knowledge",
  kpop: "K-pop",
  "boys-girls": "Boys & Girls",
  "math-puzzles": "Math Puzzles",
  "memory-games": "Memory Games",
  "word-puzzles": "Word Puzzles",
  maths: "Maths",
};

export const DIMENSION_LABELS: Record<string, string> = {
  factual_accuracy: "Factual accuracy",
  relevance_freshness: "Relevance & freshness",
  engagement: "Engagement",
  language_quality: "Language quality",
  originality: "Originality",
};

export const DIMENSION_ORDER = [
  "factual_accuracy",
  "relevance_freshness",
  "engagement",
  "language_quality",
  "originality",
];

export function categoryLabel(slug?: string | null) {
  if (!slug) return "—";
  return CATEGORY_LABELS[slug] ?? slug;
}

export function languageLabel(lang?: string | null) {
  if (lang === "hi" || lang === "hi-IN") return "Hindi";
  if (lang === "en" || lang === "en-IN") return "English";
  return lang || "—";
}

export function formatDate(value?: string | null, withTime = true) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return withTime
    ? date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
    : date.toLocaleDateString(undefined, { dateStyle: "medium" });
}

export function percent(value?: number | null, digits = 1) {
  if (value === null || value === undefined) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

export function number(value?: number | null, digits = 1) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return Number.isInteger(value) ? value.toLocaleString() : value.toFixed(digits);
}

export function isoDate(date: Date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function daysAgo(days: number) {
  const date = new Date();
  date.setDate(date.getDate() - days);
  return isoDate(date);
}

export type CmsSession = {
  userId: string | null;
  label: string;
  role: string;
  permissions: { view: boolean; edit: boolean; administer: boolean };
  categories: string[];
  languages: string[];
};

export type Option = {
  id?: string;
  label: string | null;
  labelHi?: string | null;
  imageUrl?: string | null;
  imageKey?: string | null;
  isCorrect?: boolean;
  sortOrder?: number;
};

export type ImageMeta = {
  key?: string;
  subject?: string;
  alt?: string;
  credit?: string;
  license?: string;
  licenseUrl?: string;
  sourceUrl?: string;
  match?: string;
  relation?: string;
  fit?: string;
  width?: number;
  height?: number;
};
export type CardMedia = { status?: string; reason?: string; prompt?: ImageMeta; options?: Record<string, ImageMeta> };

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === "object" && !Array.isArray(value);

/** Metadata for one option's image. An entry recorded for a different image is ignored. */
export function optionImageMeta(media: CardMedia | null | undefined, option: Option, index: number): ImageMeta | undefined {
  if (!option.imageUrl || !isRecord(media?.options)) return undefined;
  const meta = media.options[String(option.sortOrder ?? index)];
  if (!isRecord(meta)) return undefined;
  return meta.key && option.imageKey && meta.key !== option.imageKey ? undefined : meta;
}

/** Same rule as the app: only pre-cropped pipeline images fill their frame. */
export function previewImageFit(meta: ImageMeta | undefined): "cover" | "contain" {
  return meta?.width && meta?.height && meta.fit !== "contain" ? "cover" : "contain";
}

/** Review queue rows carry image metadata inside the stored details or the submitted payload. */
export function reviewMedia(details: unknown, payload: unknown): CardMedia | null {
  const stored = isRecord(details) ? details.media : undefined;
  const raw = isRecord(stored) ? stored : isRecord(payload) ? payload.imageMeta : undefined;
  if (!isRecord(raw)) return null;
  return {
    status: typeof raw.status === "string" ? raw.status : undefined,
    reason: typeof raw.reason === "string" ? raw.reason : undefined,
    prompt: isRecord(raw.prompt) ? (raw.prompt as ImageMeta) : undefined,
    options: isRecord(raw.options) ? (raw.options as Record<string, ImageMeta>) : undefined,
  };
}

const RUN_METRICS = " metrics=";

/** Split a generation run's notes into its summary and the pipeline counters. */
export function runNotes(notes: string | null | undefined): { summary: string; counts: [string, number][]; images: [string, number][] } {
  const text = notes || "";
  const at = text.indexOf(RUN_METRICS);
  if (at < 0) return { summary: text, counts: [], images: [] };
  const pick = (value: unknown): [string, number][] =>
    value && typeof value === "object"
      ? Object.entries(value as Record<string, unknown>).filter((row): row is [string, number] => typeof row[1] === "number" && row[1] > 0)
      : [];
  try {
    const parsed = JSON.parse(text.slice(at + RUN_METRICS.length));
    return { summary: text.slice(0, at), counts: pick(parsed?.counts), images: pick(parsed?.images) };
  } catch {
    return { summary: text.slice(0, at), counts: [], images: [] };
  }
}

export type Dimension = { score: number | null; explanation: string | null };
