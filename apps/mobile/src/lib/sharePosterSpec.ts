/** Remote images the poster must settle before capture (wordmark is bundled). */
export function posterImageCount(spec: {
  kind: "moment" | "game";
  promptImageUrl?: string | null;
  options?: { imageUrl?: string | null }[];
}): number {
  if (spec.kind !== "moment") return 0;
  const prompt = spec.promptImageUrl ? 1 : 0;
  const options = (spec.options ?? []).filter((o) => Boolean(o.imageUrl)).length;
  return prompt + options;
}
