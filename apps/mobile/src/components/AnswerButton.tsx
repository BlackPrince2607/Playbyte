import * as Haptics from "expo-haptics";
import { useEffect, useState } from "react";
import { Image, Pressable, StyleSheet, Text, View } from "react-native";
import Animated, {
  Easing,
  useAnimatedStyle,
  useSharedValue,
  withSpring,
  withTiming,
} from "react-native-reanimated";
import { prefersReducedMotion } from "../game/ui/feedback";
import { colors, radius, spacing } from "../theme/colors";
import { fonts, type } from "../theme/typography";

type Props = {
  label?: string | null;
  imageUrl?: string | null;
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
};

export function AnswerButton({
  label,
  imageUrl,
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
}: Props) {
  const fillColor = incorrect ? colors.pinkFill : selected || correct ? colors.limeFill : colors.pinkFill;
  const borderSelected = (selected && !incorrect) || correct;
  const scale = useSharedValue(1);
  const fillWidth = useSharedValue(0);
  const reduced = prefersReducedMotion();
  const [imageFailed, setImageFailed] = useState(false);
  const showRadio = !tile && percent == null;

  useEffect(() => {
    setImageFailed(false);
  }, [imageUrl]);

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

  const showImage = Boolean(imageUrl) && !imageFailed;
  const showPercent = percent != null;
  const labelText = `${emoji ? `${emoji} ` : ""}${label ?? ""}`.trim();
  // Always keep a results strip for image tiles so % / ✓ never get clipped under the square meme.
  const showMetaRow = Boolean(labelText) || showCheck || showPercent || showRadio;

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
          tile ? styles.tile : compact ? styles.compact : null,
          borderSelected && styles.selected,
          incorrect && styles.incorrect,
          borderSelected && !showPercent && styles.selectedSoft,
          pressStyle,
        ]}
      >
        {showPercent && percent > 0 ? <Animated.View style={[styles.fill, fillStyle]} /> : null}
        {showImage ? (
          <Image
            source={{ uri: imageUrl! }}
            style={tile ? styles.tileImage : styles.image}
            resizeMode="contain"
            onError={() => setImageFailed(true)}
          />
        ) : null}
        {showMetaRow ? (
          <View style={styles.row}>
            <Text
              style={[
                tile ? type.bodyLg : styles.optionLabel,
                compact && styles.labelCompact,
                { fontFamily: fonts.bodyBold },
              ]}
              numberOfLines={2}
              ellipsizeMode="tail"
            >
              {labelText}
            </Text>
            <View style={styles.trailing}>
              {showCheck && !showRadio ? <Text style={styles.check}>✓</Text> : null}
              {showPercent ? (
                <Text style={[type.statsSm, { color: colors.lime, fontFamily: fonts.mono }]}>{percent}%</Text>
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
    backgroundColor: colors.cardAlt,
    borderWidth: 1.5,
    borderColor: "rgba(245, 240, 255, 0.14)",
    borderRadius: 16,
    paddingVertical: 20,
    paddingHorizontal: 24,
    overflow: "hidden",
    minHeight: 64,
    flexShrink: 0,
    justifyContent: "center",
  },
  compact: { paddingVertical: 16, minHeight: 56, paddingHorizontal: 18 },
  tile: {
    flex: 1,
    marginBottom: 0,
    padding: spacing.sm,
    justifyContent: "flex-start",
    minHeight: 140,
    flexShrink: 0,
    backgroundColor: colors.cardAlt,
  },
  selected: { borderColor: colors.lime, borderWidth: 2 },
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
  optionLabel: {
    color: colors.paper,
    flex: 1,
    fontSize: 18,
    lineHeight: 24,
    fontWeight: "600",
  },
  labelCompact: { fontSize: 16, lineHeight: 22 },
  trailing: { flexDirection: "row", alignItems: "center", gap: 6 },
  check: { color: colors.lime, fontSize: 18, fontWeight: "700" },
  radio: {
    width: 20,
    height: 20,
    borderRadius: 10,
    borderWidth: 2,
    borderColor: "rgba(255,255,255,0.25)",
    backgroundColor: "transparent",
  },
  radioOn: {
    borderColor: colors.lime,
    backgroundColor: colors.lime,
  },
});
