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
import { MEDIA_RADIUS, resolveImage, TILE, tileFit, type TileLayout } from "../lib/momentImage";
import { MomentImage, MomentImageFallback } from "./MomentImage";
import { colors, feedSpec, radius, spacing } from "../theme/colors";
import { feedCard, fonts } from "../theme/typography";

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
  /** Grid tile. Every tile on a card shares one layout, so all images have the same size. */
  tile?: TileLayout | null;
  onImageFailed?: (url: string) => void;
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
  onImageFailed,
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
  const showPercent = percent != null;
  const labelText = `${emoji ? `${emoji} ` : ""}${label ?? ""}`.trim();
  // Keep a non-empty Text child so RN layout stays stable when displayCopy strips wrong-script labels.
  const showMetaRow = Boolean(labelText) || showCheck || showPercent || showRadio;
  const visibleLabel = labelText || " ";
  const spoken = labelText || (tile ? image?.alt ?? "" : "");
  const tileImage = tile ? { width: tile.imageWidth, height: tile.imageHeight } : null;
  const tileBox = tile && !tile.stacked ? { width: tile.imageWidth + 2 * (TILE.pad + TILE.border) } : null;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={
        showPercent && spoken ? `${spoken}, ${percent}%` : spoken || (showPercent ? `${percent}%` : undefined)
      }
      accessibilityState={tile ? { selected: Boolean(selected), disabled: Boolean(disabled) } : undefined}
      disabled={disabled}
      style={tile ? tileBox ?? styles.tilePressable : undefined}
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
          tile?.stacked && styles.tileStacked,
          borderSelected && styles.selected,
          incorrect && styles.incorrect,
          borderSelected && !showPercent && styles.selectedSoft,
          tile && styles.tileBorder,
          pressStyle,
        ]}
      >
        {showPercent && percent > 0 && !tile?.stacked ? <Animated.View style={[styles.fill, fillStyle]} /> : null}
        {showPercent && percent > 0 && tile?.stacked ? (
          // Beside the photo, where the vote bar stays visible.
          <View style={[styles.stackFill, { left: tile.imageWidth }]}>
            <Animated.View style={[styles.fill, fillStyle]} />
          </View>
        ) : null}
        {tile && tileImage ? (
          <>
            <View style={[styles.tileFrame, tile?.stacked && styles.tileFrameStacked, tileImage]}>
              {image ? (
                <MomentImage
                  image={{ ...image, fit: tileFit(image, tile) }}
                  style={[styles.tileImage, tileImage]}
                  fallbackIcon={fallbackIcon}
                  onFailed={onImageFailed}
                />
              ) : (
                <MomentImageFallback icon={fallbackIcon} style={[styles.tileImage, tileImage]} />
              )}
              {/* Results sit over the picture so the name keeps its full width after answering. */}
              {showCheck || showPercent ? (
                <View style={styles.tileBadge} pointerEvents="none">
                  {showCheck ? <Text style={styles.tileCheck} allowFontScaling={false}>✓</Text> : null}
                  {showPercent ? (
                    <Text
                      style={[feedCard.percent, { color: incorrect ? colors.pinkSoft : colors.lime, fontFamily: fonts.mono }]}
                      allowFontScaling={false}
                    >
                      {percent}%
                    </Text>
                  ) : null}
                </View>
              ) : null}
            </View>
            <Text
              style={[styles.tileLabel, tile.stacked && styles.tileLabelStacked, { fontSize: tile.labelFontSize, lineHeight: tile.labelLineHeight, fontFamily: ui.displayMedium }]}
              numberOfLines={tile.labelLines}
              ellipsizeMode="tail"
              maxFontSizeMultiplier={TILE.maxFontScale}
            >
              {visibleLabel}
            </Text>
          </>
        ) : (
          <>
            {image ? <MomentImage image={image} style={styles.image} fallbackIcon={fallbackIcon} /> : null}
            {showMetaRow ? (
              <View style={styles.row}>
                <Text
                  style={[
                    styles.optionLabel,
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
          </>
        )}
      </Animated.View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  tilePressable: { flex: 1, minWidth: 0 },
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
  // Grows to the height of its row. Axis padding is set because it outranks `padding`.
  tile: {
    flexGrow: 1,
    marginBottom: 0,
    paddingVertical: TILE.pad,
    paddingHorizontal: TILE.pad,
    alignItems: "center",
    justifyContent: "flex-start",
    minHeight: 0,
    flexShrink: 0,
    borderRadius: MEDIA_RADIUS,
    borderColor: feedSpec.helperBorder,
    backgroundColor: colors.cardAlt,
  },
  tileStacked: { flexDirection: "row", alignItems: "center" },
  tileBorder: { borderWidth: TILE.border },
  selected: { borderColor: feedSpec.lime, borderWidth: 1.5 },
  selectedSoft: {
    backgroundColor: colors.limeGlow,
    shadowColor: colors.lime,
    shadowOpacity: 0.2,
    shadowRadius: 16,
    shadowOffset: { width: 0, height: 0 },
  },
  incorrect: { borderColor: colors.pink, borderWidth: 2 },
  stackFill: { position: "absolute", top: 0, bottom: 0, right: 0 },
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
  // Fixed size from `tileLayout`: a wrapped name can never take height from the picture.
  tileFrame: { flexGrow: 0, flexShrink: 0, marginBottom: TILE.labelGap },
  tileFrameStacked: { marginBottom: 0 },
  // The tile's own rounded corners clip the photo.
  tileImage: {
    flexGrow: 0,
    flexShrink: 0,
    borderRadius: 0,
    backgroundColor: colors.ink,
  },
  tileBadge: {
    position: "absolute",
    right: 6,
    bottom: 6,
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.xs,
    paddingHorizontal: spacing.sm,
    paddingVertical: 3,
    borderRadius: radius.pill,
    backgroundColor: "rgba(26, 15, 46, 0.86)",
  },
  tileCheck: { ...feedCard.percent, color: colors.lime, fontWeight: "700" },
  row: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    gap: spacing.sm,
    flexGrow: 0,
    flexShrink: 0,
    minHeight: 24,
  },
  tileLabel: {
    ...feedCard.option,
    color: feedSpec.text,
    alignSelf: "stretch",
    textAlign: "center",
    flexShrink: 0,
    paddingHorizontal: TILE.labelPadH,
    marginBottom: TILE.labelPadBottom,
  },
  tileLabelStacked: { flex: 1, minWidth: 0, alignSelf: "center", textAlign: "left", paddingHorizontal: 12, marginBottom: 0 },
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
