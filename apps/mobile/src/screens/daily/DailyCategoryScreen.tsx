import Ionicons from "@expo/vector-icons/Ionicons";
import * as Haptics from "expo-haptics";
import { useEffect, useMemo, useState } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api, type DailyGameStatus, type DailyLeaderboardSummary } from "../../api";
import { BackLink } from "../../components/BackLink";
import { GuestGate } from "../../components/GuestGate";
import { ScreenLoading } from "../../components/ScreenLoading";
import { useLanguage } from "../../context/LanguageContext";
import { listCatalogGames } from "../../lib/gameCatalog";
import { prefersReducedMotion } from "../../game/ui/feedback";
import { colors, feedSpec, radius, spacing } from "../../theme/colors";
import { fonts, type } from "../../theme/typography";
import type { BattleCategory } from "../battle/categories";
import { dailyDayKey, formatCountdown, remainingUntilReset } from "./countdown";

type Props = {
  category: BattleCategory;
  signedIn: boolean;
  onSignIn: () => void;
  onBack: () => void;
  onProfile?: () => void;
  onOpenGame: (gameKey: string, gameTitle: string) => void;
  refreshNonce?: number;
};

export function DailyCategoryScreen({
  category,
  signedIn,
  onSignIn,
  onBack,
  onOpenGame,
  refreshNonce = 0,
}: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();
  const reduced = prefersReducedMotion();
  const [titles, setTitles] = useState<Record<string, { title: string; blurb: string }>>({});
  const [status, setStatus] = useState<Record<string, DailyGameStatus>>({});
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [dayKey, setDayKey] = useState(dailyDayKey());
  const [resetsAt, setResetsAt] = useState<string | null>(null);
  const [remainMs, setRemainMs] = useState(() => remainingUntilReset());

  const keys = useMemo(() => [...category.gameKeys], [category.gameKeys]);

  useEffect(() => {
    const id = setInterval(() => {
      setDayKey((prev) => {
        const next = dailyDayKey();
        return prev === next ? prev : next;
      });
      setRemainMs(remainingUntilReset(resetsAt));
    }, 1000);
    return () => clearInterval(id);
  }, [resetsAt]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      if (!signedIn) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setError("");
      try {
        const [catalog, summary] = await Promise.all([
          listCatalogGames(),
          api<DailyLeaderboardSummary>(
            `/v1/leaderboards/daily?games=${encodeURIComponent(keys.join(","))}`,
          ),
        ]);
        if (cancelled) return;
        const map: Record<string, { title: string; blurb: string }> = {};
        for (const g of catalog) {
          map[g.key] = { title: g.title, blurb: g.blurb };
        }
        setTitles(map);
        setStatus(summary.games ?? {});
        setResetsAt(summary.resetsAt ?? null);
        setRemainMs(remainingUntilReset(summary.resetsAt));
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : t("dailyLoadFailed"));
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
  }, [signedIn, keys, dayKey, refreshNonce, t]);

  if (!signedIn) {
    return (
      <View style={[styles.root, { paddingTop: insets.top }]}>
        <BackLink onPress={onBack} />
        <GuestGate
          title={t("dailyGateTitle")}
          message={t("dailyGateBody")}
          actionLabel={t("signIn")}
          onSignIn={onSignIn}
          style={{ paddingHorizontal: spacing.margin, marginTop: spacing.lg }}
        />
      </View>
    );
  }

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <BackLink onPress={onBack} />
        <View style={{ flex: 1 }} />
        <View style={styles.resetChip}>
          <Ionicons name="timer-outline" size={14} color={colors.lime} />
          <Text style={[type.statsSm, { color: colors.lime, fontSize: 11 }]}>
            {formatCountdown(remainMs)}
          </Text>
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
              setRemainMs(remainingUntilReset(resetsAt));
              void (async () => {
                try {
                  const summary = await api<DailyLeaderboardSummary>(
                    `/v1/leaderboards/daily?games=${encodeURIComponent(keys.join(","))}`,
                  );
                  setStatus(summary.games ?? {});
                  setResetsAt(summary.resetsAt ?? null);
                  setRemainMs(remainingUntilReset(summary.resetsAt));
                  setError("");
                } catch (e) {
                  setError(e instanceof Error ? e.message : t("dailyLoadFailed"));
                } finally {
                  setRefreshing(false);
                }
              })();
            }}
            tintColor={colors.lime}
          />
        }
      >
        <View style={[styles.heroIcon, { backgroundColor: category.tint }]}>
          <Ionicons name={category.icon} size={36} color={category.accent} />
        </View>
        <Text style={[type.screenTitle, { color: colors.paper, fontFamily: ui.display }]}>
          {category.label}
        </Text>
        <Text style={[type.bodySm, { color: colors.lilac, marginTop: -4 }]}>
          {t("dailyOneAttempt")} · {category.blurb}
        </Text>

        {loading ? <ScreenLoading /> : null}
        {error ? (
          <Text style={[type.bodySm, { color: colors.pink }]} accessibilityRole="alert">
            {error}
          </Text>
        ) : null}

        <View style={styles.list}>
          {keys.map((key, index) => {
            const meta = titles[key];
            const st = status[key];
            const title = meta?.title || key;
            const played = st?.played === true;
            return (
              <Animated.View
                key={key}
                entering={reduced ? undefined : FadeInDown.delay(index * 35).duration(240)}
              >
                <Pressable
                  accessibilityRole="button"
                  onPress={() => {
                    void Haptics.selectionAsync();
                    onOpenGame(key, title);
                  }}
                  style={({ pressed }) => [styles.row, pressed && { opacity: 0.92 }]}
                >
                  <View style={{ flex: 1, gap: 4 }}>
                    <Text style={[type.bodyLg, { color: colors.paper, fontFamily: fonts.display }]}>
                      {title}
                    </Text>
                    <Text style={[type.bodySm, { color: colors.lilac }]} numberOfLines={1}>
                      {meta?.blurb || t("dailyLeaderboard")}
                    </Text>
                  </View>
                  <View style={styles.meta}>
                    {played ? (
                      <>
                        <Text style={[type.statsSm, { color: colors.lime }]}>
                          {st?.rank ? `#${st.rank}` : t("dailyDone")}
                        </Text>
                        <View style={styles.donePill}>
                          <Text style={[type.metadata, { color: colors.ink, fontFamily: ui.bodyBold }]}>
                            {t("dailyDone")}
                          </Text>
                        </View>
                      </>
                    ) : (
                      <>
                        <Text style={[type.metadata, { color: colors.lilac }]}>
                          {st?.players ? `${st.players} ${t("dailyPlayers")}` : t("dailyPlay")}
                        </Text>
                        <Ionicons name="chevron-forward" size={18} color={colors.lilac} />
                      </>
                    )}
                  </View>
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
  root: { flex: 1, backgroundColor: feedSpec.screen },
  header: {
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: spacing.margin,
    minHeight: 52,
  },
  resetChip: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
    backgroundColor: colors.cardAlt,
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: radius.pill,
  },
  scroll: {
    paddingHorizontal: spacing.margin,
    paddingBottom: spacing.xl,
    gap: spacing.sm,
  },
  heroIcon: {
    width: 64,
    height: 64,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
    marginTop: spacing.sm,
  },
  list: { gap: spacing.sm, marginTop: spacing.sm },
  row: {
    backgroundColor: colors.card,
    borderRadius: 20,
    padding: spacing.md,
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    borderWidth: 1,
    borderColor: colors.line,
  },
  meta: { alignItems: "flex-end", gap: 6 },
  donePill: {
    backgroundColor: colors.lime,
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: radius.pill,
  },
});
