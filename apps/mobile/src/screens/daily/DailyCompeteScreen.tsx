import Ionicons from "@expo/vector-icons/Ionicons";
import { LinearGradient } from "expo-linear-gradient";
import * as Haptics from "expo-haptics";
import { useEffect, useMemo, useState } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import Animated, { FadeIn, FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import {
  api,
  type DailyLeaderboard,
  type DailyLeaderboardEntry,
  type DailyLeaderboardSummary,
} from "../../api";
import { AvatarImage } from "../../components/AvatarImage";
import { GuestGate } from "../../components/GuestGate";
import { useApp } from "../../context/AppContext";
import { useLanguage } from "../../context/LanguageContext";
import { prefersReducedMotion } from "../../game/ui/feedback";
import { colors, radius, spacing, surface } from "../../theme/colors";
import { fonts, type } from "../../theme/typography";
import { dailyKeysForCategories, pickDailyGameKeyForCategory } from "../../lib/dailyCategoryPick";
import { fetchDailySummary } from "../../lib/dailySummaryCache";
import { DAILY_CATEGORIES, type BattleCategory } from "../battle/categories";
import { dailyDayKey, formatCountdown, remainingUntilReset } from "./countdown";

type Props = {
  signedIn: boolean;
  onSignIn: () => void;
  onProfile?: () => void;
  onEnterArena: () => void;
  onOpenCategory: (category: BattleCategory) => void;
  refreshNonce?: number;
};

function PodiumSlot({
  entry,
  place,
  height,
}: {
  entry?: DailyLeaderboardEntry | null;
  place: 1 | 2 | 3;
  height: number;
}) {
  const medal = place === 1 ? surface.gold : place === 2 ? "#C0C7D6" : "#CD7F32";
  const size = place === 1 ? 64 : 52;
  return (
    <View style={styles.podiumCol}>
      <View style={[styles.podiumAvatarRing, { borderColor: medal, width: size + 8, height: size + 8 }]}>
        {entry ? (
          <AvatarImage displayName={entry.displayName} avatarKey={entry.avatarKey} size={size} />
        ) : (
          <View style={[styles.podiumEmpty, { width: size, height: size, borderRadius: size / 2 }]}>
            <Ionicons name="person" size={place === 1 ? 28 : 22} color={colors.lilac} />
          </View>
        )}
        <View style={[styles.medalBadge, { backgroundColor: medal }]}>
          <Text style={styles.medalText}>{place}</Text>
        </View>
      </View>
      <Text style={styles.podiumName} numberOfLines={1}>
        {entry?.displayName ?? "—"}
      </Text>
      <View style={[styles.podiumBlock, { height, backgroundColor: place === 1 ? "#FF4D8D" : place === 2 ? "#6B5B95" : "#4A3F6B" }]}>
        <Text style={styles.podiumScore}>{entry?.score ?? "·"}</Text>
      </View>
    </View>
  );
}

export function DailyCompeteScreen({
  signedIn,
  onSignIn,
  onProfile,
  onEnterArena,
  onOpenCategory,
  refreshNonce = 0,
}: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();
  const { me } = useApp();
  const reduced = prefersReducedMotion();
  const [summary, setSummary] = useState<DailyLeaderboardSummary | null>(null);
  const [podium, setPodium] = useState<DailyLeaderboardEntry[]>([]);
  const [refreshing, setRefreshing] = useState(false);
  const [dayKey, setDayKey] = useState(dailyDayKey());
  const [remainMs, setRemainMs] = useState(() => remainingUntilReset());

  const allKeys = useMemo(() => dailyKeysForCategories(DAILY_CATEGORIES, dayKey), [dayKey]);
  const featuredKey = pickDailyGameKeyForCategory(DAILY_CATEGORIES[0]!, dayKey) ?? "fact_fake";
  const hot = useMemo(() => {
    const games = summary?.games ?? {};
    let bestKey = featuredKey;
    let bestPlayers = 0;
    for (const [key, st] of Object.entries(games)) {
      const n = st.players ?? 0;
      if (n > bestPlayers) {
        bestPlayers = n;
        bestKey = key;
      }
    }
    const label =
      DAILY_CATEGORIES.find((c) => pickDailyGameKeyForCategory(c, dayKey) === bestKey)?.label ??
      DAILY_CATEGORIES.find((c) => c.gameKeys.includes(bestKey))?.label ??
      "Trivia";
    return { key: bestKey, players: bestPlayers, label };
  }, [summary, featuredKey, dayKey]);

  useEffect(() => {
    const id = setInterval(() => {
      setDayKey((prev) => {
        const next = dailyDayKey();
        return prev === next ? prev : next;
      });
      setRemainMs(remainingUntilReset(summary?.resetsAt));
    }, 1000);
    return () => clearInterval(id);
  }, [summary?.resetsAt]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      if (!signedIn) return;
      try {
        const [sum, board] = await Promise.all([
          fetchDailySummary(allKeys),
          api<DailyLeaderboard>(`/v1/leaderboards/daily/${encodeURIComponent(featuredKey)}?limit=3`).catch(
            () => null,
          ),
        ]);
        if (cancelled) return;
        setSummary(sum);
        setRemainMs(remainingUntilReset(sum.resetsAt));
        setPodium(board?.entries?.slice(0, 3) ?? []);
      } catch {
        /* keep prior */
      } finally {
        if (!cancelled) setRefreshing(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [signedIn, allKeys, featuredKey, refreshNonce]);

  if (!signedIn) {
    return (
      <View style={[styles.root, { paddingTop: insets.top + spacing.lg }]}>
        <GuestGate
          title={t("dailyGateTitle")}
          message={t("dailyGateBody")}
          actionLabel={t("signIn")}
          onSignIn={onSignIn}
          style={{ paddingHorizontal: spacing.margin }}
        />
      </View>
    );
  }

  const first = podium[0] ?? null;
  const second = podium[1] ?? null;
  const third = podium[2] ?? null;

  return (
    <View style={styles.root}>
      <ScrollView
        contentContainerStyle={[styles.scroll, { paddingTop: insets.top + spacing.md }]}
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
                  const [sum, board] = await Promise.all([
                    fetchDailySummary(allKeys),
                    api<DailyLeaderboard>(
                      `/v1/leaderboards/daily/${encodeURIComponent(featuredKey)}?limit=3`,
                    ).catch(() => null),
                  ]);
                  setSummary(sum);
                  setPodium(board?.entries?.slice(0, 3) ?? []);
                } finally {
                  setRefreshing(false);
                }
              })();
            }}
            tintColor={colors.lime}
          />
        }
      >
        <View style={styles.topRow}>
          <Pressable onPress={onProfile} hitSlop={10} accessibilityRole="button">
            <AvatarImage
              displayName={me?.displayName ?? t("youName")}
              avatarKey={me?.avatarKey}
              size={36}
            />
          </Pressable>
          <View style={styles.livePill}>
            <View style={styles.liveDot} />
            <Text style={styles.liveText}>LIVE</Text>
          </View>
        </View>

        <Animated.View entering={reduced ? undefined : FadeIn.duration(320)} style={styles.podiumWrap}>
          <View style={styles.podiumGlow} />
          <View style={styles.podiumRow}>
            <PodiumSlot entry={second} place={2} height={72} />
            <PodiumSlot entry={first} place={1} height={96} />
            <PodiumSlot entry={third} place={3} height={58} />
          </View>
        </Animated.View>

        <Animated.View entering={reduced ? undefined : FadeInDown.delay(80).duration(280)} style={styles.titleBlock}>
          <View style={styles.titleGlow}>
            <LinearGradient
              colors={["rgba(255,138,92,0.35)", "rgba(255,77,141,0.2)", "transparent"]}
              start={{ x: 0.5, y: 0 }}
              end={{ x: 0.5, y: 1 }}
              style={StyleSheet.absoluteFill}
            />
          </View>
          <Text style={[styles.arenaTitle, { fontFamily: ui.display }]}>
            <Text style={{ color: "#FF9A6B" }}>{t("dailyTitle").split(" ")[0]} </Text>
            <Text style={{ color: "#FF4D8D" }}>{t("dailyTitle").split(" ").slice(1).join(" ")}</Text>
          </Text>
          <Text style={[type.bodySm, styles.arenaBlurb]}>{t("dailyBlurb")}</Text>
          <View style={styles.resetPill}>
            <Ionicons name="timer-outline" size={14} color={colors.lime} />
            <Text style={[type.statsSm, { color: colors.lime, fontSize: 12 }]}>
              {t("dailyResetsIn")} {formatCountdown(remainMs)}
            </Text>
          </View>
        </Animated.View>

        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.catRow}
        >
          {DAILY_CATEGORIES.map((cat, index) => (
            <Animated.View
              key={cat.id}
              entering={reduced ? undefined : FadeInDown.delay(120 + index * 40).duration(240)}
            >
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={cat.label}
                onPress={() => {
                  void Haptics.selectionAsync();
                  onOpenCategory(cat);
                }}
                style={({ pressed }) => [styles.catOrb, pressed && { transform: [{ scale: 0.94 }] }]}
              >
                <View style={[styles.catOrbInner, { backgroundColor: cat.tint, borderColor: cat.accent }]}>
                  <Ionicons name={cat.icon} size={26} color={cat.accent} />
                </View>
                <Text style={styles.catLabel} numberOfLines={1}>
                  {cat.label}
                </Text>
              </Pressable>
            </Animated.View>
          ))}
        </ScrollView>

        <Text style={styles.socialProof}>
          {hot.players > 0
            ? t("dailySocialProof")
                .replace("{count}", String(Math.max(3, Math.min(hot.players, 24))))
                .replace("{game}", hot.label)
            : t("dailySocialProofIdle")}
        </Text>

        <Pressable
          accessibilityRole="button"
          onPress={() => {
            void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
            onEnterArena();
          }}
          style={({ pressed }) => [styles.enterCta, pressed && { opacity: 0.92, transform: [{ scale: 0.98 }] }]}
        >
          <Text style={[type.button, { color: colors.paper, fontFamily: ui.bodyBold, fontSize: 17 }]}>
            {t("dailyEnterCta")}
          </Text>
          <Ionicons name="arrow-forward" size={20} color={colors.paper} />
        </Pressable>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: "#140A1F" },
  scroll: {
    paddingHorizontal: spacing.margin,
    paddingBottom: spacing.xl + 8,
    gap: spacing.md,
    alignItems: "center",
  },
  topRow: {
    width: "100%",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  livePill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    backgroundColor: "rgba(87,225,91,0.15)",
    borderWidth: 1,
    borderColor: "rgba(87,225,91,0.45)",
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: radius.pill,
  },
  liveDot: {
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: surface.success,
  },
  liveText: {
    color: surface.success,
    fontFamily: fonts.bodyBold,
    fontSize: 11,
    letterSpacing: 1.2,
  },
  podiumWrap: {
    width: "100%",
    alignItems: "center",
    marginTop: spacing.sm,
    marginBottom: spacing.xs,
  },
  podiumGlow: {
    position: "absolute",
    width: 220,
    height: 220,
    borderRadius: 110,
    backgroundColor: "rgba(255,77,141,0.18)",
    top: 10,
  },
  podiumRow: {
    flexDirection: "row",
    alignItems: "flex-end",
    justifyContent: "center",
    gap: 14,
    width: "100%",
    paddingHorizontal: 8,
  },
  podiumCol: { alignItems: "center", width: 96, gap: 6 },
  podiumAvatarRing: {
    borderRadius: 999,
    borderWidth: 3,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.card,
  },
  podiumEmpty: {
    backgroundColor: colors.cardAlt,
    alignItems: "center",
    justifyContent: "center",
  },
  medalBadge: {
    position: "absolute",
    bottom: -4,
    right: -2,
    width: 22,
    height: 22,
    borderRadius: 11,
    alignItems: "center",
    justifyContent: "center",
    borderWidth: 2,
    borderColor: "#140A1F",
  },
  medalText: { color: colors.ink, fontFamily: fonts.bodyBold, fontSize: 11 },
  podiumName: {
    color: colors.paper,
    fontFamily: fonts.bodyMedium,
    fontSize: 12,
    maxWidth: 90,
    textAlign: "center",
  },
  podiumBlock: {
    width: 86,
    borderTopLeftRadius: 12,
    borderTopRightRadius: 12,
    alignItems: "center",
    justifyContent: "flex-start",
    paddingTop: 8,
  },
  podiumScore: { color: colors.paper, fontFamily: fonts.mono, fontSize: 13 },
  titleBlock: { alignItems: "center", gap: 8, marginTop: spacing.sm, position: "relative" },
  titleGlow: {
    position: "absolute",
    top: -20,
    width: 260,
    height: 100,
    borderRadius: 50,
    overflow: "hidden",
  },
  arenaTitle: {
    fontSize: 40,
    lineHeight: 44,
    fontWeight: "700",
    textAlign: "center",
  },
  arenaBlurb: {
    color: colors.lilac,
    textAlign: "center",
    paddingHorizontal: spacing.md,
  },
  resetPill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    backgroundColor: "rgba(42,27,78,0.85)",
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: radius.pill,
    marginTop: 4,
  },
  catRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: 10,
    marginTop: spacing.md,
    paddingHorizontal: 4,
    paddingRight: spacing.margin,
  },
  catOrb: { alignItems: "center", width: 72, gap: 6 },
  catOrbInner: {
    width: 60,
    height: 60,
    borderRadius: 30,
    alignItems: "center",
    justifyContent: "center",
    borderWidth: 1.5,
  },
  catLabel: {
    color: colors.lilac,
    fontSize: 11,
    fontFamily: fonts.bodyMedium,
    textAlign: "center",
  },
  socialProof: {
    color: colors.lilac,
    fontSize: 13,
    textAlign: "center",
    marginTop: spacing.sm,
    fontFamily: fonts.body,
  },
  enterCta: {
    marginTop: spacing.md,
    width: "100%",
    height: 56,
    borderRadius: radius.pill,
    backgroundColor: colors.pink,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
    shadowColor: colors.pink,
    shadowOpacity: 0.45,
    shadowRadius: 16,
    shadowOffset: { width: 0, height: 6 },
    elevation: 8,
  },
});
