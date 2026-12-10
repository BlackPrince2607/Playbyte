import Ionicons from "@expo/vector-icons/Ionicons";
import * as Haptics from "expo-haptics";
import type { ComponentProps } from "react";
import { useEffect } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";
import Animated, {
  useAnimatedStyle,
  useSharedValue,
  withSequence,
  withSpring,
  withTiming,
} from "react-native-reanimated";
import { formatCount } from "../api";
import { useLanguage } from "../context/LanguageContext";
import { prefersReducedMotion } from "../game/ui/feedback";
import { shareAppInvite } from "../lib/shareInvite";
import { colors, spacing } from "../theme/colors";
import { type } from "../theme/typography";

type Props = {
  likes: number;
  liked: boolean;
  onToggleLike: () => void;
  comments: number;
  onComments: () => void;
  shares: number;
  onShare?: () => void;
  shareDisabled?: boolean;
  shareLoading?: boolean;
  /** Opens friend challenge (friend picker / Compete duel). */
  onChallenge?: () => void;
  /** Optional crowd count shown on the right (+N playing). */
  playingCount?: number;
};

type Item = {
  key: string;
  icon: ComponentProps<typeof Ionicons>["name"];
  iconColor?: string;
  a11y: string;
  onPress?: () => void;
  disabled?: boolean;
  loading?: boolean;
  selected?: boolean;
};

/** Horizontal social actions under the feed card (icons + optional playing cluster). */
export function ActionRail({
  likes,
  liked,
  onToggleLike,
  comments,
  onComments,
  shares,
  onShare,
  shareDisabled,
  shareLoading,
  onChallenge,
  playingCount,
}: Props) {
  const { t } = useLanguage();
  const heartScale = useSharedValue(1);

  useEffect(() => {
    if (!liked || prefersReducedMotion()) return;
    heartScale.value = withSequence(
      withTiming(1.18, { duration: 90 }),
      withSpring(1, { damping: 10, stiffness: 260 }),
    );
  }, [liked, heartScale]);

  const heartStyle = useAnimatedStyle(() => ({ transform: [{ scale: heartScale.value }] }));

  const items: Item[] = [
    {
      key: "like",
      icon: liked ? "heart" : "heart-outline",
      iconColor: liked ? colors.pink : "rgba(255,255,255,0.8)",
      a11y: `${liked ? "Unlike" : "Like"}, ${likes} likes`,
      onPress: onToggleLike,
      selected: liked,
    },
    {
      key: "comment",
      icon: "chatbubble-outline",
      iconColor: "rgba(255,255,255,0.8)",
      a11y: `${t("comments")}, ${comments}`,
      onPress: onComments,
    },
    {
      key: "share",
      icon: "share-outline",
      iconColor: "rgba(255,255,255,0.8)",
      a11y: `Share, ${shares} shares`,
      onPress: onShare,
      disabled: !onShare || shareDisabled || shareLoading,
      loading: shareLoading,
    },
    {
      key: "challenge",
      icon: "person-add-outline",
      iconColor: "rgba(255,255,255,0.8)",
      a11y: t("challengeFriend"),
      onPress: onChallenge ?? (() => void shareAppInvite(undefined, "action_rail")),
    },
  ];

  return (
    <View style={styles.wrap}>
      <View style={styles.actions}>
        {items.map((item) => (
          <Pressable
            key={item.key}
            style={({ pressed }) => [
              styles.item,
              item.disabled && !item.loading && styles.itemDisabled,
              pressed && !item.disabled && { transform: [{ scale: 0.92 }] },
            ]}
            disabled={item.disabled}
            accessibilityRole="button"
            accessibilityState={{ disabled: Boolean(item.disabled), selected: item.selected }}
            accessibilityLabel={item.a11y}
            hitSlop={6}
            onPress={() => {
              void Haptics.selectionAsync();
              item.onPress?.();
            }}
          >
            {item.loading ? (
              <ActivityIndicator color={colors.paper} size="small" />
            ) : (
              <Animated.View style={item.key === "like" ? heartStyle : undefined}>
                <Ionicons name={item.icon} size={20} color={item.iconColor ?? colors.paper} />
              </Animated.View>
            )}
          </Pressable>
        ))}
      </View>
      {playingCount != null && playingCount > 0 ? (
        <View style={styles.playing} accessibilityLabel={`${formatCount(playingCount)} playing`}>
          <View style={styles.avatars}>
            <View style={[styles.avatar, styles.avatarFirst, { backgroundColor: colors.pink }]}>
              <Text style={styles.avatarText}>A</Text>
            </View>
            <View style={[styles.avatar, { backgroundColor: colors.lime }]}>
              <Text style={[styles.avatarText, { color: colors.background }]}>K</Text>
            </View>
            <View style={[styles.avatar, { backgroundColor: "#7C3AED" }]}>
              <Text style={styles.avatarText}>R</Text>
            </View>
          </View>
          <Text style={[type.micro, styles.playingLabel]}>+{formatCount(playingCount)} playing</Text>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 8,
    marginTop: 24,
    marginBottom: 8,
    gap: spacing.sm,
  },
  actions: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
  },
  item: {
    width: 36,
    height: 36,
    alignItems: "center",
    justifyContent: "center",
  },
  itemDisabled: { opacity: 0.55 },
  playing: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    flexShrink: 1,
  },
  avatars: {
    flexDirection: "row",
    alignItems: "center",
  },
  avatar: {
    width: 24,
    height: 24,
    borderRadius: 12,
    borderWidth: 2,
    borderColor: colors.background,
    marginLeft: -8,
    alignItems: "center",
    justifyContent: "center",
  },
  avatarFirst: {
    marginLeft: 0,
  },
  avatarText: {
    color: colors.paper,
    fontSize: 10,
    fontWeight: "700",
  },
  playingLabel: {
    color: "rgba(255,255,255,0.7)",
    fontSize: 12,
    lineHeight: 16,
    fontWeight: "500",
  },
});
