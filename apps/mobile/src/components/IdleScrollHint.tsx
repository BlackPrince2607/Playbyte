import Ionicons from "@expo/vector-icons/Ionicons";
import { useEffect } from "react";
import { StyleSheet, Text, View } from "react-native";
import Animated, {
  Easing,
  FadeInDown,
  FadeOutDown,
  useAnimatedStyle,
  useSharedValue,
  withRepeat,
  withSequence,
  withTiming,
} from "react-native-reanimated";
import { prefersReducedMotion } from "../game/ui/feedback";
import { useLanguage } from "../context/LanguageContext";
import { colors, radius, spacing } from "../theme/colors";
import { type } from "../theme/typography";

/**
 * Soft coach mark when the player parks on a card too long.
 * Touches pass through so they can swipe without dismissing via a button.
 */
export function IdleScrollHint() {
  const { t, fonts: ui } = useLanguage();
  const bob = useSharedValue(0);

  useEffect(() => {
    if (prefersReducedMotion()) return;
    bob.value = withRepeat(
      withSequence(
        withTiming(1, { duration: 700, easing: Easing.out(Easing.cubic) }),
        withTiming(0, { duration: 700, easing: Easing.in(Easing.cubic) }),
      ),
      -1,
    );
  }, [bob]);

  const chevronStyle = useAnimatedStyle(() => ({
    transform: [{ translateY: -10 * bob.value }],
    opacity: 0.55 + 0.45 * (1 - bob.value),
  }));

  return (
    <Animated.View
      entering={FadeInDown.duration(280)}
      exiting={FadeOutDown.duration(180)}
      pointerEvents="none"
      style={styles.wrap}
      accessibilityRole="text"
      accessibilityLabel={t("idleScrollHint")}
    >
      <View style={styles.pill}>
        <Animated.View style={chevronStyle}>
          <Ionicons name="chevron-up" size={18} color={colors.lime} />
        </Animated.View>
        <Text style={[type.micro, styles.label, { fontFamily: ui.bodyBold }]}>{t("idleScrollHint")}</Text>
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: spacing.lg,
    alignItems: "center",
    zIndex: 30,
  },
  pill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: spacing.md,
    paddingVertical: 10,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: "rgba(198,255,61,0.28)",
    backgroundColor: "rgba(21,14,43,0.88)",
  },
  label: { color: colors.paper, letterSpacing: 0.3 },
});
