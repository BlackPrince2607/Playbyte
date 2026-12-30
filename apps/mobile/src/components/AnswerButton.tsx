import * as Haptics from "expo-haptics";
import { useEffect } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withSpring,
  withTiming,
} from "react-native-reanimated";
import { useLanguage } from "../context/LanguageContext";
import { prefersReducedMotion } from "../game/ui/feedback";
import type { MomentImageMeta } from "../api";
import { FEED_CHROME } from "../lib/feedLayout";
import { resolveImage } from "../lib/momentImage";
import { MomentImage, MomentImageFallback } from "./MomentImage";
import { colors, feedSpec, radius, spacing } from "../theme/colors";
import { feedCard, fonts, type } from "../theme/typography";

type Props = {
  label?: string | null;
  imageUrl?: string | null;
  imageMeta?: MomentImageMeta | null;
  fallbackIcon?: string;
  percent?: number | null;
  selected?: boolean;
  correct?: boolean;
  incorrect?: boolean;
  disabled?: boolean;
  onPress?: () => void;
  emoji?: string;
  showCheck?: boolean;
  /** Grid tile that stretches to its cell; the image keeps a real square size. */
  tile?: boolean;
  /** Tighter padding when many text answers share the card. */
  compact?: boolean;
  /** Tightest padding, for short screens that also show a picture. */
  dense?: boolean;
};

export function AnswerButton({
  label,
  imageUrl,
  imageMeta,
  fallbackIcon = "✨",
  percent,
  selected,
  correct,
  incorrect,
  disabled,
  onPress,
  emoji,
  showCheck,
  tile,
  compact,
  dense,
}: Props) {
  const { fonts: ui } = useLanguage();
  const fillColor = incorrect ? colors.pinkFill : selected || correct ? colors.limeFill : colors.pinkFill;
  const borderSelected = (selected && !incorrect) || correct;
  const scale = useSharedValue(1);
  const fillWidth = useSharedValue(0);
  const reduced = prefersReducedMotion();
  const showRadio = !tile && percent == null;

  useEffect(() => {
    // Only paint the crowd bar from real percents — never fake a full fill on select.
    const target = percent != null && percent > 0 ? Math.min(100, percent) : 0;
    fillWidth.value = reduced ? target : withTiming(target, { duration: 420, easing: Easing.out(Easing.cubic) });
  }, [percent, fillWidth, reduced]);

  const pressStyle = useAnimatedStyle(() => ({ transform: [{ scale: scale.value }] }));
  const fillStyle = useAnimatedStyle(() => ({
    width: `${fillWidth.value}%`,
    backgroundColor: fillColor,
  }));

  const image = resolveImage(imageUrl, imageMeta);
  const imageStyle = tile ? styles.tileImage : styles.image;
  const showPercent = percent != null;
  const labelText = `${emoji ? `${emoji} ` : ""}${label ?? ""}`.trim();
  // Always keep a results strip for image tiles so % / ✓ never get clipped under the square meme.
  // Keep a non-empty Text child so RN layout stays stable when displayCopy strips wrong-script labels.
  const showMetaRow = Boolean(labelText) || showCheck || showPercent || showRadio;
  const visibleLabel = labelText || " ";

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={
        showPercent && labelText ? `${labelText}, ${percent}%` : labelText || (showPercent ? `${percent}%` : undefined)
      }
      disabled={disabled}
      style={tile ? styles.tilePressable : undefined}
      onPressIn={() => {
        if (disabled || reduced) return;
        scale.value = withTiming(0.98, { duration: 70 });
      }}
      onPressOut={() => {
        if (disabled || reduced) return;
        scale.value = withSpring(1, { damping: 14, stiffness: 280 });
      }}
      onPress={() => {
        if (disabled) return;
        void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
        onPress?.();
      }}
    >
      <Animated.View
        style={[
          styles.btn,
          tile ? styles.tile : dense ? styles.dense : compact ? styles.compact : null,
          borderSelected && styles.selected,
          incorrect && styles.incorrect,
          borderSelected && !showPercent && styles.selectedSoft,
          pressStyle,
        ]}
      >
        {showPercent && percent > 0 ? <Animated.View style={[styles.fill, fillStyle]} /> : null}
        {image ? (
          <MomentImage image={image} style={imageStyle} fallbackIcon={fallbackIcon} />
        ) : tile ? (
          <MomentImageFallback icon={fallbackIcon} style={imageStyle} />
        ) : null}
        {showMetaRow ? (
          <View style={styles.row}>
            <Text
              style={[
                tile ? [type.bodyLg, styles.tileLabel] : styles.optionLabel,
                compact && feedCard.optionCompact,
                { fontFamily: ui.displayMedium, color: feedSpec.text },
              ]}
              numberOfLines={2}
              ellipsizeMode="tail"
            >
              {visibleLabel}
            </Text>
            <View style={styles.trailing}>
              {showCheck && !showRadio ? <Text style={styles.check}>✓</Text> : null}
              {showPercent ? (
                <Text style={[feedCard.percent, { color: colors.lime, fontFamily: fonts.mono }]}>{percent}%</Text>
              ) : null}
              {showRadio ? <View style={[styles.radio, borderSelected && styles.radioOn]} /> : null}
            </View>
          </View>
        ) : null}
      </Animated.View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  tilePressable: { flex: 1 },
  btn: {
    backgroundColor: feedSpec.well,
    borderWidth: 1,
    borderColor: feedSpec.wellBorder,
    borderRadius: FEED_CHROME.optionRadius,
    paddingVertical: FEED_CHROME.optionPadV,
    paddingHorizontal: FEED_CHROME.optionPadH,
    overflow: "hidden",
    minHeight: FEED_CHROME.optionMinHeight,
    flexShrink: 0,
    justifyContent: "center",
  },
  compact: { paddingVertical: 12, minHeight: 48, paddingHorizontal: 16 },
  dense: { paddingVertical: 9, minHeight: 44, paddingHorizontal: 14 },
  tile: {
    flex: 1,
    marginBottom: 0,
    padding: spacing.sm,
    justifyContent: "flex-start",
    minHeight: 140,
    flexShrink: 0,
    backgroundColor: colors.cardAlt,
  },
  selected: { borderColor: feedSpec.lime, borderWidth: 1.5 },
  selectedSoft: {
    backgroundColor: colors.limeGlow,
    shadowColor: colors.lime,
    shadowOpacity: 0.2,
    shadowRadius: 16,
    shadowOffset: { width: 0, height: 0 },
  },
  incorrect: { borderColor: colors.pink, borderWidth: 2 },
  fill: {
    position: "absolute",
    left: 0,
    top: 0,
    bottom: 0,
  },
  image: {
    width: "100%",
    height: 120,
    borderRadius: radius.sm,
    marginBottom: spacing.sm,
    backgroundColor: colors.ink,
  },
  tileImage: {
    width: "100%",
    flex: 1,
    minHeight: 72,
    borderRadius: radius.sm,
    marginBottom: spacing.xs,
    backgroundColor: colors.ink,
  },
  row: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    gap: spacing.sm,
    flexGrow: 0,
    flexShrink: 0,
    minHeight: 24,
  },
  tileLabel: { flex: 1 },
  optionLabel: {
    color: colors.paper,
    flex: 1,
    ...feedCard.option,
  },
  trailing: { flexDirection: "row", alignItems: "center", gap: 6 },
  check: { color: colors.lime, fontSize: feedCard.option.fontSize, fontWeight: "700" },
  radio: {
    width: 18,
    height: 18,
    borderRadius: 9,
    borderWidth: 2,
    borderColor: "rgba(255,255,255,0.25)",
    backgroundColor: "transparent",
  },
  radioOn: {
    borderColor: colors.lime,
    backgroundColor: colors.lime,
  },
});
