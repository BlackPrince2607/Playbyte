import Ionicons from "@expo/vector-icons/Ionicons";
import { useEffect, useState } from "react";
import { Image, StyleSheet, Text, View } from "react-native";
import Animated, {
  useAnimatedStyle,
  useSharedValue,
  withRepeat,
  withSequence,
  withTiming,
} from "react-native-reanimated";
import { prefersReducedMotion } from "../game/ui/feedback";
import { colors } from "../theme/colors";
import { fonts, type } from "../theme/typography";

function formatClock(totalSec: number): string {
  const s = Math.max(0, Math.floor(totalSec));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, "0")}`;
}

const WORDMARK = require("../../assets/maja-wordmark.png");
/** Width / height of the wordmark artwork. */
const WORDMARK_RATIO = 480 / 215;
const HEIGHTS = { sm: 22, md: 30, lg: 48 } as const;

/** The light wordmark, drawn for the app's dark surfaces. */
export function MajaLogo({ size = "md" }: { size?: keyof typeof HEIGHTS }) {
  const height = HEIGHTS[size];
  return (
    <Image
      source={WORDMARK}
      style={{ height, width: height * WORDMARK_RATIO }}
      resizeMode="contain"
      accessibilityRole="header"
      accessibilityLabel="Maja"
    />
  );
}

export function LivePill({ count, label }: { count?: number; label?: string }) {
  const pulse = useSharedValue(1);

  useEffect(() => {
    if (prefersReducedMotion()) return;
    pulse.value = withRepeat(
      withSequence(withTiming(0.45, { duration: 700 }), withTiming(1, { duration: 700 })),
      -1,
      false,
    );
  }, [pulse]);

  const dotStyle = useAnimatedStyle(() => ({
    opacity: pulse.value,
    transform: [{ scale: 0.85 + pulse.value * 0.15 }],
  }));

  return (
    <View style={styles.pill}>
      <Animated.View style={[styles.dot, dotStyle]} />
      <Text style={[type.statsSm, { color: colors.lime, fontSize: 10, letterSpacing: 0.8 }]}>
        {label ?? (count !== undefined ? `${count} PLAYING NOW` : "LIVE")}
      </Text>
    </View>
  );
}

/** Editorial clock pill — count-up `m:ss`. Pass `seconds` to drive it from play elapsed. */
export function TimerPill({
  active,
  resetKey,
  seconds,
  accent = colors.lime,
}: {
  active: boolean;
  resetKey?: string;
  /** When set, shows this value instead of an internal view timer. */
  seconds?: number;
  accent?: string;
}) {
  const [secs, setSecs] = useState(0);
  const controlled = seconds !== undefined;
  const display = controlled ? Math.max(0, Math.floor(seconds)) : secs;

  useEffect(() => {
    if (controlled) return;
    setSecs(0);
    if (!active) return;
    const id = setInterval(() => setSecs((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, [active, resetKey, controlled]);

  return (
    <View style={styles.timerPill} accessibilityLabel={`Timer ${formatClock(display)}`}>
      <Ionicons name="time-outline" size={14} color={accent} />
      <Text style={[styles.timerText, { color: accent, fontFamily: fonts.bodyMedium }]}>{formatClock(display)}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  pill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    backgroundColor: "rgba(33, 21, 64, 0.9)",
    borderRadius: 999,
    borderWidth: 1,
    borderColor: colors.line,
    paddingHorizontal: 10,
    paddingVertical: 4,
  },
  dot: {
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: colors.lime,
  },
  timerPill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    backgroundColor: "rgba(33, 21, 64, 0.9)",
    borderRadius: 999,
    borderWidth: 1,
    borderColor: colors.line,
    paddingHorizontal: 12,
    paddingVertical: 6,
  },
  timerText: {
    fontSize: 12,
    lineHeight: 16,
    fontWeight: "500",
    fontVariant: ["tabular-nums"],
  },
});
