export const colors = {
  /** Nested dark panels / wordmark contrast (Stitch `ink`). */
  ink: "#150E2B",
  /** Feed + onboarding cards (Stitch `card`). */
  card: "#211540",
  /** Raised chips / option wells (Stitch `cardAlt`). */
  cardAlt: "#2A1B4E",
  pink: "#FF4D8D",
  /** Soft pink — Stitch Material `primary` / logo chrome. */
  pinkSoft: "#ffb1c4",
  lime: "#C6FF3D",
  /** Tertiary green from Material palette — live badges. */
  limeLive: "#57e15b",
  paper: "#F5F0FF",
  lilac: "#8F7FC0",
  line: "rgba(245, 240, 255, 0.12)",
  /** App chrome — same warm Stitch surface as onboarding (`background` / `surface`). */
  background: "#1d1013",
  /** Selected answer fill (lime at ~22% opacity). */
  limeFill: "rgba(198, 255, 61, 0.22)",
  /** Soft selected option wash before results. */
  limeGlow: "rgba(198, 255, 61, 0.08)",
  pinkFill: "rgba(255, 77, 141, 0.15)",
  pinkGlow: "rgba(255, 77, 141, 0.3)",
};

/** Feed quiz spec: deep purple screen, question card, clue and option surfaces. */
export const feedSpec = {
  screen: "#1A0F2E",
  card: "#241740",
  cardBorder: "rgba(255, 255, 255, 0.08)",
  well: "#2C1D4D",
  wellBorder: "rgba(255, 255, 255, 0.10)",
  helperBorder: "rgba(255, 255, 255, 0.14)",
  navBorder: "rgba(255, 255, 255, 0.08)",
  text: "#FFFFFF",
  lavender: "#E9D5FF",
  muted: "#B8A9C9",
  lime: "#C6FF3D",
} as const;

/** Warm Stitch "surface" palette used by the onboarding flow. */
export const surface = {
  base: "#1d1013",
  deep: "#140a0e",
  lowest: "#170a0e",
  low: "#26181b",
  container: "#2a1c1f",
  high: "#362629",
  highest: "#413034",
  outlineVariant: "#594046",
  onSurface: "#f7dce1",
  onSurfaceVariant: "#e1bec5",
  lime: "#bdf532",
  limeDeep: "#a2d801",
  onLimeDeep: "#425a00",
  success: "#57e15b",
  gold: "#ffb800",
};

export const radius = {
  sm: 8,
  md: 14,
  lg: 24,
  pill: 999,
};

export const spacing = {
  xs: 4,
  sm: 8,
  md: 16,
  lg: 24,
  xl: 32,
  margin: 20,
  gutter: 16,
};
