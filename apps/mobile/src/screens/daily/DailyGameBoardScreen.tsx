import Ionicons from "@expo/vector-icons/Ionicons";
import * as Haptics from "expo-haptics";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import {
  api,
  type DailyLeaderboard,
  type DailyLeaderboardEntry,
  type FeedGame,
} from "../../api";
import { AvatarImage } from "../../components/AvatarImage";
import { BackLink } from "../../components/BackLink";
import { GuestGate } from "../../components/GuestGate";
import { PrimaryButton } from "../../components/PrimaryButton";
import { ScreenLoading } from "../../components/ScreenLoading";
import { useApp } from "../../context/AppContext";
import { useLanguage } from "../../context/LanguageContext";
import { fill } from "../../i18n/strings";
import { capture } from "../../lib/analytics";
import { canLaunchGame, resolveFeedGame } from "../../lib/gameCatalog";
import { scoreShareBody } from "../../lib/shareMessage";
import { shareTextMessage } from "../../lib/shareMedia";
import type { SaveState } from "../../game/session/submitQueue";
import { prefersReducedMotion } from "../../game/ui/feedback";
import { colors, feedSpec, radius, spacing } from "../../theme/colors";
import { fonts, type } from "../../theme/typography";
import type { BattleCategory } from "../battle/categories";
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
  /** When true, treat as post-play result (share + next-game CTA). */
  resultMode?: boolean;
  /** Just-finished play — keep scorecard filled until leaderboard refresh lands. */
  pendingResult?: { score: number; durationMs?: number; rank?: number | null } | null;
  saveState?: SaveState;
  saveMessage?: string;
  onRetrySave?: () => void;
  retryingSave?: boolean;
  /** After a finish, offer the next Daily challenge instead of a locked score button. */
  nextChallengeTitle?: string | null;
  onPlayNext?: (signal: AbortSignal) => void | Promise<void>;
};

function formatAvg(entries: DailyLeaderboardEntry[]): string {
  const times = entries.map((e) => e.durationMs).filter((n): n is number => typeof n === "number" && n > 0);
  if (!times.length) return "—";
  return formatSolveTime(Math.round(times.reduce((a, b) => a + b, 0) / times.length));
}

function Row({
  entry,
  streakLabel,
  progressLabel,
}: {
  entry: DailyLeaderboardEntry;
  streakLabel?: string | null;
  progressLabel?: string | null;
}) {
  const fast =
    entry.isYou && typeof entry.durationMs === "number" && entry.durationMs > 0 && entry.durationMs < 15_000;
  return (
    <View style={[styles.row, entry.isYou && styles.youRow]}>
      <Text style={[styles.rank, { color: entry.isYou ? colors.pink : colors.lilac }]}>
        {entry.rank ?? "—"}
      </Text>
      <AvatarImage displayName={entry.displayName} avatarKey={entry.avatarKey} size={40} />
      <View style={styles.rowMain}>
        <View style={styles.nameRow}>
          <Text style={[type.bodyLg, styles.name]} numberOfLines={1}>
            {entry.isYou ? "You" : entry.displayName}
          </Text>
          <View style={[styles.scorePill, entry.isYou && styles.scorePillYou]}>
            <Text style={[styles.score, { color: entry.isYou ? colors.pink : colors.lime }]}>
              {entry.score}
            </Text>
          </View>
        </View>
        <View style={styles.statRow}>
          {streakLabel ? (
            <View style={styles.statChip}>
              <Ionicons name="flame" size={12} color="#FF8A5C" />
              <Text style={styles.statChipText}>{streakLabel}</Text>
            </View>
          ) : null}
          {progressLabel ? (
            <View style={styles.statChip}>
              <Ionicons name="checkmark-circle" size={12} color={colors.lime} />
              <Text style={styles.statChipText}>{progressLabel}</Text>
            </View>
          ) : null}
          <View style={styles.statChip}>
            <Ionicons
              name={fast ? "flash" : "time-outline"}
              size={12}
              color={fast ? colors.lime : colors.lilac}
            />
            <Text style={[styles.statChipText, fast && { color: colors.lime }]}>
              {formatSolveTime(entry.durationMs)}
            </Text>
          </View>
        </View>
      </View>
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
  resultMode = false,
  pendingResult = null,
  saveState = "saved",
  saveMessage,
  onRetrySave,
  retryingSave = false,
  nextChallengeTitle = null,
  onPlayNext,
}: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();
  const { streak } = useApp();
  const reduced = prefersReducedMotion();
  const [board, setBoard] = useState<DailyLeaderboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [launching, setLaunching] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [error, setError] = useState("");
  const nextLaunch = useRef<AbortController | null>(null);

  useEffect(() => () => nextLaunch.current?.abort(), []);

  const load = useCallback(
    async (soft = false) => {
      if (!signedIn) {
        setLoading(false);
        return;
      }
      if (!soft) setLoading(true);
      setError("");
      try {
        const res = await api<DailyLeaderboard>(
          `/v1/leaderboards/daily/${encodeURIComponent(gameKey)}`,
        );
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

  const locked = board?.locked === true || board?.played === true || (resultMode && saveState === "saved");
  const you = board?.you ?? null;
  const scoredYou: {
    score: number;
    durationMs?: number;
    rank?: number | null;
    shareTier?: DailyLeaderboardEntry["shareTier"];
  } | null = you
    ? you
    : pendingResult
      ? {
          score: pendingResult.score,
          durationMs: pendingResult.durationMs,
          rank: pendingResult.rank ?? null,
          shareTier: null,
        }
      : null;
  const avgTime = useMemo(() => formatAvg(board?.entries ?? []), [board?.entries]);
  /** Two ranks above + you + two ranks below (clamp at board edges). */
  const visibleEntries = useMemo(() => {
    const list = board?.entries ?? [];
    if (!list.length || expanded) return list;
    const youIndex = list.findIndex((e) => e.isYou);
    if (youIndex < 0) {
      // Not played / not on board yet — show a short top preview.
      return list.slice(0, 5);
    }
    const start = Math.max(0, youIndex - 2);
    const end = Math.min(list.length, youIndex + 3);
    return list.slice(start, end);
  }, [board?.entries, expanded]);
  const youListed = Boolean(you && board?.entries.some((e) => e.isYou));

  const yourProgress = locked ? "1/1" : null;

  const handlePlayCurrent = async () => {
    if (locked || launching || loading) return;
    if (!signedIn) {
      onSignIn();
      return;
    }
    if (!board) {
      await load();
      return;
    }
    setLaunching(true);
    try {
      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
      const game = await resolveFeedGame(gameKey, { title: gameTitle });
      if (!canLaunchGame(game)) {
        setError(t("dailyGameUnavailable"));
        capture("daily_launch_failed", {
          category_id: category.id,
          game_id: gameKey,
          reason: "game_unavailable",
          entry_point: "daily_board",
        });
        return;
      }
      onPlay(game);
    } catch {
      setError(t("dailyGameUnavailable"));
      capture("daily_launch_failed", {
        category_id: category.id,
        game_id: gameKey,
        reason: "resolve_error",
        entry_point: "daily_board",
      });
    } finally {
      setLaunching(false);
    }
  };

  const handlePlayNext = async () => {
    if (launching || nextLaunch.current || !onPlayNext) return;
    const launch = new AbortController();
    nextLaunch.current = launch;
    setLaunching(true);
    try {
      await onPlayNext(launch.signal);
    } catch {
      if (!launch.signal.aborted) setError(t("dailyGameUnavailable"));
    } finally {
      nextLaunch.current = null;
      if (!launch.signal.aborted) setLaunching(false);
    }
  };

  const handleShare = async () => {
    if (sharing || !scoredYou) return;
    setSharing(true);
    try {
      const score = scoredYou.score;
      const brag =
        scoredYou.shareTier === "top1" || scoredYou.shareTier === "top5"
          ? fill(t(scoredYou.shareTier === "top1" ? "shareTop1" : "shareTop5"), {
              score,
              title: gameTitle,
              rank: scoredYou.rank ?? "",
            })
          : fill(t("sharePlain"), { score, title: gameTitle });
      capture("share_clicked", {
        button_location: resultMode ? "daily_result" : "daily_board",
        share_medium: "native_share",
        game_id: gameKey,
        category_id: category.id,
        rank: scoredYou.rank ?? null,
        share_tier: scoredYou.shareTier ?? null,
      });
      await shareTextMessage(scoreShareBody(brag));
    } catch {
      /* user cancelled or share unavailable */
    } finally {
      setSharing(false);
    }
  };

  const showHelp = () => {
    capture("daily_scorecard_help_opened", {
      game_id: gameKey,
      category_id: category.id,
      result_mode: Boolean(resultMode),
    });
    Alert.alert(t("dailyScorecard"), t("dailyScoreHelp"));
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

  const showScorecard = Boolean(scoredYou || locked || resultMode);
  const streakForYou =
    streak > 0 ? fill(t("dailyInARow"), { count: streak }) : fill(t("dailyInARow"), { count: 1 });

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <BackLink onPress={onBack} />
        <Text style={[type.bodyLg, styles.headerTitle, { fontFamily: ui.display }]} numberOfLines={1}>
          {gameTitle}
        </Text>
        <Pressable
          onPress={() => void handleShare()}
          disabled={!scoredYou || sharing}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel={t("shareScoreInstead")}
          style={[styles.shareBtn, (!scoredYou || sharing) && { opacity: 0.35 }]}
        >
          <Ionicons name="share-social-outline" size={22} color={colors.paper} />
        </Pressable>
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
        {showScorecard ? (
          <Animated.View
            entering={reduced ? undefined : FadeInDown.duration(260)}
            style={styles.scorecardWrap}
          >
            <View style={styles.scorecardBadge} pointerEvents="none">
              <View style={styles.scorecardBadgePill}>
                <Text style={styles.scorecardBadgeText}>{t("dailyScorecard")}</Text>
              </View>
            </View>
            <View style={styles.scorecard}>
              <Pressable
                onPress={showHelp}
                style={styles.helpBtn}
                accessibilityRole="button"
                accessibilityLabel={t("dailyScoreHelp")}
                hitSlop={8}
              >
                <Ionicons name="help" size={14} color={colors.paper} />
              </Pressable>
              <View style={styles.scorecardRow}>
                <View style={styles.scoreStat}>
                  <Text style={styles.scoreStatLabel}>{t("dailyPointsScored")}</Text>
                  <Text style={[styles.scoreStatValue, { color: colors.pink }]}>
                    {scoredYou?.score ?? "—"}
                  </Text>
                </View>
                <View style={styles.scoreDivider} />
                <View style={styles.scoreStat}>
                  <Text style={styles.scoreStatLabel}>{t("dailyYourRank")}</Text>
                  <Text style={[styles.scoreStatValue, { color: colors.lime }]}>
                    {scoredYou?.rank ? `#${scoredYou.rank}` : "—"}
                  </Text>
                  {scoredYou?.shareTier === "top1" || scoredYou?.shareTier === "top5" ? (
                    <Text style={styles.tierHint}>
                      {scoredYou.shareTier === "top1" ? t("dailyTop1") : t("dailyTop5")}
                    </Text>
                  ) : null}
                </View>
                <View style={styles.scoreDivider} />
                <View style={styles.scoreStat}>
                  <Text style={styles.avgHint}>
                    {t("dailyAvgTime")} {avgTime}
                  </Text>
                  <Text style={styles.scoreStatLabel}>{t("dailySolveTime")}</Text>
                  <Text style={[styles.scoreStatValue, { color: colors.pink }]}>
                    {formatSolveTime(scoredYou?.durationMs)}
                  </Text>
                </View>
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

        {resultMode && saveState !== "saved" ? (
          <View style={{ gap: spacing.sm }} accessibilityRole="alert">
            <Text style={[type.bodySm, { color: colors.pink }]}>
              {saveMessage ?? (saveState === "queued" ? t("couldntSaveScore") : "This score couldn't be recorded.")}
            </Text>
            {saveState === "queued" && onRetrySave ? (
              <PrimaryButton
                label={retryingSave ? t("saving") : t("trySavingNow")}
                variant="secondary"
                busy={retryingSave}
                onPress={onRetrySave}
              />
            ) : null}
          </View>
        ) : null}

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
              <Row
                key={entry.userId}
                entry={entry}
                streakLabel={entry.isYou ? streakForYou : null}
                progressLabel={entry.isYou ? yourProgress : null}
              />
            ))}
            {you && !youListed && !you.hidden ? (
              <Row entry={you} streakLabel={streakForYou} progressLabel={yourProgress} />
            ) : null}
            {(board.entries?.length ?? 0) > visibleEntries.length || expanded ? (
              <Pressable
                onPress={() => setExpanded((v) => !v)}
                style={styles.seeAll}
                accessibilityRole="button"
              >
                <Text style={[type.bodySm, { color: colors.pink }]}>
                  {expanded ? t("dailySeeLess") : t("dailySeeAll")}
                </Text>
                <Ionicons
                  name={expanded ? "chevron-up" : "chevron-down"}
                  size={16}
                  color={colors.pink}
                />
              </Pressable>
            ) : null}
          </View>
        ) : null}
      </ScrollView>

      <View style={[styles.footer, { paddingBottom: Math.max(insets.bottom, 12) }]}>
        {(resultMode || locked) && nextChallengeTitle && onPlayNext ? (
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ busy: launching }}
            disabled={launching}
            onPress={() => void handlePlayNext()}
            style={({ pressed }) => [
              styles.playCta,
              launching && { opacity: 0.55 },
              pressed && { opacity: 0.92, transform: [{ scale: 0.98 }] },
            ]}
          >
            <View style={styles.ctaIcon}>
              <Ionicons name="flash" size={16} color={colors.paper} />
            </View>
            <Text style={[type.button, { color: colors.paper, fontFamily: ui.bodyBold, fontSize: 16 }]}>
              {launching ? "…" : `${t("dailyPlay")} ${nextChallengeTitle}`}
            </Text>
          </Pressable>
        ) : locked ? (
          <View style={styles.lockedBtn}>
            <Ionicons name="lock-closed" size={18} color={colors.lilac} />
            <Text style={[type.button, { color: colors.lilac, fontFamily: ui.bodyBold }]}>
              {t("dailyScoreLocked")}
            </Text>
          </View>
        ) : (
          <Pressable
            accessibilityRole="button"
            onPress={() => void handlePlayCurrent()}
            disabled={launching || loading}
            style={({ pressed }) => [
              styles.playCta,
              (launching || loading) && { opacity: 0.55 },
              pressed && { opacity: 0.92, transform: [{ scale: 0.98 }] },
            ]}
          >
            <View style={styles.ctaIcon}>
              <Ionicons name={category.icon} size={16} color={colors.paper} />
            </View>
            <Text style={[type.button, { color: colors.paper, fontFamily: ui.bodyBold, fontSize: 16 }]}>
              {launching || loading ? "…" : board ? `${t("dailyPlay")} ${gameTitle}` : t("retry")}
            </Text>
          </Pressable>
        )}
        {onBackHome ? (
          <Pressable onPress={onBackHome} style={styles.homeLink} accessibilityRole="button">
            <Text style={[type.bodySm, { color: colors.lilac }]}>{t("dailyBackHome")}</Text>
          </Pressable>
        ) : null}
      </View>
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
    gap: spacing.sm,
  },
  headerTitle: { flex: 1, color: colors.paper, textAlign: "center" },
  shareBtn: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  scroll: {
    paddingHorizontal: spacing.margin,
    paddingBottom: 150,
    gap: spacing.md,
    paddingTop: 10,
  },
  scorecardWrap: {
    marginTop: 8,
    paddingTop: 12,
  },
  scorecard: {
    backgroundColor: colors.card,
    borderRadius: 24,
    paddingTop: spacing.lg + 4,
    paddingBottom: spacing.md,
    paddingHorizontal: spacing.md,
    borderWidth: 1,
    borderColor: "rgba(255,77,141,0.28)",
    gap: spacing.sm,
  },
  scorecardBadge: {
    position: "absolute",
    top: 0,
    left: 0,
    right: 0,
    zIndex: 2,
    alignItems: "center",
  },
  scorecardBadgePill: {
    backgroundColor: colors.pink,
    paddingHorizontal: 16,
    paddingVertical: 6,
    borderRadius: radius.pill,
    minWidth: 140,
    alignItems: "center",
  },
  scorecardBadgeText: {
    color: colors.paper,
    fontFamily: fonts.bodyBold,
    fontSize: 12,
    letterSpacing: 0.3,
  },
  helpBtn: {
    position: "absolute",
    top: 14,
    left: 14,
    width: 28,
    height: 28,
    borderRadius: 14,
    backgroundColor: colors.pink,
    alignItems: "center",
    justifyContent: "center",
    zIndex: 1,
  },
  scorecardRow: { flexDirection: "row", alignItems: "stretch", marginTop: 4 },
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
    paddingVertical: 12,
    paddingHorizontal: 12,
    borderWidth: 1,
    borderColor: colors.line,
  },
  youRow: {
    borderColor: colors.pink,
    backgroundColor: "rgba(255,77,141,0.08)",
  },
  rank: { width: 28, fontFamily: fonts.mono, fontSize: 14, textAlign: "center" },
  rowMain: { flex: 1, gap: 4 },
  nameRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  name: { color: colors.paper, fontSize: 15, flex: 1 },
  score: { fontFamily: fonts.mono, fontSize: 14, minWidth: 24, textAlign: "center" },
  scorePill: {
    minWidth: 36,
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: radius.pill,
    backgroundColor: "rgba(198,255,61,0.12)",
    alignItems: "center",
  },
  scorePillYou: {
    backgroundColor: "rgba(255,77,141,0.16)",
  },
  seeAll: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
    paddingVertical: 8,
  },
  statRow: { flexDirection: "row", alignItems: "center", flexWrap: "wrap", gap: 10 },
  statChip: { flexDirection: "row", alignItems: "center", gap: 3 },
  statChipText: { color: colors.lilac, fontSize: 11, fontFamily: fonts.body },
  homeLink: { alignItems: "center", paddingVertical: 10 },
  footer: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
    paddingHorizontal: spacing.margin,
    paddingTop: spacing.sm,
    backgroundColor: "rgba(20,10,31,0.96)",
    borderTopWidth: 1,
    borderTopColor: colors.line,
  },
  playCta: {
    height: 56,
    borderRadius: radius.pill,
    backgroundColor: colors.pink,
    alignItems: "center",
    justifyContent: "center",
    flexDirection: "row",
    gap: 10,
    shadowColor: colors.pink,
    shadowOpacity: 0.4,
    shadowRadius: 14,
    shadowOffset: { width: 0, height: 5 },
    elevation: 6,
  },
  ctaIcon: {
    width: 28,
    height: 28,
    borderRadius: 8,
    backgroundColor: "rgba(255,255,255,0.18)",
    alignItems: "center",
    justifyContent: "center",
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
