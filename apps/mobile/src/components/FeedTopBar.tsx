import Ionicons from "@expo/vector-icons/Ionicons";
import { Pressable, StyleSheet, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { AvatarImage } from "./AvatarImage";
import { MajaLogo } from "./MajaLogo";
import { useApp } from "../context/AppContext";
import { shareAppInvite } from "../lib/shareInvite";
import { colors, spacing } from "../theme/colors";

type Props = {
  streak?: number;
  coins?: number;
  variant?: "feed" | "compete";
  onStreak?: () => void;
  onCoins?: () => void;
  onProfile?: () => void;
  avatarDisplayName?: string;
  avatarKey?: string | null;
};

/** Feed chrome: wordmark only. Compete keeps avatar + share. Streak/coins live on Vault. */
export function FeedTopBar({
  variant = "feed",
  onProfile,
  avatarDisplayName,
  avatarKey,
}: Props) {
  const insets = useSafeAreaInsets();
  const { me } = useApp();
  const name = avatarDisplayName ?? me?.displayName ?? "You";
  const photo = avatarKey ?? me?.avatarKey ?? null;
  const avatarSize = 32;

  if (variant === "feed") {
    return (
      <View style={[styles.wrap, { paddingTop: insets.top + spacing.sm }]}>
        <View style={styles.innerCentered}>
          <MajaLogo />
        </View>
      </View>
    );
  }

  return (
    <View style={[styles.wrap, { paddingTop: insets.top + spacing.sm }]}>
      <View style={styles.inner}>
        <Pressable onPress={onProfile} hitSlop={8} accessibilityRole="button" accessibilityLabel="Open profile">
          <AvatarImage displayName={name} avatarKey={photo} size={avatarSize} />
        </Pressable>
        <MajaLogo />
        <Pressable
          style={({ pressed }) => [styles.share, pressed && { opacity: 0.7 }]}
          onPress={() => void shareAppInvite(undefined, "compete_top_bar")}
          hitSlop={8}
          accessibilityRole="button"
          accessibilityLabel="Share Maja"
        >
          <Ionicons name="share-outline" size={18} color={colors.pinkSoft} />
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    position: "absolute",
    top: 0,
    left: 0,
    right: 0,
    zIndex: 50,
    paddingHorizontal: spacing.margin,
    paddingBottom: spacing.md,
    backgroundColor: "transparent",
  },
  inner: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    maxWidth: 480,
    width: "100%",
    alignSelf: "center",
  },
  innerCentered: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    maxWidth: 480,
    width: "100%",
    alignSelf: "center",
  },
  share: {
    width: 32,
    height: 32,
    borderRadius: 16,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.cardAlt,
  },
});
