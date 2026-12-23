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
};

export type Dimension = { score: number | null; explanation: string | null };
