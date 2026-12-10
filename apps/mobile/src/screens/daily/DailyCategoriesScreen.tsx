import Ionicons from "@expo/vector-icons/Ionicons";
import * as Haptics from "expo-haptics";
import { useEffect, useMemo, useState } from "react";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api, type DailyGameStatus, type DailyLeaderboardSummary, type FeedGame } from "../../api";
import { BackLink } from "../../components/BackLink";
import { ScreenLoading } from "../../components/ScreenLoading";
import { useLanguage } from "../../context/LanguageContext";
import { prefersReducedMotion } from "../../game/ui/feedback";
import {
  dailyKeysForCategories,
  pickDailyGameKeyForCategory,
  resolveDailyCategoryGame,
} from "../../lib/dailyCategoryPick";
import { colors, radius, spacing } from "../../theme/colors";
import { fonts, type } from "../../theme/typography";
import { DAILY_CATEGORIES, type BattleCategory } from "../battle/categories";
import { formatCountdown, msUntilUtcReset } from "./countdown";

type Props = {
  onBack: () => void;
  onPlay: (game: FeedGame, category: BattleCategory) => void;
  onOpenLeaderboard: (category: BattleCategory, gameKey: string, gameTitle: string) => void;
  refreshNonce?: number;
};

function tierLabel(
  shareTier: DailyGameStatus["shareTier"],
  t: (key: "dailyTop1" | "dailyTop5" | "dailyTop10") => string,
): string | null {
  if (shareTier === "top1") return t("dailyTop1");
  if (shareTier === "top5") return t("dailyTop5");
  if (shareTier === "top10") return t("dailyTop10");
  return null;
}

export function DailyCategoriesScreen({
  onBack,
  onPlay,
  onOpenLeaderboard,
  refreshNonce = 0,
}: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();
  const reduced = prefersReducedMotion();
  const [summary, setSummary] = useState<DailyLeaderboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [launchingId, setLaunchingId] = useState<string | null>(null);
  const [remainMs, setRemainMs] = useState(msUntilUtcReset());
  const todayKeys = useMemo(() => dailyKeysForCategories(DAILY_CATEGORIES), []);

  useEffect(() => {
    const id = setInterval(() => setRemainMs(msUntilUtcReset()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      try {
        const q = todayKeys.length ? `?games=${encodeURIComponent(todayKeys.join(","))}` : "";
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
  }, [todayKeys, refreshNonce]);

  const handleSelect = async (cat: BattleCategory) => {
    if (launchingId) return;
    const gameKey = pickDailyGameKeyForCategory(cat);
    if (!gameKey) return;
    const st = summary?.games?.[gameKey];
    const played = Boolean(st?.played || st?.locked);

    void Haptics.selectionAsync();

    setLaunchingId(cat.id);
    try {
      const game = await resolveDailyCategoryGame(cat);
      const title = game?.title ?? cat.label;

      if (played) {
        onOpenLeaderboard(cat, gameKey, title);
        return;
      }

      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
      if (!game) {
        onOpenLeaderboard(cat, gameKey, title);
        return;
      }
      onPlay(game, cat);
    } finally {
      setLaunchingId(null);
    }
  };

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
                  const q = todayKeys.length
                    ? `?games=${encodeURIComponent(todayKeys.join(","))}`
                    : "";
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
        <View style={styles.list}>
          {DAILY_CATEGORIES.map((cat, index) => {
            const gameKey = pickDailyGameKeyForCategory(cat);
            const st = gameKey ? summary?.games?.[gameKey] : undefined;
            const played = Boolean(st?.played || st?.locked);
            const badge = tierLabel(st?.shareTier, t);
            const busy = launchingId === cat.id;

            return (
              <Animated.View
                key={cat.id}
                entering={reduced ? undefined : FadeInDown.delay(index * 45).duration(260)}
              >
                <Pressable
                  accessibilityRole="button"
                  accessibilityState={{ disabled: busy }}
                  onPress={() => void handleSelect(cat)}
                  style={({ pressed }) => [
                    styles.row,
                    played && styles.rowPlayed,
                    pressed && { transform: [{ scale: 0.985 }], opacity: 0.96 },
                  ]}
                >
                  {played ? (
                    <View style={styles.checkWrap}>
                      <Ionicons name="checkmark" size={26} color={colors.limeLive} />
                    </View>
                  ) : (
                    <View style={[styles.iconWrap, { backgroundColor: cat.tint }]}>
                      <Ionicons name={cat.icon} size={26} color={cat.accent} />
                    </View>
                  )}

                  <View style={styles.rowMain}>
                    <View style={styles.titleRow}>
                      <Text
                        style={[type.bodyLg, { color: colors.paper, fontFamily: fonts.display }]}
                        numberOfLines={1}
                      >
                        {cat.label}
                      </Text>
                      {badge ? (
                        <View style={styles.tierBadge}>
                          <Text style={styles.tierBadgeText}>{badge}</Text>
                        </View>
                      ) : null}
                    </View>
                    {played ? (
                      <Text style={styles.playedHint} numberOfLines={1}>
                        {t("dailyPlayedToday")}
                      </Text>
                    ) : (
                      <Text style={styles.blurb} numberOfLines={1}>
                        {cat.blurb}
                      </Text>
                    )}
                  </View>

                  {played ? (
                    <View style={styles.rankBlock}>
                      <Text style={styles.rankValue}>
                        {st?.rank != null ? `#${st.rank}` : "—"}
                      </Text>
                      <Text style={styles.rankLabel}>{t("dailyRankLabel")}</Text>
                    </View>
                  ) : busy ? (
                    <ActivityIndicator color={colors.paper} />
                  ) : (
                    <View style={styles.playBtn}>
                      <Text style={styles.playBtnText}>{t("dailyPlay")}</Text>
                    </View>
                  )}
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
  list: { gap: spacing.sm },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: 14,
    backgroundColor: colors.card,
    borderRadius: 22,
    paddingVertical: 16,
    paddingHorizontal: 16,
    borderWidth: 1,
    borderColor: colors.line,
    minHeight: 88,
  },
  rowPlayed: {
    borderColor: "rgba(87,225,91,0.28)",
  },
  iconWrap: {
    width: 52,
    height: 52,
    borderRadius: 16,
    alignItems: "center",
    justifyContent: "center",
  },
  checkWrap: {
    width: 52,
    height: 52,
    borderRadius: 16,
    alignItems: "center",
    justifyContent: "center",
    borderWidth: 2,
    borderColor: colors.limeLive,
    backgroundColor: "rgba(87,225,91,0.12)",
  },
  rowMain: { flex: 1, gap: 4, minWidth: 0 },
  titleRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  blurb: { color: colors.lilac, fontSize: 13, lineHeight: 17, fontFamily: fonts.body },
  playedHint: { color: colors.lilac, fontSize: 12, lineHeight: 16, fontFamily: fonts.body },
  tierBadge: {
    backgroundColor: "rgba(87,225,91,0.18)",
    borderRadius: radius.pill,
    paddingHorizontal: 8,
    paddingVertical: 2,
  },
  tierBadgeText: {
    color: colors.limeLive,
    fontSize: 11,
    fontFamily: fonts.bodyBold,
  },
  playBtn: {
    borderWidth: 1,
    borderColor: "rgba(245,240,255,0.35)",
    borderRadius: radius.pill,
    paddingHorizontal: 18,
    paddingVertical: 10,
    minWidth: 72,
    alignItems: "center",
  },
  playBtnText: {
    color: colors.paper,
    fontFamily: fonts.bodyBold,
    fontSize: 14,
  },
  rankBlock: { alignItems: "flex-end", minWidth: 52 },
  rankValue: {
    color: colors.paper,
    fontFamily: fonts.display,
    fontSize: 22,
    lineHeight: 26,
  },
  rankLabel: {
    color: colors.lilac,
    fontSize: 11,
    fontFamily: fonts.body,
  },
});
