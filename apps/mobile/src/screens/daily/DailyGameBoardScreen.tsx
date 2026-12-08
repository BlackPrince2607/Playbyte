import Ionicons from "@expo/vector-icons/Ionicons";
import * as Haptics from "expo-haptics";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api, type DailyLeaderboard, type DailyLeaderboardEntry, type FeedGame } from "../../api";
import { AvatarImage } from "../../components/AvatarImage";
import { BackLink } from "../../components/BackLink";
import { GuestGate } from "../../components/GuestGate";
import { ScreenLoading } from "../../components/ScreenLoading";
import { useLanguage } from "../../context/LanguageContext";
import { canLaunchGame, resolveFeedGame } from "../../lib/gameCatalog";
import { prefersReducedMotion } from "../../game/ui/feedback";
import { colors, radius, spacing } from "../../theme/colors";
import { fonts, type } from "../../theme/typography";
import type { BattleCategory } from "../battle/categories";
import { formatCountdown, msUntilUtcReset } from "./countdown";
import { formatSolveTime } from "./formatTime";

type Props = {
  gameKey: string;
  gameTitle: string;
  category: BattleCategory;
  signedIn: boolean;
  onSignIn: () => void;
  onBack: () => void;
  onBackHome?: () => void;
  onProfile?: () => void;
  onPlay: (game: FeedGame) => void;
  refreshNonce?: number;
};

function formatAvg(entries: DailyLeaderboardEntry[]): string {
  const times = entries.map((e) => e.durationMs).filter((n): n is number => typeof n === "number" && n > 0);
  if (!times.length) return "—";
  return formatSolveTime(Math.round(times.reduce((a, b) => a + b, 0) / times.length));
}

function Row({ entry }: { entry: DailyLeaderboardEntry }) {
  return (
    <View style={[styles.row, entry.isYou && styles.youRow]}>
      <Text style={[styles.rank, { color: entry.isYou ? colors.lime : colors.lilac }]}>
        {entry.rank ?? "—"}
      </Text>
      <AvatarImage displayName={entry.displayName} avatarKey={entry.avatarKey} size={40} />
      <View style={styles.rowMain}>
        <Text style={[type.bodyLg, styles.name]} numberOfLines={1}>
          {entry.isYou ? "You" : entry.displayName}
        </Text>
        <View style={styles.statRow}>
          <View style={styles.statChip}>
            <Ionicons name="flame" size={12} color="#FF8A5C" />
            <Text style={styles.statChipText}>{entry.isYou ? "You" : "·"}</Text>
          </View>
          <Text style={styles.statChipText}>{formatSolveTime(entry.durationMs)}</Text>
        </View>
      </View>
      <Text style={[styles.score, { color: entry.isYou ? colors.paper : colors.lime }]}>{entry.score}</Text>
    </View>
  );
}

export function DailyGameBoardScreen({
  gameKey,
  gameTitle,
  category,
  signedIn,
  onSignIn,
  onBack,
  onBackHome,
  onPlay,
  refreshNonce = 0,
}: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();
  const reduced = prefersReducedMotion();
  const [board, setBoard] = useState<DailyLeaderboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [launching, setLaunching] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [error, setError] = useState("");
  const [remainMs, setRemainMs] = useState(msUntilUtcReset());

  const load = useCallback(
    async (soft = false) => {
      if (!signedIn) {
        setLoading(false);
        return;
      }
      if (!soft) setLoading(true);
      setError("");
      try {
        const res = await api<DailyLeaderboard>(`/v1/leaderboards/daily/${encodeURIComponent(gameKey)}`);
        setBoard(res);
      } catch (e) {
        setError(e instanceof Error ? e.message : t("dailyLoadFailed"));
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [gameKey, signedIn, t],
  );

  useEffect(() => {
    void load();
  }, [load, refreshNonce]);

  useEffect(() => {
    const id = setInterval(() => setRemainMs(msUntilUtcReset()), 1000);
    return () => clearInterval(id);
  }, []);

  const locked = board?.locked === true || board?.played === true;
  const you = board?.you ?? null;
  const avgTime = useMemo(() => formatAvg(board?.entries ?? []), [board?.entries]);
  const visibleEntries = useMemo(() => {
    const list = board?.entries ?? [];
    return expanded ? list : list.slice(0, 8);
  }, [board?.entries, expanded]);
  const youListed = Boolean(you && board?.entries.some((e) => e.isYou));

  const handlePlay = async () => {
    if (locked || launching) return;
    if (!signedIn) {
      onSignIn();
      return;
    }
    setLaunching(true);
    try {
      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
      const game = await resolveFeedGame(gameKey, { title: gameTitle });
      if (!canLaunchGame(game)) {
        setError(t("dailyGameUnavailable"));
        return;
      }
      onPlay(game);
    } catch {
      setError(t("dailyGameUnavailable"));
    } finally {
      setLaunching(false);
    }
  };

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
        <Text style={[type.bodyLg, styles.headerTitle, { fontFamily: ui.display }]} numberOfLines={1}>
          {gameTitle}
        </Text>
        <View style={styles.resetChip}>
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
              void load(true);
            }}
            tintColor={colors.lime}
          />
        }
      >
        {you || locked ? (
          <Animated.View entering={reduced ? undefined : FadeInDown.duration(260)} style={styles.scorecard}>
            <Text style={styles.scorecardTitle}>{t("dailyScorecard")}</Text>
            <View style={styles.scorecardRow}>
              <View style={styles.scoreStat}>
                <Text style={styles.scoreStatLabel}>{t("dailyPointsScored")}</Text>
                <Text style={[styles.scoreStatValue, { color: colors.pink }]}>{you?.score ?? "—"}</Text>
              </View>
              <View style={styles.scoreDivider} />
              <View style={styles.scoreStat}>
                <Text style={styles.scoreStatLabel}>{t("dailyYourRank")}</Text>
                <Text style={[styles.scoreStatValue, { color: colors.lime }]}>
                  {you?.rank ? `#${you.rank}` : "—"}
                </Text>
                {you?.shareTier === "top1" || you?.shareTier === "top5" ? (
                  <Text style={styles.tierHint}>
                    {you.shareTier === "top1" ? t("dailyTop1") : t("dailyTop5")}
                  </Text>
                ) : null}
              </View>
              <View style={styles.scoreDivider} />
              <View style={styles.scoreStat}>
                <Text style={styles.scoreStatLabel}>{t("dailySolveTime")}</Text>
                <Text style={[styles.scoreStatValue, { color: colors.paper }]}>
                  {formatSolveTime(you?.durationMs)}
                </Text>
                <Text style={styles.avgHint}>
                  {t("dailyAvgTime")} {avgTime}
                </Text>
              </View>
            </View>
          </Animated.View>
        ) : (
          <Animated.View entering={reduced ? undefined : FadeInDown.duration(260)} style={styles.hero}>
            <Text style={[type.metadata, { color: category.accent }]}>{category.label}</Text>
            <Text style={[type.screenTitle, { color: colors.paper, fontFamily: ui.display }]}>
              {gameTitle}
            </Text>
            <Text style={[type.bodySm, { color: colors.lilac }]}>{t("dailyOneAttempt")}</Text>
          </Animated.View>
        )}

        {loading ? <ScreenLoading /> : null}
        {error ? (
          <Text style={[type.bodySm, { color: colors.pink }]} accessibilityRole="alert">
            {error}
          </Text>
        ) : null}

        {board ? (
          <View style={styles.board}>
            <View style={styles.boardHead}>
              <Text style={[type.bodyLg, { color: colors.paper, fontFamily: fonts.display }]}>
                {t("dailyLeaderboard")}
              </Text>
              <Text style={[type.metadata, { color: colors.lilac }]}>
                {board.totalPlayers} {t("dailyPlayers")}
              </Text>
            </View>
            {visibleEntries.map((entry) => (
              <Row key={entry.userId} entry={entry} />
            ))}
            {you && !youListed && !you.hidden ? <Row entry={you} /> : null}
            {(board.entries?.length ?? 0) > 8 ? (
              <Pressable
                onPress={() => setExpanded((v) => !v)}
                style={styles.seeAll}
                accessibilityRole="button"
              >
                <Text style={[type.bodySm, { color: colors.lilac }]}>
                  {expanded ? t("dailySeeLess") : t("dailySeeAll")}
                </Text>
                <Ionicons
                  name={expanded ? "chevron-up" : "chevron-down"}
                  size={16}
                  color={colors.lilac}
                />
              </Pressable>
            ) : null}
          </View>
        ) : null}

        {onBackHome ? (
          <Pressable onPress={onBackHome} style={styles.homeLink} accessibilityRole="button">
            <Text style={[type.bodySm, { color: colors.lilac }]}>{t("dailyBackHome")}</Text>
          </Pressable>
        ) : null}
      </ScrollView>

      <View style={[styles.footer, { paddingBottom: Math.max(insets.bottom, 12) }]}>
        {locked ? (
          <View style={styles.lockedBtn}>
            <Ionicons name="lock-closed" size={18} color={colors.lilac} />
            <Text style={[type.button, { color: colors.lilac, fontFamily: ui.bodyBold }]}>
              {t("dailyScoreLocked")}
            </Text>
          </View>
        ) : (
          <Pressable
            accessibilityRole="button"
            onPress={() => void handlePlay()}
            disabled={launching || loading}
            style={({ pressed }) => [
              styles.playCta,
              (launching || loading) && { opacity: 0.55 },
              pressed && { opacity: 0.92, transform: [{ scale: 0.98 }] },
            ]}
          >
            <Text style={[type.button, { color: colors.paper, fontFamily: ui.bodyBold, fontSize: 16 }]}>
              {launching ? "…" : `${t("dailyPlay")} ${gameTitle}`}
            </Text>
          </Pressable>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: "#140A1F" },
  header: {
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: spacing.margin,
    minHeight: 52,
    gap: spacing.sm,
  },
  headerTitle: { flex: 1, color: colors.paper, textAlign: "center" },
  resetChip: {
    backgroundColor: colors.cardAlt,
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: radius.pill,
    minWidth: 64,
    alignItems: "center",
  },
  scroll: {
    paddingHorizontal: spacing.margin,
    paddingBottom: 130,
    gap: spacing.md,
  },
  scorecard: {
    backgroundColor: colors.card,
    borderRadius: 24,
    padding: spacing.md,
    borderWidth: 1,
    borderColor: "rgba(255,77,141,0.25)",
    gap: spacing.sm,
  },
  scorecardTitle: {
    color: colors.lilac,
    fontFamily: fonts.bodyMedium,
    fontSize: 13,
    textAlign: "center",
    letterSpacing: 0.4,
  },
  scorecardRow: { flexDirection: "row", alignItems: "stretch" },
  scoreStat: { flex: 1, alignItems: "center", gap: 4, paddingVertical: 4 },
  scoreStatLabel: { color: colors.lilac, fontSize: 11, fontFamily: fonts.body },
  scoreStatValue: { fontSize: 28, fontFamily: fonts.display, fontWeight: "700" },
  scoreDivider: { width: 1, backgroundColor: colors.line, marginVertical: 4 },
  tierHint: { color: colors.lime, fontSize: 11, fontFamily: fonts.bodyBold },
  avgHint: { color: colors.lilac, fontSize: 10, fontFamily: fonts.body },
  hero: {
    backgroundColor: colors.card,
    borderRadius: 24,
    padding: spacing.md + 4,
    gap: 6,
  },
  board: { gap: spacing.sm },
  boardHead: {
    flexDirection: "row",
    alignItems: "baseline",
    justifyContent: "space-between",
    marginBottom: 4,
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    backgroundColor: colors.card,
    borderRadius: 16,
    paddingVertical: 10,
    paddingHorizontal: 12,
    borderWidth: 1,
    borderColor: colors.line,
  },
  youRow: {
    borderColor: colors.lime,
    backgroundColor: "rgba(198,255,61,0.08)",
  },
  rank: { width: 28, fontFamily: fonts.mono, fontSize: 14, textAlign: "center" },
  rowMain: { flex: 1, gap: 2 },
  name: { color: colors.paper, fontSize: 15 },
  statRow: { flexDirection: "row", alignItems: "center", gap: 10 },
  statChip: { flexDirection: "row", alignItems: "center", gap: 3 },
  statChipText: { color: colors.lilac, fontSize: 11, fontFamily: fonts.body },
  score: { fontFamily: fonts.mono, fontSize: 16, minWidth: 36, textAlign: "right" },
  seeAll: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
    paddingVertical: 8,
  },
  homeLink: { alignItems: "center", paddingVertical: 8 },
  footer: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
    paddingHorizontal: spacing.margin,
    paddingTop: spacing.sm,
    backgroundColor: "rgba(20,10,31,0.94)",
    borderTopWidth: 1,
    borderTopColor: colors.line,
  },
  playCta: {
    height: 56,
    borderRadius: radius.pill,
    backgroundColor: colors.pink,
    alignItems: "center",
    justifyContent: "center",
    shadowColor: colors.pink,
    shadowOpacity: 0.4,
    shadowRadius: 14,
    shadowOffset: { width: 0, height: 5 },
    elevation: 6,
  },
  lockedBtn: {
    height: 52,
    borderRadius: radius.pill,
    backgroundColor: colors.cardAlt,
    alignItems: "center",
    justifyContent: "center",
    flexDirection: "row",
    gap: 8,
  },
});
