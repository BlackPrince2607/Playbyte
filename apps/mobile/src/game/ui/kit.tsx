/** Shared game UI building blocks (answer tiles, hint bar, clue card) used across engine views. */
import React, { createContext, useContext, useEffect } from "react";
import { Image, Pressable, StyleSheet, Text, View } from "react-native";
import Animated, {
  Easing,
  FadeInDown,
  interpolateColor,
  useAnimatedStyle,
  useSharedValue,
  withRepeat,
  withSequence,
  withSpring,
  withTiming,
} from "react-native-reanimated";
import { useImageCredits } from "../../components/ImageCreditsSheet";
import { MomentImageCredit } from "../../components/MomentImage";
import { useLanguage } from "../../context/LanguageContext";
import { localizeChrome } from "../../i18n/chrome";
import { FEED_CHROME } from "../../lib/feedLayout";
import { imageAttribution } from "../../lib/momentImage";
import { fitDimension } from "../../lib/quizFit";
import { colors, feedSpec, radius, spacing } from "../../theme/colors";
import { feedCard, fonts, type } from "../../theme/typography";
import { hintCoinCost } from "../../lib/economy";
import { emojiGraphemes } from "../content/questionEvents";
import type { MediaCredit } from "../content/types";
import type { Hint } from "../core/types";
import { feedback, prefersReducedMotion } from "./feedback";

export type TileState = "idle" | "correct" | "wrong" | "dim" | "eliminated";

export function OptionTile({
  label,
  emoji,
  state = "idle",
  disabled,
  onPress,
  compact,
  fitScale = 1,
}: {
  label: string;
  emoji?: string;
  state?: TileState;
  disabled?: boolean;
  onPress: () => void;
  index?: number;
  /** Feed card: shorter tiles so the page fits without scrolling. */
  compact?: boolean;
  /** Feed quiz: 1 keeps the designed tile; lower values tighten it for short screens. */
  fitScale?: number;
}) {
  const { fonts: ui } = useLanguage();
  const scale = useSharedValue(1);
  const anim = useAnimatedStyle(() => ({ transform: [{ scale: scale.value }] }));
  const off = disabled || state === "eliminated";
  return (
    <Animated.View
      // Entering layout animations fight the press transform on this same view and,
      // on Android, can leave a stale copy of the option offset behind the live one.
      collapsable={false}
      style={[styles.optionSlot, anim, state === "eliminated" && { opacity: 0.25 }, state === "dim" && { opacity: 0.55 }]}
    >
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={label}
        accessibilityState={{ disabled: off, selected: state === "correct" }}
        disabled={off}
        onPress={() => {
          if (!prefersReducedMotion()) scale.value = withSequence(withTiming(0.96, { duration: 60 }), withSpring(1));
          feedback("tap");
          onPress();
        }}
        style={({ pressed }) => [
          styles.tile,
          compact && styles.tileCompact,
          compact && styles.tileFeed,
          compact && fitScale < 1
            ? {
                minHeight: fitDimension(FEED_CHROME.optionMinHeight, 42, fitScale),
                paddingVertical: fitDimension(FEED_CHROME.optionPadV, 7, fitScale),
                marginBottom: fitDimension(FEED_CHROME.optionGap, 5, fitScale),
              }
            : null,
          state === "correct" && styles.correct,
          state === "wrong" && styles.wrong,
          pressed && !off && (compact ? styles.tileFeedActive : { borderColor: colors.lime }),
        ]}
      >
        <Text
          style={[
            feedCard.option,
            compact && feedCard.optionCompact,
            styles.tileLabel,
            compact && styles.tileLabelFeed,
            { fontFamily: compact ? ui.displayMedium : ui.bodyBold, includeFontPadding: false },
            compact && { color: feedSpec.text },
            (state === "correct" || state === "wrong") && { color: colors.ink },
          ]}
          numberOfLines={2}
          adjustsFontSizeToFit
        >
          {emoji ? `${emoji}  ` : ""}
          {label}
        </Text>
        {state === "correct" ? (
          <Text style={styles.mark}>✓</Text>
        ) : state === "wrong" ? (
          <Text style={styles.mark}>✕</Text>
        ) : compact ? (
          <View style={styles.radio} />
        ) : null}
      </Pressable>
    </Animated.View>
  );
}

/** Square-ish card for grid layouts: big emoji and/or a label. */
export function GridTile({
  label,
  emoji,
  alt,
  state = "idle",
  disabled,
  onPress,
  size,
  index,
}: {
  label: string;
  emoji?: string;
  alt?: string;
  state?: TileState;
  disabled?: boolean;
  onPress: () => void;
  size: number;
  index?: number;
}) {
  const scale = useSharedValue(1);
  const anim = useAnimatedStyle(() => ({ transform: [{ scale: scale.value }] }));
  const off = disabled || state === "eliminated";
  const emojiOnly = !!emoji && !label;
  return (
    <Animated.View
      entering={prefersReducedMotion() ? undefined : FadeInDown.delay((index ?? 0) * 30).duration(200)}
      style={[anim, { width: size }, state === "eliminated" && { opacity: 0.2 }, state === "dim" && { opacity: 0.55 }]}
    >
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={label || alt || emoji}
        accessibilityState={{ disabled: off, selected: state === "correct" }}
        disabled={off}
        onPress={() => {
          if (!prefersReducedMotion()) scale.value = withSequence(withTiming(0.93, { duration: 60 }), withSpring(1));
          feedback("tap");
          onPress();
        }}
        style={({ pressed }) => [
          styles.gridTile,
          { height: emojiOnly ? size : Math.max(72, size * 0.72) },
          state === "correct" && styles.correct,
          state === "wrong" && styles.wrong,
          pressed && !off && { borderColor: colors.lime },
        ]}
      >
        {emoji ? <Text style={{ fontSize: emojiOnly ? Math.min(56, size * 0.5) : 30, lineHeight: emojiOnly ? Math.min(66, size * 0.6) : 36 }}>{emoji}</Text> : null}
        {label ? (
          <Text
            style={[type.bodySm, styles.gridLabel, (state === "correct" || state === "wrong") && { color: colors.ink }]}
            numberOfLines={2}
            adjustsFontSizeToFit
          >
            {label}
          </Text>
        ) : null}
      </Pressable>
    </Animated.View>
  );
}

export type HintPrices = {
  engine: string;
  coinText: (cost: number) => string;
};

export const HintPriceContext = createContext<HintPrices | null>(null);

function HintChip({
  hint,
  tag,
  paid,
  onHint,
}: {
  hint: Hint;
  tag: string | null;
  paid: boolean;
  onHint: (id: string) => void;
}) {
  const { language } = useLanguage();
  const label = localizeChrome(hint.label, language);
  const scale = useSharedValue(1);
  const flash = useSharedValue(0);
  const reduced = prefersReducedMotion();
  const anim = useAnimatedStyle(() => ({
    transform: [{ scale: scale.value }],
    borderColor: interpolateColor(flash.value, [0, 1], [colors.line, colors.lime]),
    backgroundColor: interpolateColor(flash.value, [0, 1], [colors.card, colors.limeFill]),
  }));

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={tag ? `${label}, ${tag}` : `${label}${hint.cost ? `, costs ${hint.cost} points` : ""}`}
      hitSlop={10}
      style={styles.hintPressable}
      android_ripple={{ color: "rgba(198,255,61,0.28)" }}
      onPressIn={() => {
        if (reduced) return;
        scale.value = withTiming(0.94, { duration: 70 });
        flash.value = withTiming(1, { duration: 70 });
      }}
      onPressOut={() => {
        if (reduced) return;
        scale.value = withSpring(1, { damping: 14, stiffness: 280 });
        flash.value = withTiming(0, { duration: 280 });
      }}
      onPress={() => {
        feedback("tap");
        onHint(hint.id);
      }}
    >
      <Animated.View style={[styles.hint, anim]}>
        <Text
          style={[type.metadata, styles.hintLabel, { color: colors.paper, fontFamily: fonts.bodyBold }]}
          numberOfLines={1}
          adjustsFontSizeToFit
          minimumFontScale={0.85}
        >
          💡 {label}
          {tag ? <Text style={{ color: paid ? colors.lilac : colors.lime }}>{`  ${tag}`}</Text> : null}
          {!tag && hint.cost ? <Text style={{ color: colors.lilac }}>{`  −${hint.cost}`}</Text> : null}
        </Text>
      </Animated.View>
    </Pressable>
  );
}

export function HintBar({ hints, onHint }: { hints: Hint[]; onHint: (id: string) => void }) {
  const prices = useContext(HintPriceContext);
  if (!hints.length) return null;
  return (
    <View style={styles.hintRow}>
      {hints.map((h) => {
        const coinCost = prices ? hintCoinCost(prices.engine, h.id) : null;
        const tag = prices && coinCost != null ? prices.coinText(coinCost) : null;
        const paid = tag != null;
        return <HintChip key={h.id} hint={h} tag={tag} paid={paid} onHint={onHint} />;
      })}
    </View>
  );
}

export type ClueView = { kind: "emoji" | "text" | "image"; value: string; alt?: string; credit?: MediaCredit };

function ClueCredit({ url, credit }: { url: string; credit: MediaCredit }) {
  const credits = useImageCredits();
  const attribution = imageAttribution(credit);
  if (!attribution) return null;
  return (
    <>
      <MomentImageCredit links={[{ ...attribution, urls: [url] }]} copy={credits.copy} onPress={() => credits.openOne(attribution)} />
      {credits.sheet}
    </>
  );
}

/** Emoji/image hero plus progressively revealed text clues. */
export function ClueCard({
  clues,
  revealed,
  resolveAsset,
  compact,
  fitScale = 1,
}: {
  clues: ClueView[];
  revealed: number;
  resolveAsset: (u: string) => string;
  /** Feed card: shorter clue block so options fit without scrolling. */
  compact?: boolean;
  /** Feed quiz: lower values shrink the clue block so it fits short screens. */
  fitScale?: number;
}) {
  const visible = clues.slice(0, Math.max(1, revealed));
  const hero = visible.find((c) => c.kind !== "text");
  const texts = visible.filter((c) => c.kind === "text");
  const emojiGlyphs = hero?.kind === "emoji" ? emojiGraphemes(hero.value).length : 0;
  const emojiSize =
    hero?.kind === "emoji"
      ? compact
        ? emojiGlyphs <= 2
          ? 52
          : emojiGlyphs <= 4
            ? 44
            : 34
        : emojiGlyphs <= 2
          ? 96
          : emojiGlyphs <= 4
            ? 72
            : 52
      : 0;
  const fittedEmoji = compact && fitScale < 1 ? Math.round(emojiSize * Math.max(0.62, fitScale)) : emojiSize;
  const pulse = useSharedValue(1);
  useEffect(() => {
    if (!compact || prefersReducedMotion()) {
      pulse.value = 1;
      return;
    }
    pulse.value = withRepeat(
      withSequence(
        withTiming(1.03, { duration: 1200, easing: Easing.inOut(Easing.ease) }),
        withTiming(1, { duration: 1200, easing: Easing.inOut(Easing.ease) }),
      ),
      -1,
      false,
    );
  }, [compact, pulse]);
  const pulseStyle = useAnimatedStyle(() => ({ transform: [{ scale: pulse.value }] }));

  return (
    <Animated.View
      style={[
        styles.clueCard,
        compact && styles.clueCardCompact,
        compact && fitScale < 1
          ? {
              paddingVertical: fitDimension(20, 8, fitScale),
              minHeight: fitDimension(96, 64, fitScale),
            }
          : null,
        compact && pulseStyle,
      ]}
    >
      {hero?.kind === "emoji" ? (
        <View
          style={styles.emojiRow}
          accessible
          accessibilityLabel="Emoji clue"
          accessibilityValue={{ text: hero.value }}
        >
          {emojiGraphemes(hero.value).map((glyph, index) => (
            <Text
              key={`${index}-${glyph}`}
              allowFontScaling={false}
              style={{
                fontSize: fittedEmoji,
                lineHeight: fittedEmoji * 1.35,
                textAlign: "center",
                includeFontPadding: true,
                paddingHorizontal: 2,
              }}
            >
              {glyph}
            </Text>
          ))}
        </View>
      ) : hero?.kind === "image" ? (
        <>
          <Image
            source={{ uri: resolveAsset(hero.value) }}
            style={[
              styles.clueImage,
              compact && fitScale < 1 ? { maxHeight: fitDimension(180, 96, fitScale) } : null,
            ]}
            resizeMode="contain"
            accessibilityLabel={hero.alt ?? "Image clue"}
          />
          {hero.credit ? <ClueCredit url={hero.value} credit={hero.credit} /> : null}
        </>
      ) : null}
      {texts.map((c, i) => (
        <Animated.View key={`${i}-${c.value}`} entering={prefersReducedMotion() ? undefined : FadeInDown.duration(260)} style={styles.clueLine}>
          <Text style={[compact ? type.bodySm : type.bodyLg, { color: colors.paper, textAlign: "center" }]}>{c.value}</Text>
        </Animated.View>
      ))}
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  optionSlot: {
    width: "100%",
    flexShrink: 0,
    alignSelf: "stretch",
  },
  tile: {
    minHeight: 56,
    backgroundColor: colors.cardAlt,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.md,
    paddingVertical: 14,
    paddingHorizontal: spacing.margin,
    marginBottom: spacing.sm,
    flexDirection: "row",
    alignItems: "center",
  },
  tileCompact: {
    minHeight: FEED_CHROME.optionMinHeight,
    paddingVertical: FEED_CHROME.optionPadV,
    paddingHorizontal: FEED_CHROME.optionPadH,
    marginBottom: FEED_CHROME.optionGap,
  },
  tileFeed: {
    backgroundColor: feedSpec.well,
    borderColor: feedSpec.wellBorder,
    borderRadius: FEED_CHROME.optionRadius,
    borderWidth: 1,
  },
  tileFeedActive: {
    borderColor: feedSpec.lime,
    borderWidth: 1.5,
  },
  tileLabelFeed: { textAlign: "left" },
  radio: {
    width: 18,
    height: 18,
    borderRadius: 9,
    borderWidth: 2,
    borderColor: "rgba(255,255,255,0.25)",
    backgroundColor: "transparent",
    marginLeft: spacing.sm,
  },
  correct: { backgroundColor: colors.lime, borderColor: colors.lime },
  wrong: { backgroundColor: colors.pink, borderColor: colors.pink },
  tileLabel: { color: colors.paper, flex: 1 },
  mark: { color: colors.ink, fontSize: 18, fontWeight: "700", marginLeft: spacing.sm },
  gridTile: {
    backgroundColor: colors.cardAlt,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.md,
    alignItems: "center",
    justifyContent: "center",
    padding: 6,
    gap: 2,
  },
  gridLabel: { color: colors.paper, fontFamily: fonts.bodyBold, textAlign: "center" },
  hintRow: { flexDirection: "row", justifyContent: "center", alignItems: "center", flexShrink: 0, gap: spacing.sm, marginTop: spacing.xs },
  hintPressable: { borderRadius: radius.pill, overflow: "hidden", flexShrink: 1, maxWidth: "48%" },
  hint: {
    minHeight: 44,
    justifyContent: "center",
    alignItems: "center",
    paddingHorizontal: 14,
    paddingVertical: 10,
    borderRadius: radius.pill,
    borderWidth: 1.5,
    borderColor: colors.line,
    backgroundColor: colors.card,
  },
  hintLabel: { lineHeight: 18, textAlign: "center", includeFontPadding: false },
  clueCard: {
    backgroundColor: colors.card,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.line,
    padding: spacing.lg,
    alignItems: "center",
    justifyContent: "center",
    minHeight: 160,
    gap: spacing.sm,
  },
  clueCardCompact: {
    paddingVertical: 20,
    paddingHorizontal: 16,
    minHeight: 96,
    gap: spacing.xs,
    backgroundColor: feedSpec.well,
    borderColor: feedSpec.wellBorder,
    borderWidth: 1,
    borderRadius: 16,
  },
  clueImage: { width: "100%", aspectRatio: 16 / 10, borderRadius: radius.md },
  emojiRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    flexWrap: "nowrap",
    overflow: "visible",
    alignSelf: "stretch",
  },
  clueLine: { paddingVertical: 2 },
});
