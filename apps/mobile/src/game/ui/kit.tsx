/** Shared game UI building blocks (answer tiles, hint bar, clue card) used across engine views. */
import React, { createContext, useContext } from "react";
import { Image, Pressable, StyleSheet, Text, View } from "react-native";
import Animated, {
  FadeInDown,
  interpolateColor,
  useAnimatedStyle,
  useSharedValue,
  withSequence,
  withSpring,
  withTiming,
} from "react-native-reanimated";
import { useLanguage } from "../../context/LanguageContext";
import { localizeChrome } from "../../i18n/chrome";
import { colors, radius, spacing } from "../../theme/colors";
import { feedCard, fonts, type } from "../../theme/typography";
import { hintCoinCost } from "../../lib/economy";
import type { Hint } from "../core/types";
import { feedback, prefersReducedMotion } from "./feedback";

export type TileState = "idle" | "correct" | "wrong" | "dim" | "eliminated";

export function OptionTile({
  label,
  emoji,
  state = "idle",
  disabled,
  onPress,
  index,
  compact,
}: {
  label: string;
  emoji?: string;
  state?: TileState;
  disabled?: boolean;
  onPress: () => void;
  index?: number;
  /** Feed card: shorter tiles so the page fits without scrolling. */
  compact?: boolean;
}) {
  const { fonts: ui } = useLanguage();
  const scale = useSharedValue(1);
  const anim = useAnimatedStyle(() => ({ transform: [{ scale: scale.value }] }));
  const off = disabled || state === "eliminated";
  return (
    <Animated.View
      entering={prefersReducedMotion() ? undefined : FadeInDown.delay((index ?? 0) * 45).duration(220)}
      style={[anim, state === "eliminated" && { opacity: 0.25 }, state === "dim" && { opacity: 0.55 }]}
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
          state === "correct" && styles.correct,
          state === "wrong" && styles.wrong,
          pressed && !off && { borderColor: colors.lime },
        ]}
      >
        <Text
          style={[
            feedCard.option,
            compact && feedCard.optionCompact,
            styles.tileLabel,
            { fontFamily: ui.bodyBold },
            (state === "correct" || state === "wrong") && { color: colors.ink },
          ]}
          numberOfLines={2}
          adjustsFontSizeToFit
        >
          {emoji ? `${emoji}  ` : ""}
          {label}
        </Text>
        {state === "correct" ? <Text style={styles.mark}>✓</Text> : state === "wrong" ? <Text style={styles.mark}>✕</Text> : null}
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
  freeLeft: number;
  freeText: string;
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
        <Text style={[type.metadata, { color: colors.paper, fontFamily: fonts.bodyBold }]}>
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
        const tag =
          prices && coinCost != null ? (prices.freeLeft > 0 ? prices.freeText : prices.coinText(coinCost)) : null;
        const paid = tag != null && tag !== prices?.freeText;
        return <HintChip key={h.id} hint={h} tag={tag} paid={paid} onHint={onHint} />;
      })}
    </View>
  );
}

export type ClueView = { kind: "emoji" | "text" | "image"; value: string; alt?: string };

/** Emoji/image hero plus progressively revealed text clues. */
export function ClueCard({
  clues,
  revealed,
  resolveAsset,
  compact,
}: {
  clues: ClueView[];
  revealed: number;
  resolveAsset: (u: string) => string;
  /** Feed card: shorter clue block so options fit without scrolling. */
  compact?: boolean;
}) {
  const visible = clues.slice(0, Math.max(1, revealed));
  const hero = visible.find((c) => c.kind !== "text");
  const texts = visible.filter((c) => c.kind === "text");
  const emojiSize =
    hero?.kind === "emoji"
      ? compact
        ? [...hero.value].length <= 2
          ? 56
          : [...hero.value].length <= 4
            ? 44
            : 36
        : [...hero.value].length <= 2
          ? 96
          : [...hero.value].length <= 4
            ? 72
            : 52
      : 0;
  return (
    <View style={[styles.clueCard, compact && styles.clueCardCompact]}>
      {hero?.kind === "emoji" ? (
        <Text style={{ fontSize: emojiSize, lineHeight: emojiSize * 1.2, textAlign: "center" }} accessibilityLabel="Emoji clue">
          {hero.value}
        </Text>
      ) : hero?.kind === "image" ? (
        <Image source={{ uri: resolveAsset(hero.value) }} style={styles.clueImage} resizeMode="contain" accessibilityLabel={hero.alt ?? "Image clue"} />
      ) : null}
      {texts.map((c, i) => (
        <Animated.View key={`${i}-${c.value}`} entering={prefersReducedMotion() ? undefined : FadeInDown.duration(260)} style={styles.clueLine}>
          <Text style={[compact ? type.bodySm : type.bodyLg, { color: colors.paper, textAlign: "center" }]}>{c.value}</Text>
        </Animated.View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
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
    minHeight: 44,
    paddingVertical: 10,
    marginBottom: spacing.xs,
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
  hintRow: { flexDirection: "row", justifyContent: "center", gap: spacing.sm, marginTop: spacing.xs },
  hintPressable: { borderRadius: radius.pill, overflow: "hidden" },
  hint: {
    minHeight: 40,
    justifyContent: "center",
    alignItems: "center",
    paddingHorizontal: 16,
    paddingVertical: 8,
    borderRadius: radius.pill,
    borderWidth: 1.5,
    borderColor: colors.line,
    backgroundColor: colors.card,
  },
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
    padding: spacing.sm,
    minHeight: 72,
    gap: spacing.xs,
  },
  clueImage: { width: "100%", aspectRatio: 16 / 10, borderRadius: radius.md },
  clueLine: { paddingVertical: 2 },
});
