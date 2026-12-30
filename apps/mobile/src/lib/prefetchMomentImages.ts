import { Image } from "react-native";
import type { FeedMoment } from "../api";
import { imageMemory, momentImageUrls } from "./momentImage";

export { momentImageUrls };

/**
 * Warm poll/prompt images into the native Image cache before the card is on screen.
 * Safe to call repeatedly; each URL is fetched at most once per session (retry on failure).
 */
export function prefetchMomentImages(moment: FeedMoment): void {
  imageMemory.warm(momentImageUrls(moment), (url) => Image.prefetch(url));
}
