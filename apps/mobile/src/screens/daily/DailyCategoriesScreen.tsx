import Ionicons from "@expo/vector-icons/Ionicons";
import * as Haptics from "expo-haptics";
import { useEffect, useMemo, useRef, useState } from "react";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import Animated, { FadeIn, FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { type DailyGameStatus, type DailyLeaderboardSummary, type FeedGame } from "../../api";
import { useLanguage } from "../../context/LanguageContext";
import { fill } from "../../i18n/strings";
import { prefersReducedMotion } from "../../game/ui/feedback";
import {
  dailyKeysForCategories,
  pickDailyGameKeyForCategory,
  resolveDailyCategoryGame,
} from "../../lib/dailyCategoryPick";
import { fetchDailySummary, peekDailySummary } from "../../lib/dailySummaryCache";
import { colors, radius, spacing } from "../../theme/colors";
import { fonts, type } from "../../theme/typography";
import { DAILY_CATEGORIES, type BattleCategory } from "../battle/categories";
import { dailyDayKey, remainingUntilReset } from "./countdown";

type Props = {
  onBack: () => void;
  onPlay: (game: FeedGame, category: BattleCategory) => void;
  onOpenLeaderboard: (category: BattleCategory, gameKey: string, gameTitle: string) => void;
  refreshNonce?: number;
};

/** Stitch-style short reset label, e.g. "14h" / "42m". */
function formatResetShort(ms: number): string {
  const totalMin = Math.max(0, Math.floor(ms / 60_000));
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  if (h >= 1) return `${h}h`;
  return `${m}m`;
}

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
  const [dayKey, setDayKey] = useState(dailyDayKey());
  const todayKeys = useMemo(() => dailyKeysForCategories(DAILY_CATEGORIES, dayKey), [dayKey]);
  const [summary, setSummary] = useState<DailyLeaderboardSummary | null>(() => peekDailySummary(todayKeys));
  const [statusReady, setStatusReady] = useState(() => peekDailySummary(todayKeys) != null);
  const fadeSettledStatus = useRef(peekDailySummary(todayKeys) == null);
  const [refreshing, setRefreshing] = useState(false);
  const [launchingId, setLaunchingId] = useState<string | null>(null);
  const [remainMs, setRemainMs] = useState(() => remainingUntilReset());

  useEffect(() => {
    const id = setInterval(() => {
      setDayKey((prev) => {
        const next = dailyDayKey();
        return prev === next ? prev : next;
      });
      setRemainMs(remainingUntilReset(summary?.resetsAt));
    }, 30_000);
    return () => clearInterval(id);
  }, [summary?.resetsAt]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      const cached = peekDailySummary(todayKeys);
      if (cached) {
        setSummary(cached);
        setStatusReady(true);
      }
      try {
        const res = await fetchDailySummary(todayKeys);
        if (!cancelled) {
          setSummary(res);
          setRemainMs(remainingUntilReset(res.resetsAt));
        }
      } catch {
        /* keep the list usable with whatever status we already have */
      } finally {
        if (!cancelled) {
          setStatusReady(true);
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

    void Haptics.selectionAsync();

    setLaunchingId(cat.id);
    try {
      let status = st;
      if (!summary) {
        try {
          const fresh = await fetchDailySummary(todayKeys);
          setSummary(fresh);
          setStatusReady(true);
          status = fresh.games?.[gameKey];
        } catch {
          /* launch as unplayed if status is still unavailable */
        }
      }
      const alreadyPlayed = Boolean(status?.played || status?.locked);
      const game = await resolveDailyCategoryGame(cat);
      const title = game?.title ?? cat.label;

      if (alreadyPlayed) {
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

  const availableCount = DAILY_CATEGORIES.length;

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      {/* Stitch: Daily Arena Game Selection header */}
      <View style={styles.topBar}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={t("goBack")}
          onPress={onBack}
          hitSlop={8}
          style={({ pressed }) => [styles.backBtn, pressed && { opacity: 0.85 }]}
        >
          <Ionicons name="arrow-back" size={20} color={colors.paper} />
        </Pressable>
        <Text
          style={[styles.topTitle, { fontFamily: ui.display }]}
          numberOfLines={1}
        >
          {t("dailyTitle")}
        </Text>
        <View style={styles.livePill}>
          <View style={styles.liveDot} />
          <Text style={styles.liveText}>{t("dailyLiveLabel")}</Text>
        </View>
      </View>

      <ScrollView
        contentContainerStyle={styles.scroll}
        showsVerticalScrollIndicator={false}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => {
              setRefreshing(true);
              setDayKey(dailyDayKey());
              setRemainMs(remainingUntilReset(summary?.resetsAt));
              void (async () => {
                try {
                  setSummary(await fetchDailySummary(todayKeys));
                  setStatusReady(true);
                } finally {
                  setRefreshing(false);
                }
              })();
            }}
            tintColor={colors.lime}
          />
        }
      >
        <View style={styles.hero}>
          <Text style={[styles.heroTitle, { fontFamily: ui.display }]}>
            {t("dailyPickToday")}
          </Text>
          <Text style={styles.heroMeta}>
            {fill(t("dailyGamesAvailable"), { count: availableCount })}
            <Text style={styles.heroMetaDot}>{"  ·  "}</Text>
            {fill(t("dailyResetInShort"), { time: formatResetShort(remainMs) })}
          </Text>
        </View>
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
                  accessibilityState={{ disabled: busy, busy: !statusReady || busy }}
                  onPress={() => void handleSelect(cat)}
                  style={({ pressed }) => [
                    styles.row,
                    statusReady && played && styles.rowPlayed,
                    pressed && { transform: [{ scale: 0.985 }], opacity: 0.96 },
                  ]}
                >
                  {statusReady && played ? (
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
                    {statusReady && played ? (
                      <Text style={styles.playedHint} numberOfLines={1}>
                        {t("dailyPlayedToday")}
                      </Text>
                    ) : (
                      <Text style={styles.blurb} numberOfLines={1}>
                        {cat.blurb}
                      </Text>
                    )}
                  </View>

                  <Animated.View
                    key={statusReady ? "settled" : "pending"}
                    entering={
                      reduced || !statusReady || !fadeSettledStatus.current
                        ? undefined
                        : FadeIn.duration(180)
                    }
                    style={styles.actionSlot}
                  >
                    {statusReady && played ? (
                      <View style={styles.rankBlock}>
                        <Text style={styles.rankValue}>
                          {st?.rank != null ? `#${st.rank}` : "—"}
                        </Text>
                        <Text style={styles.rankLabel}>{t("dailyRankLabel")}</Text>
                      </View>
                    ) : busy ? (
                      <ActivityIndicator color={colors.paper} />
                    ) : (
                      <View style={[styles.playBtn, !statusReady && styles.playBtnPending]}>
                        <Text style={styles.playBtnText}>{t("dailyPlay")}</Text>
                      </View>
                    )}
                  </Animated.View>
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
  root: { flex: 1, backgroundColor: colors.background },
  topBar: {
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: spacing.margin,
    paddingVertical: spacing.sm,
    gap: 12,
    minHeight: 52,
  },
  backBtn: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: colors.cardAlt,
    borderWidth: 1,
    borderColor: colors.line,
    alignItems: "center",
    justifyContent: "center",
  },
  topTitle: {
    flex: 1,
    color: colors.paper,
    fontSize: 16,
    lineHeight: 22,
    fontWeight: "700",
  },
  livePill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: radius.pill,
    backgroundColor: "rgba(198,255,61,0.15)",
    borderWidth: 1,
    borderColor: "rgba(198,255,61,0.3)",
  },
  liveDot: {
    width: 6,
    height: 6,
    borderRadius: 3,
    backgroundColor: colors.lime,
  },
  liveText: {
    color: colors.lime,
    fontSize: 10,
    fontFamily: fonts.mono,
    fontWeight: "700",
    letterSpacing: 0.8,
  },
  scroll: {
    paddingHorizontal: spacing.margin,
    paddingBottom: spacing.xl,
    paddingTop: spacing.sm,
    gap: spacing.md,
  },
  hero: { gap: 6, marginBottom: 4 },
  heroTitle: {
    color: colors.paper,
    fontSize: 30,
    lineHeight: 34,
    fontWeight: "700",
    letterSpacing: -0.4,
  },
  heroMeta: {
    color: colors.lilac,
    fontSize: 12,
    lineHeight: 17,
    fontFamily: fonts.body,
  },
  heroMetaDot: { color: "rgba(143,127,192,0.5)" },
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
  actionSlot: {
    minWidth: 72,
    minHeight: 40,
    alignItems: "flex-end",
    justifyContent: "center",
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
  playBtnPending: {
    opacity: 0.55,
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
