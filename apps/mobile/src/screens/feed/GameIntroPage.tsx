import { LinearGradient } from "expo-linear-gradient";
import { useEffect, useState } from "react";
import { Alert, StyleSheet, Text, View } from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import { FeedGame, isApiError } from "../../api";
import { FriendPickerModal } from "../../components/FriendPickerModal";
import { GameFeedSocial } from "../../components/GameFeedSocial";
import { PrimaryButton } from "../../components/PrimaryButton";
import { TimerPill } from "../../components/MajaLogo";
import { useApp } from "../../context/AppContext";
import { useAuth } from "../../context/AuthContext";
import { useLanguage } from "../../context/LanguageContext";
import { prefersReducedMotion } from "../../game/ui/feedback";
import { prefetchGame } from "../../game/platform/prefetchGame";
import { localizeGame } from "../../i18n/games";
import { fill } from "../../i18n/strings";
import { capture } from "../../lib/analytics";
import { createChallenge } from "../../lib/challenges";
import { lineHeightFor } from "../../lib/promptSize";
import { colors, radius, spacing } from "../../theme/colors";
import { feedCard, type } from "../../theme/typography";

const TAG_EMOJI: Record<string, string> = {
  ARCADE: "🎮",
  PUZZLE: "🧩",
  TRIVIA: "💡",
  WORD: "🔤",
  MOVIES: "🎬",
  MUSIC: "🎵",
  SOCIAL: "✨",
  FOOD: "🍜",
  SPORTS: "🏏",
  GAME: "🎯",
};

type Props = {
  item: FeedGame;
  height: number;
  onStart: () => void;
  /** Create challenge then start the same game with the shared seed. */
  onChallengeStart?: (challenge: { id: string; seed: string }) => void;
  onSignIn?: () => void;
  /** When true, warm engine + content so Play starts without a loading gate. */
  isActive?: boolean;
};

function tagFrom(item: FeedGame): string {
  const tag = item.config?.tag ?? item.config?.genre;
  if (typeof tag === "string" && tag.trim()) return String(tag).toUpperCase();
  return "GAME";
}

function modeLabel(item: FeedGame, t: (key: "endless" | "finite") => string): string {
  return item.config?.mode === "endless" ? t("endless") : t("finite");
}

function modeHint(item: FeedGame, t: (key: "endAnytime" | "rounds" | "puzzles" | "wordsCount" | "oneLevel") => string): string {
  if (item.config?.mode === "endless") return t("endAnytime");
  const q = item.config?.questions ?? item.config?.roundCount;
  const levels = item.config?.levels;
  const words = item.config?.wordsToFind;
  if (typeof q === "number") return fill(t("rounds"), { count: q });
  if (typeof levels === "number") return fill(t("puzzles"), { count: levels });
  if (typeof words === "number") return fill(t("wordsCount"), { count: words });
  return t("oneLevel");
}

/** Per-screen / per-round timer from feed config (`timeLimitSec` drives engines; `timerSec` is display-only). */
function timerSec(item: FeedGame): number | null {
  for (const key of ["timeLimitSec", "timerSec"] as const) {
    const n = item.config?.[key];
    if (typeof n === "number" && Number.isFinite(n) && n > 0) return Math.round(n);
  }
  return null;
}

function Stat({ value, label, color }: { value: string; label: string; color: string }) {
  const { fonts: ui } = useLanguage();
  return (
    <View style={styles.stat}>
      <Text
        style={[type.statsSm, styles.statValue, { color, fontFamily: ui.bodyBold }]}
        numberOfLines={1}
        adjustsFontSizeToFit
        minimumFontScale={0.65}
      >
        {value}
      </Text>
      <Text style={[type.micro, styles.statLabel, { fontFamily: ui.bodyMedium }]} numberOfLines={1}>
        {label}
      </Text>
    </View>
  );
}

export function GameIntroPage({ item: raw, height, onStart, onChallengeStart, onSignIn, isActive }: Props) {
  const { language, t, fonts: ui } = useLanguage();
  const { isSignedIn } = useAuth();
  const { friends, refreshFriends } = useApp();
  const [pickerOpen, setPickerOpen] = useState(false);
  const [busyFriend, setBusyFriend] = useState<string | null>(null);
  const item = localizeGame(raw, language);
  const rawTag = tagFrom(raw);
  const tag = rawTag === "GAME" ? t("gameTag") : tagFrom(item);
  const artEmoji = TAG_EMOJI[rawTag] ?? "🎯";
  const secs = timerSec(item);
  const titleSize = feedCard.promptMax;

  useEffect(() => {
    if (!isActive) return;
    prefetchGame(raw);
  }, [isActive, raw.key, raw.engine, raw.variation]);

  async function challengeFriend(userId: string, name: string) {
    setBusyFriend(userId);
    capture("friend_challenge_send_started", {
      entry_point: "feed_game_card",
      game_id: raw.key,
    });
    try {
      const created = await createChallenge({
        opponentUserId: userId,
        gameKey: raw.key,
        shareMethod: "feed_game_card",
        entryPoint: "feed_game_card",
      });
      setPickerOpen(false);
      Alert.alert(t("challengeFriend"), fill(t("challengeSent"), { name }));
      onChallengeStart?.({ id: created.id, seed: created.seed });
    } catch (e) {
      capture("friend_challenge_send_failed", {
        entry_point: "feed_game_card",
        game_id: raw.key,
        reason: isApiError(e) ? e.code : "unknown",
      });
      Alert.alert(t("challengeFriend"), isApiError(e) ? e.userMessage : t("challengeSendFailed"));
    } finally {
      setBusyFriend(null);
    }
  }

  return (
    <View style={[styles.page, { height }]}>
      <LinearGradient colors={["rgba(255,77,141,0.12)", "transparent", colors.background]} style={StyleSheet.absoluteFill} />
      <View style={styles.glowOrb} />
      <Animated.View
        entering={isActive && !prefersReducedMotion() ? FadeInDown.duration(280) : undefined}
        style={styles.card}
      >
        <View style={styles.artBand}>
          <LinearGradient
            colors={["rgba(255,77,141,0.22)", "rgba(198,255,61,0.12)", "transparent"]}
            start={{ x: 0, y: 0 }}
            end={{ x: 1, y: 1 }}
            style={StyleSheet.absoluteFill}
          />
          <Text style={styles.artEmoji}>{artEmoji}</Text>
          <Text style={[type.hero, styles.artInitial]}>{item.title.slice(0, 1).toUpperCase()}</Text>
        </View>
        <Text
          style={[
            feedCard.prompt,
            {
              color: colors.paper,
              marginTop: spacing.md,
              fontFamily: ui.display,
              fontSize: titleSize,
              lineHeight: lineHeightFor(item.title, titleSize),
            },
          ]}
          numberOfLines={2}
          adjustsFontSizeToFit
          minimumFontScale={0.7}
        >
          {item.title}
        </Text>
        <Text
          style={[feedCard.lede, { color: colors.lilac, marginTop: spacing.sm, fontFamily: ui.body }]}
          numberOfLines={2}
        >
          {item.blurb}
        </Text>
        <View style={styles.statsRow}>
          <Stat value={modeHint(item, t)} label={t("statPlay")} color={colors.lime} />
          <Stat value={modeLabel(item, t)} label={t("statMode")} color={colors.pink} />
          {secs != null ? (
            <Stat value={t("finishFast")} label={t("statTime")} color={colors.paper} />
          ) : (
            <Stat value={t("percentile")} label={t("statScore")} color={colors.paper} />
          )}
        </View>
        <PrimaryButton
          label={t("joinGame")}
          onPress={onStart}
          trailingIcon="arrow-forward"
          variant="success"
          style={{ marginTop: spacing.xl }}
        />
        {onChallengeStart ? (
          <PrimaryButton
            label={t("challengeFriend")}
            variant="secondary"
            icon="flash-outline"
            onPress={() => {
              capture("friend_challenge_clicked", {
                entry_point: "feed_game_card",
                is_signed_in: Boolean(isSignedIn),
                game_id: raw.key,
              });
              void refreshFriends();
              setPickerOpen(true);
            }}
            style={{ marginTop: spacing.sm }}
          />
        ) : null}
      </Animated.View>
      <GameFeedSocial
        item={item}
        onSignIn={onSignIn}
        onChallengeStart={onChallengeStart}
      />
      <View style={styles.editorial}>
        <View style={styles.editorialLeft}>
          <View style={styles.editorialBadge}>
            <Text style={styles.editorialBadgeText}>{item.title.slice(0, 1).toUpperCase()}</Text>
          </View>
          <View style={styles.editorialCopy}>
            <Text style={[styles.editorialTitle, { fontFamily: ui.bodyBold }]} numberOfLines={1}>
              {item.title}
            </Text>
            <Text style={[styles.editorialSubtitle, { fontFamily: ui.bodyMedium }]} numberOfLines={1}>
              {tag}
            </Text>
          </View>
        </View>
        <TimerPill active={Boolean(isActive)} resetKey={item.key} />
      </View>
      <FriendPickerModal
        visible={pickerOpen}
        friends={friends}
        signedIn={isSignedIn}
        busyUserId={busyFriend}
        onClose={() => setPickerOpen(false)}
        onSignIn={onSignIn}
        onSelect={(f) => void challengeFriend(f.userId, f.displayName)}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  page: {
    backgroundColor: colors.background,
    paddingHorizontal: spacing.margin,
    paddingTop: 100,
    justifyContent: "center",
  },
  glowOrb: {
    position: "absolute",
    top: 80,
    right: -40,
    width: 180,
    height: 180,
    borderRadius: 90,
    backgroundColor: "rgba(198,255,61,0.12)",
  },
  card: {
    backgroundColor: colors.card,
    borderRadius: 28,
    borderWidth: 1,
    borderColor: "rgba(42, 27, 78, 0.9)",
    paddingHorizontal: 24,
    paddingVertical: 28,
    gap: spacing.sm,
    overflow: "hidden",
    flexShrink: 1,
    maxHeight: "100%",
  },
  artBand: {
    height: 96,
    marginHorizontal: -24,
    marginTop: -28,
    marginBottom: spacing.sm,
    backgroundColor: colors.cardAlt,
    borderBottomWidth: 1,
    borderBottomColor: colors.line,
    alignItems: "center",
    justifyContent: "center",
    overflow: "hidden",
  },
  artEmoji: { fontSize: 36, marginBottom: 2 },
  artInitial: {
    position: "absolute",
    right: 18,
    bottom: 8,
    color: colors.lime,
    fontSize: 48,
    opacity: 0.18,
  },
  statsRow: { flexDirection: "row", gap: spacing.sm, marginTop: spacing.md },
  stat: {
    flex: 1,
    minWidth: 0,
    backgroundColor: colors.cardAlt,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.line,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.xs,
    alignItems: "center",
    gap: 2,
    overflow: "hidden",
  },
  statValue: { textAlign: "center", width: "100%", lineHeight: 20 },
  statLabel: { color: colors.lilac, textAlign: "center", width: "100%" },
  editorial: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    marginTop: 16,
  },
  editorialLeft: { flexDirection: "row", alignItems: "center", gap: 12, flex: 1, minWidth: 0 },
  editorialBadge: {
    width: 40,
    height: 40,
    borderRadius: 12,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.lime,
  },
  editorialBadgeText: { color: colors.background, fontSize: 16, fontWeight: "700" },
  editorialCopy: { flex: 1, minWidth: 0, gap: 2 },
  editorialTitle: { color: colors.paper, ...feedCard.editorialTitle, fontWeight: "700" },
  editorialSubtitle: { color: "rgba(255,255,255,0.6)", ...feedCard.editorialSubtitle },
});
