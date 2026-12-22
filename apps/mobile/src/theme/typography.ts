import { TextStyle } from "react-native";

export const fonts = {
  display: "SpaceGrotesk_700Bold",
  displayMedium: "SpaceGrotesk_500Medium",
  displaySemiBold: "SpaceGrotesk_600SemiBold",
  body: "Inter_400Regular",
  bodyMedium: "Inter_500Medium",
  bodyBold: "Inter_700Bold",
  mono: "JetBrainsMono_500Medium",
};

export const type: Record<string, TextStyle> = {
  hero: { fontFamily: fonts.display, fontSize: 40, lineHeight: 44, fontWeight: "700" },
  screenTitle: { fontFamily: fonts.display, fontSize: 34, lineHeight: 40, fontWeight: "700" },
  /** Full-screen / non-feed prompts. Feed cards must use `feedCard` instead. */
  gameQuestion: { fontFamily: fonts.display, fontSize: 30, lineHeight: 38, fontWeight: "700", letterSpacing: -0.4 },
  largeScore: { fontFamily: fonts.display, fontSize: 72, lineHeight: 72, fontWeight: "700" },
  stats: { fontFamily: fonts.mono, fontSize: 24, lineHeight: 34, fontWeight: "500" },
  statsSm: { fontFamily: fonts.mono, fontSize: 16, lineHeight: 22, fontWeight: "500" },
  bodyLg: { fontFamily: fonts.body, fontSize: 16, lineHeight: 24 },
  bodySm: { fontFamily: fonts.body, fontSize: 14, lineHeight: 21 },
  button: { fontFamily: fonts.bodyBold, fontSize: 16, lineHeight: 24, fontWeight: "700" },
  metadata: { fontFamily: fonts.body, fontSize: 12, lineHeight: 17 },
  micro: { fontFamily: fonts.bodyMedium, fontSize: 10, lineHeight: 12 },
};

/**
 * Locked type scale for the in-feed blue card (quiz / poll / inline game).
 * Question stays larger than option labels, including the floor used for long copy.
 * Change sizes here only — do not hardcode fontSize on feed card surfaces.
 */
export const feedCard = {
  /** Max / floor for `promptTextStyle` on feed cards. Floor stays above option size. */
  promptMax: 24,
  promptFloor: 19,
  promptCompactMax: 20,
  /** Size/weight only — always set `fontFamily` from `useLanguage().fonts` so Hindi uses Noto. */
  prompt: {
    fontSize: 24,
    lineHeight: 33,
    fontWeight: "700" as const,
  },
  /**
   * Inline feed quiz question title, matching the Stitch redesign (`text-4xl`, Space Grotesk Bold).
   * `fontWeight: "normal"` keeps Android from faux-bolding the already-bold display face.
   */
  quizPrompt: {
    fontSize: 36,
    lineHeight: 42,
    fontWeight: "normal" as const,
    letterSpacing: -0.9,
  },
  quizPromptFloor: 22,
  promptCompact: { fontSize: 20, lineHeight: 28 },
  option: { fontSize: 16, lineHeight: 22, fontWeight: "500" as const },
  optionCompact: { fontSize: 16, lineHeight: 22, fontWeight: "500" as const },
  lede: { fontSize: 14, lineHeight: 20 },
  percent: { fontSize: 14, lineHeight: 18, fontWeight: "500" as const },
  editorialTitle: { fontSize: 15, lineHeight: 20, fontWeight: "700" as const },
  editorialSubtitle: {
    fontSize: 11,
    lineHeight: 14,
    fontWeight: "600" as const,
    letterSpacing: 0.8,
    textTransform: "uppercase" as const,
  },
  progress: { fontSize: 12, lineHeight: 16, fontWeight: "600" as const },
  helper: { fontSize: 13, lineHeight: 18, fontWeight: "500" as const },
  engagement: { fontSize: 13, lineHeight: 18, fontWeight: "500" as const },
  navLabel: { fontSize: 11, lineHeight: 14, fontWeight: "500" as const },
  choicePct: { fontSize: 24, lineHeight: 28 },
  choicePctCompact: { fontSize: 20, lineHeight: 24 },
} as const;
