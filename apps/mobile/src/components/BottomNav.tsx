import Ionicons from "@expo/vector-icons/Ionicons";
import * as Haptics from "expo-haptics";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useLanguage } from "../context/LanguageContext";
import { prefersReducedMotion } from "../game/ui/feedback";
import type { StringKey } from "../i18n/strings";
import { colors, spacing } from "../theme/colors";

/** Bottom nav: Feed · Compete · Daily · Vault */
export type TabKey = "feed" | "compete" | "daily" | "vault";

const TABS: {
  key: TabKey;
  label: StringKey;
  icon: keyof typeof Ionicons.glyphMap;
  iconOn: keyof typeof Ionicons.glyphMap;
}[] = [
  { key: "feed", label: "tabFeed", icon: "play-outline", iconOn: "play" },
  { key: "compete", label: "tabCompete", icon: "trophy-outline", iconOn: "trophy" },
  { key: "daily", label: "tabDaily", icon: "flame-outline", iconOn: "flame" },
  { key: "vault", label: "tabVault", icon: "person-outline", iconOn: "person" },
];

type Props = {
  active: TabKey;
  onChange: (tab: TabKey) => void;
};

export function BottomNav({ active, onChange }: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();
  return (
    <View style={[styles.wrap, { paddingBottom: Math.max(insets.bottom, 8) }]}>
      {TABS.map((tab) => {
        const on = active === tab.key;
        return (
          <Pressable
            key={tab.key}
            accessibilityRole="button"
            accessibilityState={{ selected: on }}
            onPress={() => {
              void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
              onChange(tab.key);
            }}
            style={({ pressed }) => [
              styles.tab,
              pressed && !prefersReducedMotion() && { transform: [{ scale: 0.94 }], opacity: 0.92 },
            ]}
          >
            <View style={[styles.iconWell, on && styles.iconWellOn]}>
              <Ionicons name={on ? tab.iconOn : tab.icon} size={20} color={on ? colors.lime : colors.lilac} />
            </View>
            <Text
              style={{
                fontSize: 11,
                lineHeight: 14,
                color: on ? colors.lime : colors.lilac,
                fontFamily: on ? ui.bodyBold : ui.bodyMedium,
                fontWeight: on ? "600" : "500",
              }}
            >
              {t(tab.label)}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flexDirection: "row",
    justifyContent: "space-around",
    borderTopWidth: 1,
    borderTopColor: colors.line,
    backgroundColor: "rgba(29, 16, 19, 0.96)",
    paddingTop: spacing.sm,
  },
  tab: {
    alignItems: "center",
    gap: 4,
    minWidth: 64,
    paddingVertical: 4,
    paddingHorizontal: 8,
  },
  iconWell: {
    height: 32,
    minWidth: 48,
    paddingHorizontal: 14,
    borderRadius: 999,
    alignItems: "center",
    justifyContent: "center",
  },
  iconWellOn: {
    backgroundColor: "rgba(198, 255, 61, 0.15)",
    borderWidth: 1,
    borderColor: "rgba(198, 255, 61, 0.28)",
  },
});
