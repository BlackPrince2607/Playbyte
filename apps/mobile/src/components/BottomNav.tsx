import Ionicons from "@expo/vector-icons/Ionicons";
import * as Haptics from "expo-haptics";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useLanguage } from "../context/LanguageContext";
import { prefersReducedMotion } from "../game/ui/feedback";
import type { StringKey } from "../i18n/strings";
import { feedSpec } from "../theme/colors";
import { feedCard } from "../theme/typography";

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
    <View
      style={[
        styles.wrap,
        {
          minHeight: 68 + insets.bottom,
          paddingBottom: 12 + insets.bottom,
        },
      ]}
    >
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
              <Ionicons name={on ? tab.iconOn : tab.icon} size={20} color={on ? feedSpec.lime : feedSpec.muted} />
            </View>
            <Text
              style={[
                feedCard.navLabel,
                {
                  color: on ? feedSpec.lime : feedSpec.muted,
                  fontFamily: ui.displayMedium,
                },
              ]}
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
    borderTopColor: feedSpec.navBorder,
    backgroundColor: feedSpec.screen,
    paddingTop: 12,
    paddingHorizontal: 8,
  },
  tab: {
    alignItems: "center",
    gap: 2,
    minWidth: 64,
    flex: 1,
  },
  iconWell: {
    height: 28,
    minWidth: 48,
    paddingHorizontal: 14,
    borderRadius: 12,
    alignItems: "center",
    justifyContent: "center",
    borderWidth: 1,
    borderColor: "transparent",
  },
  iconWellOn: {
    backgroundColor: feedSpec.well,
    borderWidth: 1,
    borderColor: feedSpec.lime,
  },
});
