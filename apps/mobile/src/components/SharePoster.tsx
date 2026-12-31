import { LinearGradient } from "expo-linear-gradient";
import { forwardRef } from "react";
import { Image, StyleSheet, Text, View } from "react-native";
import { useLanguage } from "../context/LanguageContext";
import { pairUp } from "../lib/momentCard";
import { lineHeightFor, promptMinFontScale, promptTextStyle } from "../lib/promptSize";
import { colors, radius, spacing } from "../theme/colors";
import { feedCard, fonts } from "../theme/typography";

export type SharePosterOption = {
  id: string;
  label: string;
  imageUrl?: string | null;
  percent?: number;
  selected?: boolean;
  correct?: boolean;
  incorrect?: boolean;
};

export type MomentSharePosterSpec = {
  kind: "moment";
  prompt: string;
  promptImageUrl?: string | null;
  chip: string;
  chipTone: "poll" | "quiz";
  lede: string;
  options: SharePosterOption[];
  answered: boolean;
  footer: string;
};

export type GameSharePosterSpec = {
  kind: "game";
  title: string;
  blurb: string;
  emoji: string;
  chip: string;
  footer: string;
};

export type SharePosterSpec = MomentSharePosterSpec | GameSharePosterSpec;

type Props = {
  spec: SharePosterSpec;
  width: number;
  onImageSettled?: () => void;
  onLaidOut?: () => void;
};

const WORDMARK = require("../../assets/maja-wordmark.png");

/** Off-feed card snapshot: same ink / card / pink / lime language as the Stitch poll and game cards. */
export const SharePoster = forwardRef<View, Props>(function SharePoster(
  { spec, width, onImageSettled, onLaidOut },
  ref,
) {
  const { fonts: ui, t } = useLanguage();
  const quiz = spec.kind === "moment" && spec.chipTone === "quiz";
  const compact = spec.kind === "moment";

  return (
    <View
      ref={ref}
      collapsable={false}
      style={[styles.poster, compact && styles.posterCompact, { width }]}
      onLayout={onLaidOut}
    >
      <LinearGradient
        colors={["#2a1530", colors.background, "#161018"]}
        start={{ x: 0.1, y: 0 }}
        end={{ x: 0.9, y: 1 }}
        style={StyleSheet.absoluteFill}
      />
      <View style={[styles.glowPink, compact && styles.glowCompact]} pointerEvents="none" />
      <View style={styles.glowLime} pointerEvents="none" />

      <View style={[styles.header, compact && styles.headerCompact]}>
        <Image
          source={WORDMARK}
          style={compact ? styles.wordmarkCompact : styles.wordmark}
          resizeMode="contain"
          accessibilityLabel="Maja"
        />
        <View style={[styles.chip, compact && styles.chipCompact, quiz ? styles.chipQuiz : styles.chipPoll]}>
          <Text style={[styles.chipText, { color: quiz ? colors.lime : colors.pinkSoft, fontFamily: ui.bodyBold }]}>
            {spec.chip}
          </Text>
        </View>
      </View>

      {spec.kind === "moment" ? (
        <MomentBody spec={spec} onImageSettled={onImageSettled} />
      ) : (
        <GameBody spec={spec} />
      )}

      <View style={[styles.footer, compact && styles.footerCompact]}>
        {compact ? null : (
          <Text style={[styles.footerLine, { fontFamily: ui.body }]} numberOfLines={3}>
            {spec.footer}
          </Text>
        )}
        <View style={[styles.cta, compact && styles.ctaCompact]}>
          <Text style={[styles.ctaText, compact && styles.ctaTextCompact, { fontFamily: ui.bodyBold }]}>
            {t("sharePlayCta")}
          </Text>
        </View>
      </View>
    </View>
  );
});

function MomentBody({ spec, onImageSettled }: { spec: MomentSharePosterSpec; onImageSettled?: () => void }) {
  const { fonts: ui } = useLanguage();
  const imageOptions = spec.options.some((o) => Boolean(o.imageUrl));
  const crowded = Boolean(spec.promptImageUrl) || imageOptions || spec.options.length > 3;
  const promptStyle = promptTextStyle(spec.prompt, { crowded, compact: true });
  const promptSize = promptStyle.fontSize ?? feedCard.promptCompactMax;

  return (
    <View style={[styles.card, styles.cardCompact]}>
      {spec.promptImageUrl ? (
        <Image
          source={{ uri: spec.promptImageUrl }}
          style={styles.promptImageCompact}
          resizeMode="contain"
          onLoad={onImageSettled}
          onError={onImageSettled}
        />
      ) : null}
      <Text
        style={[
          feedCard.prompt,
          styles.prompt,
          promptStyle,
          { fontFamily: ui.display, lineHeight: lineHeightFor(spec.prompt, promptSize) },
        ]}
        numberOfLines={3}
        adjustsFontSizeToFit
        minimumFontScale={promptMinFontScale(true)}
      >
        {spec.prompt || " "}
      </Text>
      <Text style={[feedCard.lede, styles.ledeCompact, { fontFamily: ui.body }]} numberOfLines={1}>
        {spec.lede}
      </Text>
      {imageOptions ? (
        <View style={styles.grid}>
          {pairUp(spec.options).map((row) => (
            <View key={row.map((o) => o.id).join("-")} style={styles.gridRow}>
              {row.map((o) => (
                <PosterOption
                  key={o.id}
                  option={o}
                  tile
                  compact
                  answered={spec.answered}
                  onImageSettled={onImageSettled}
                />
              ))}
              {row.length === 1 ? <View style={styles.gridSpacer} /> : null}
            </View>
          ))}
        </View>
      ) : (
        <View style={styles.list}>
          {spec.options.map((o) => (
            <PosterOption
              key={o.id}
              option={o}
              compact
              answered={spec.answered}
              onImageSettled={onImageSettled}
            />
          ))}
        </View>
      )}
    </View>
  );
}

function GameBody({ spec }: { spec: GameSharePosterSpec }) {
  const { fonts: ui } = useLanguage();
  const titleSize = feedCard.promptMax;
  return (
    <View style={styles.card}>
      <View style={styles.artBand}>
        <LinearGradient
          colors={["rgba(255,77,141,0.28)", "rgba(198,255,61,0.14)", "transparent"]}
          start={{ x: 0, y: 0 }}
          end={{ x: 1, y: 1 }}
          style={StyleSheet.absoluteFill}
        />
        <Text style={styles.artEmoji}>{spec.emoji}</Text>
        <Text style={styles.artInitial}>{spec.title.slice(0, 1).toUpperCase()}</Text>
      </View>
      <Text
        style={[
          feedCard.prompt,
          styles.prompt,
          {
            fontFamily: ui.display,
            fontSize: titleSize,
            lineHeight: lineHeightFor(spec.title, titleSize),
          },
        ]}
        numberOfLines={3}
        adjustsFontSizeToFit
        minimumFontScale={0.7}
      >
        {spec.title}
      </Text>
      <Text style={[feedCard.lede, styles.lede, { fontFamily: ui.body }]} numberOfLines={3}>
        {spec.blurb}
      </Text>
    </View>
  );
}

function PosterOption({
  option,
  tile,
  compact,
  answered,
  onImageSettled,
}: {
  option: SharePosterOption;
  tile?: boolean;
  compact?: boolean;
  answered: boolean;
  onImageSettled?: () => void;
}) {
  const { fonts: ui } = useLanguage();
  const selected = Boolean(option.selected || option.correct);
  const percent = answered && option.percent != null ? Math.max(0, Math.min(100, option.percent)) : null;
  return (
    <View
      style={[
        styles.option,
        compact && styles.optionCompact,
        tile && styles.optionTile,
        tile && compact && styles.optionTileCompact,
        selected && styles.optionSelected,
        option.incorrect && styles.optionIncorrect,
        tile && styles.optionTileBorder,
      ]}
    >
      {percent != null && percent > 0 ? (
        <View
          style={[
            styles.optionFill,
            { width: `${percent}%`, backgroundColor: option.incorrect ? colors.pinkFill : colors.limeFill },
          ]}
        />
      ) : null}
      {option.imageUrl ? (
        <Image
          source={{ uri: option.imageUrl }}
          style={tile ? (compact ? styles.tileImageCompact : styles.tileImage) : compact ? styles.optionImageCompact : styles.optionImage}
          resizeMode="contain"
          onLoad={onImageSettled}
          onError={onImageSettled}
        />
      ) : tile ? (
        <View style={compact ? styles.tileImageCompact : styles.tileImage} />
      ) : null}
      <View style={[styles.optionRow, tile && styles.tileRow]}>
        <Text
          style={[tile ? styles.tileLabel : styles.optionLabel, compact && feedCard.optionCompact, { fontFamily: ui.bodyBold }]}
          numberOfLines={2}
        >
          {option.label || " "}
        </Text>
        <View style={styles.optionTrail}>
          {selected || option.correct ? <Text style={styles.check}>✓</Text> : null}
          {percent != null ? (
            <Text style={[feedCard.percent, { color: colors.lime, fontFamily: fonts.mono }]}>{percent}%</Text>
          ) : (
            <View style={[styles.radio, selected && styles.radioOn]} />
          )}
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  poster: {
    backgroundColor: colors.background,
    borderRadius: 28,
    paddingHorizontal: 18,
    paddingTop: 18,
    paddingBottom: 20,
    overflow: "hidden",
  },
  posterCompact: {
    borderRadius: 22,
    paddingHorizontal: 12,
    paddingTop: 12,
    paddingBottom: 12,
  },
  glowPink: {
    position: "absolute",
    top: -40,
    right: -30,
    width: 160,
    height: 160,
    borderRadius: 80,
    backgroundColor: "rgba(255,77,141,0.16)",
  },
  glowCompact: { width: 110, height: 110, borderRadius: 55 },
  glowLime: {
    position: "absolute",
    bottom: 40,
    left: -40,
    width: 140,
    height: 140,
    borderRadius: 70,
    backgroundColor: "rgba(198,255,61,0.10)",
  },
  header: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginBottom: 14,
    gap: 12,
  },
  headerCompact: { marginBottom: 8 },
  wordmark: { height: 28, width: 28 * (480 / 215) },
  wordmarkCompact: { height: 20, width: 20 * (480 / 215) },
  chip: {
    borderRadius: radius.pill,
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderWidth: 1,
  },
  chipCompact: { paddingHorizontal: 8, paddingVertical: 3 },
  chipPoll: {
    backgroundColor: colors.pinkFill,
    borderColor: "rgba(255,77,141,0.35)",
  },
  chipQuiz: {
    backgroundColor: "rgba(198,255,61,0.12)",
    borderColor: "rgba(198,255,61,0.32)",
  },
  chipText: { fontSize: 12, letterSpacing: 0.6 },
  card: {
    backgroundColor: colors.card,
    borderRadius: 24,
    borderWidth: 1,
    borderColor: "rgba(42, 27, 78, 0.95)",
    paddingHorizontal: 16,
    paddingVertical: 18,
    overflow: "hidden",
  },
  cardCompact: {
    borderRadius: 18,
    paddingHorizontal: 12,
    paddingVertical: 12,
  },
  promptImage: {
    width: "100%",
    height: 132,
    borderRadius: radius.md,
    marginBottom: spacing.sm,
    backgroundColor: colors.ink,
  },
  promptImageCompact: {
    width: "100%",
    height: 72,
    borderRadius: radius.sm,
    marginBottom: 6,
    backgroundColor: colors.ink,
  },
  prompt: { color: colors.paper, textAlign: "center", marginBottom: 8 },
  lede: { color: colors.lilac, textAlign: "center", marginBottom: 14 },
  ledeCompact: { color: colors.lilac, textAlign: "center", marginBottom: 8 },
  list: { gap: 8 },
  grid: { gap: 8 },
  gridRow: { flexDirection: "row", gap: 8 },
  gridSpacer: { flex: 1, minWidth: 0 },
  option: {
    backgroundColor: colors.cardAlt,
    borderWidth: 1.5,
    borderColor: "rgba(245, 240, 255, 0.14)",
    borderRadius: 16,
    paddingVertical: 14,
    paddingHorizontal: 14,
    overflow: "hidden",
    minHeight: 52,
    justifyContent: "center",
  },
  optionCompact: {
    borderRadius: 12,
    paddingVertical: 8,
    paddingHorizontal: 10,
    minHeight: 36,
  },
  optionTile: { flex: 1, minWidth: 0, minHeight: 128, paddingVertical: 8, paddingHorizontal: 8, justifyContent: "flex-start" },
  optionTileCompact: { minHeight: 78, paddingVertical: 6, paddingHorizontal: 6 },
  optionTileBorder: { borderWidth: 1.5 },
  tileRow: { flexDirection: "column", alignItems: "stretch", justifyContent: "flex-start", gap: 2 },
  tileLabel: { color: colors.paper, ...feedCard.option },
  optionSelected: { borderColor: colors.lime, borderWidth: 2 },
  optionIncorrect: { borderColor: colors.pink, borderWidth: 2 },
  optionFill: { position: "absolute", left: 0, top: 0, bottom: 0 },
  optionImage: {
    width: "100%",
    height: 88,
    borderRadius: radius.sm,
    marginBottom: 8,
    backgroundColor: colors.ink,
  },
  optionImageCompact: {
    width: "100%",
    height: 56,
    borderRadius: radius.sm,
    marginBottom: 6,
    backgroundColor: colors.ink,
  },
  tileImage: {
    flexShrink: 0,
    width: "100%",
    height: 84,
    borderRadius: radius.sm,
    marginBottom: 6,
    backgroundColor: colors.ink,
  },
  tileImageCompact: {
    flexShrink: 0,
    width: "100%",
    height: 48,
    borderRadius: radius.sm,
    marginBottom: 4,
    backgroundColor: colors.ink,
  },
  optionRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  optionLabel: { color: colors.paper, flex: 1, ...feedCard.option },
  optionTrail: { flexDirection: "row", alignItems: "center", gap: 6 },
  check: { color: colors.lime, fontSize: 16, fontWeight: "700" },
  radio: {
    width: 16,
    height: 16,
    borderRadius: 8,
    borderWidth: 2,
    borderColor: "rgba(255,255,255,0.28)",
  },
  radioOn: { borderColor: colors.lime, backgroundColor: colors.lime },
  artBand: {
    height: 92,
    marginHorizontal: -16,
    marginTop: -18,
    marginBottom: 14,
    backgroundColor: colors.cardAlt,
    borderBottomWidth: 1,
    borderBottomColor: colors.line,
    alignItems: "center",
    justifyContent: "center",
    overflow: "hidden",
  },
  artEmoji: { fontSize: 34 },
  artInitial: {
    position: "absolute",
    right: 16,
    bottom: 6,
    color: colors.lime,
    fontSize: 42,
    fontWeight: "700",
    opacity: 0.2,
  },
  footer: { alignItems: "center", marginTop: 16, gap: 12 },
  footerCompact: { marginTop: 10, gap: 0 },
  footerLine: { color: colors.paper, fontSize: 15, lineHeight: 20, textAlign: "center" },
  cta: {
    backgroundColor: colors.pink,
    borderRadius: radius.pill,
    paddingHorizontal: 22,
    paddingVertical: 10,
  },
  ctaCompact: { paddingHorizontal: 14, paddingVertical: 6 },
  ctaText: { color: colors.paper, fontSize: 15 },
  ctaTextCompact: { fontSize: 13 },
});
