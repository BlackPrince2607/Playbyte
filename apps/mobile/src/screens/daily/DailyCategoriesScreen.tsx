import Ionicons from "@expo/vector-icons/Ionicons";
import * as Haptics from "expo-haptics";
import { useEffect, useMemo, useState } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api, type DailyLeaderboardSummary } from "../../api";
import { BackLink } from "../../components/BackLink";
import { ScreenLoading } from "../../components/ScreenLoading";
import { useLanguage } from "../../context/LanguageContext";
import { prefersReducedMotion } from "../../game/ui/feedback";
import { colors, spacing } from "../../theme/colors";
import { fonts, type } from "../../theme/typography";
import { BATTLE_CATEGORIES, type BattleCategory } from "../battle/categories";
import { formatCountdown, msUntilUtcReset } from "./countdown";

const DAILY_CATEGORIES = BATTLE_CATEGORIES.filter((c) => c.id !== "mixed");

type Props = {
  onBack: () => void;
  onOpenCategory: (category: BattleCategory) => void;
  refreshNonce?: number;
};

export function DailyCategoriesScreen({ onBack, onOpenCategory, refreshNonce = 0 }: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();
  const reduced = prefersReducedMotion();
  const [summary, setSummary] = useState<DailyLeaderboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [remainMs, setRemainMs] = useState(msUntilUtcReset());
  const allKeys = useMemo(() => DAILY_CATEGORIES.flatMap((c) => [...c.gameKeys]), []);

  useEffect(() => {
    const id = setInterval(() => setRemainMs(msUntilUtcReset()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      try {
        const q = allKeys.length ? `?games=${encodeURIComponent(allKeys.join(","))}` : "";
        const res = await api<DailyLeaderboardSummary>(`/v1/leaderboards/daily${q}`);
        if (!cancelled) setSummary(res);
      } catch {
        /* ignore */
      } finally {
        if (!cancelled) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [allKeys, refreshNonce]);

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <BackLink onPress={onBack} />
        <Text style={[type.bodyLg, { color: colors.paper, fontFamily: ui.display, flex: 1 }]}>
          {t("dailyPickCategory")}
        </Text>
        <Text style={[type.statsSm, { color: colors.lime, fontSize: 11 }]}>
          {formatCountdown(remainMs)}
        </Text>
      </View>

      <ScrollView
        contentContainerStyle={styles.scroll}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => {
              setRefreshing(true);
              void (async () => {
                try {
                  const q = allKeys.length ? `?games=${encodeURIComponent(allKeys.join(","))}` : "";
                  setSummary(await api<DailyLeaderboardSummary>(`/v1/leaderboards/daily${q}`));
                } finally {
                  setRefreshing(false);
                }
              })();
            }}
            tintColor={colors.lime}
          />
        }
      >
        <Text style={[type.bodySm, { color: colors.lilac }]}>{t("dailyOneAttempt")}</Text>
        {loading ? <ScreenLoading /> : null}
        <View style={styles.grid}>
          {DAILY_CATEGORIES.map((cat, index) => {
            const played = cat.gameKeys.filter((k) => summary?.games?.[k]?.played).length;
            const total = cat.gameKeys.length;
            return (
              <Animated.View
                key={cat.id}
                entering={reduced ? undefined : FadeInDown.delay(index * 40).duration(260)}
                style={styles.tileWrap}
              >
                <Pressable
                  accessibilityRole="button"
                  onPress={() => {
                    void Haptics.selectionAsync();
                    onOpenCategory(cat);
                  }}
                  style={({ pressed }) => [styles.tile, pressed && { transform: [{ scale: 0.97 }] }]}
                >
                  <View style={[styles.iconWrap, { backgroundColor: cat.tint }]}>
                    <Ionicons name={cat.icon} size={28} color={cat.accent} />
                  </View>
                  <Text style={[type.bodyLg, { color: colors.paper, fontFamily: fonts.display }]}>
                    {cat.label}
                  </Text>
                  <Text style={styles.tileBlurb} numberOfLines={2}>
                    {cat.blurb}
                  </Text>
                  <Text style={[type.metadata, { color: colors.lilac }]}>
                    {played}/{total} {t("dailyPlayedShort")}
                  </Text>
                </Pressable>
              </Animated.View>
            );
          })}
        </View>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: "#140A1F" },
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingHorizontal: spacing.margin,
    minHeight: 52,
  },
  scroll: {
    paddingHorizontal: spacing.margin,
    paddingBottom: spacing.xl,
    gap: spacing.md,
  },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  tileWrap: { width: "48%", flexGrow: 1 },
  tile: {
    backgroundColor: colors.card,
    borderRadius: 22,
    padding: spacing.md,
    gap: 8,
    minHeight: 168,
    borderWidth: 1,
    borderColor: colors.line,
  },
  iconWrap: {
    width: 56,
    height: 56,
    borderRadius: 16,
    alignItems: "center",
    justifyContent: "center",
  },
  tileBlurb: { color: colors.lilac, fontSize: 12, lineHeight: 16, fontFamily: fonts.body },
});
