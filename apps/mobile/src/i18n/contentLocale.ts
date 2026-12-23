import type { AppLang } from "./lang";

export type ContentLocale = "en-IN" | "hi-IN";

let locale: ContentLocale = "en-IN";
const listeners = new Set<() => void>();

export function getContentLocale(): ContentLocale {
  return locale;
}

/** Hindi packs are requested as hi-IN. A missing Hindi pack stays missing; English is not substituted. */
export function setContentLocale(lang: AppLang) {
  const next: ContentLocale = lang === "hi" ? "hi-IN" : "en-IN";
  if (next === locale) return;
  locale = next;
  listeners.forEach((listener) => listener());
}

export function onContentLocaleChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
