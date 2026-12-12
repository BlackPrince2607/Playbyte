import Ionicons from "@expo/vector-icons/Ionicons";
import { LinearGradient } from "expo-linear-gradient";
import { useCallback, useEffect, useRef, useState } from "react";
import { Image, StyleSheet, Text, View } from "react-native";
import { api, FeedMoment, isShareCancelled, shareErrorMessage, ShareCardResponse } from "../../api";
import { ActionRail } from "../../components/ActionRail";
import { AnswerButton } from "../../components/AnswerButton";
import { CommentsSheet } from "../../components/CommentsSheet";
import { FriendPickerModal } from "../../components/FriendPickerModal";
import { TimerPill } from "../../components/MajaLogo";
import { ScreenLoading } from "../../components/ScreenLoading";
import { useApp } from "../../context/AppContext";
import { useAuth } from "../../context/AuthContext";
import { displayCopy } from "../../lib/displayLang";
import { scoreLocalVote } from "../../lib/localResponses";
import { momentStatus, pairUp } from "../../lib/momentCard";
import { promptMinFontScale, promptTextStyle } from "../../lib/promptSize";
import { seededCount, withSeededCrowd } from "../../lib/seededEngagement";
import { recordShare, setLike } from "../../lib/social";
import { ensureLocalShareUri } from "../../lib/shareLocalFile";
import { shareImageWithMessage, shareTextMessage } from "../../lib/shareMedia";
import { momentShareCaption } from "../../lib/shareMessage";
import { useSharePoster } from "../../lib/useSharePoster";
import type { SharePosterSpec } from "../../components/SharePoster";
import { useMountedRef } from "../../lib/useMounted";
import { useLanguage } from "../../context/LanguageContext";
import { categoryName } from "../../i18n/categories";
import { capture } from "../../lib/analytics";
import { colors, radius, spacing } from "../../theme/colors";
import { feedCard } from "../../theme/typography";

const POLL_MS = 3000;
const PROMPT_LINES = 5;

type Props = {
  item: FeedMoment;
  height: number;
  isActive: boolean;
  onSignIn?: () => void;
  /** Opens Compete challenge flow with this friend preselected. */
  onChallengeFriend?: (friendId: string) => void;
};

export function MomentFeedPage({ item, height, isActive, onSignIn, onChallengeFriend }: Props) {
  const { t, language, fonts: ui } = useLanguage();
  const { respond, engagementFor, updateEngagement, friends, refreshFriends } = useApp();
  const { isSignedIn, user } = useAuth();
  const mounted = useMountedRef();
  const engagement = engagementFor(item);
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const likeInflight = useRef(false);
  const pollInflight = useRef(false);
  const [local, setLocal] = useState(item);
  const [respondError, setRespondError] = useState("");
  const [shareError, setShareError] = useState("");
  const [sharing, setSharing] = useState(false);
  const [pendingOptionId, setPendingOptionId] = useState<string | null>(null);
  const shareInflight = useRef(false);
  const { captureShareCard, sharePoster } = useSharePoster();
  const answered = Boolean(local.myOptionId);
  const picking = Boolean(pendingOptionId);
  // Polls reveal immediately; quizzes keep pending until correct/wrong can paint together.
  const showResults = answered && !picking;
  const crowd = withSeededCrowd(local);
  const total = crowd.totalResponses;
  const isQuiz =
    local.tags?.some((t) => t.slug === "quiz" || t.slug === "trivia") ??
    local.scoringMode === "correct_option";
  const contentTag = local.tags?.[0];
  const tagSlug = contentTag?.slug;
  const isTriviaTag = tagSlug === "trivia";
  const isQuizTag = tagSlug === "quiz" || (!contentTag && isQuiz);
  const myOption = local.options.find((o) => o.id === local.myOptionId);
  const selectedId = pendingOptionId ?? local.myOptionId ?? null;

  useEffect(() => {
    // Quiz: ignore optimistic feed patches until correct/wrong can paint together.
    if (pendingOptionId) {
      if (
        isQuiz &&
        item.myOptionId === pendingOptionId &&
        item.result?.correctOptionId
      ) {
        setLocal(item);
        setPendingOptionId(null);
      }
      return;
    }
    setLocal((prev) => {
      // Keep a quieter prefetched crowd if the feed item is still empty/stale.
      if (
        prev.id === item.id &&
        prev.result &&
        (!item.result || (item.result.totalResponses ?? 0) < (prev.result.totalResponses ?? 0))
      ) {
        return { ...item, result: prev.result };
      }
      return item;
    });
    setRespondError("");
    setShareError("");
  }, [item, pendingOptionId, isQuiz]);

  // Prefetch + silent refresh while the card is on screen — never tied to a tap.
  useEffect(() => {
    if (!isActive) return;

    let cancelled = false;

    async function pollOnce() {
      if (cancelled || pollInflight.current) return;
      pollInflight.current = true;
      try {
        const snap = await api<{
          totalResponses: number;
          optionCounts: Record<string, number>;
          correctOptionId?: string | null;
        }>(`/v1/moments/${item.id}/result`);
        if (!mounted.current || cancelled) return;
        setLocal((prev) => ({
          ...prev,
          result: {
            totalResponses: snap.totalResponses,
            optionCounts: snap.optionCounts,
            volumeState: prev.result?.volumeState,
            joinedLastMinute: prev.result?.joinedLastMinute,
            // API only returns the key after the user has answered a quiz.
            correctOptionId: snap.correctOptionId ?? prev.result?.correctOptionId,
          },
        }));
        // Quiz: reveal only once the correct option is known.
        if (pendingOptionId && snap.correctOptionId) {
          setPendingOptionId(null);
        }
      } catch {
        /* polling is best-effort — seeded crowd still paints instantly */
      } finally {
        pollInflight.current = false;
      }
    }

    void pollOnce();
    const id = setInterval(() => void pollOnce(), POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [isActive, pendingOptionId, item.id, mounted]);

  async function pick(optionId: string) {
    if (answered || picking) return;
    setRespondError("");

    if (isQuiz) {
      // Hold until correct/wrong arrives so we never flash "Your answer".
      setPendingOptionId(optionId);
      const outcome = await respond(item.id, optionId);
      if (!mounted.current) return;
      if (outcome.ok && outcome.result) {
        const snap = outcome.result;
        setLocal((prev) => ({
          ...prev,
          myOptionId: optionId,
          result: {
            totalResponses: snap.totalResponses,
            optionCounts: snap.optionCounts,
            volumeState: snap.volumeState,
            joinedLastMinute: snap.joinedLastMinute,
            correctOptionId: snap.correctOptionId,
          },
        }));
        capture("moment_quiz_answered", {
          moment_id: item.id,
          category: local.category?.slug ?? null,
          is_correct: snap.correctOptionId ? optionId === snap.correctOptionId : null,
          outcome: "answered",
        });
        if (!snap.correctOptionId) return;
        setPendingOptionId(null);
        return;
      }
      setLocal((prev) => scoreLocalVote(prev, optionId));
      capture("moment_quiz_answered", {
        moment_id: item.id,
        category: local.category?.slug ?? null,
        is_correct: null,
        outcome: "answered_optimistic",
      });
      if (!outcome.ok) void respond(item.id, optionId);
      // Still wait for the correct option (silent poll clears pending).
      return;
    }

    // Polls: show preloaded/seeded % immediately; server sync + silent refresh land later.
    setLocal((prev) => scoreLocalVote(prev, optionId));
    capture("poll_voted", {
      poll_id: item.id,
      category: local.category?.slug ?? null,
    });
    void respond(item.id, optionId).then((outcome) => {
      if (!outcome.ok) void respond(item.id, optionId);
    });
  }

  async function toggleLike() {
    if (likeInflight.current) return;
    likeInflight.current = true;
    const before = { likedByMe: engagement.likedByMe, likes: engagement.likes };
    const next = !before.likedByMe;
    updateEngagement(item.id, { likedByMe: next, likes: Math.max(0, before.likes + (next ? 1 : -1)) });
    try {
      const res = await setLike(item.id, next);
      updateEngagement(item.id, { likedByMe: res.liked, likes: res.likes });
      capture("moment_like_changed", { moment_id: item.id, liked: res.liked });
    } catch {
      updateEngagement(item.id, before);
    } finally {
      likeInflight.current = false;
    }
  }

  const onCommentTotal = useCallback(
    (comments: number) => updateEngagement(item.id, { comments }),
    [item.id, updateEngagement],
  );

  function momentShareSpec(): SharePosterSpec {
    const promptText = displayCopy(local.prompt, language) || local.prompt;
    const quiz = Boolean(isTriviaTag || isQuizTag || isQuiz);
    const chip = isTriviaTag ? t("triviaTag") : isQuizTag || isQuiz ? t("quizTag") : t("pollTag");
    const mine = local.options.find((o) => o.id === local.myOptionId);
    const lede = showResults
      ? displayCopy(mine?.label, language) || t("selected")
      : quiz
        ? t("pickQuizAnswer")
        : t("pickPollAnswer");
    const correctId = local.result?.correctOptionId;
    return {
      kind: "moment",
      prompt: promptText,
      promptImageUrl: local.promptImageUrl,
      chip,
      chipTone: quiz ? "quiz" : "poll",
      lede,
      answered: showResults,
      footer: t("shareMoment"),
      options: local.options.map((o) => {
        const count = crowd.optionCounts[o.id] ?? 0;
        const isCorrect = Boolean(correctId) && correctId === o.id;
        const isMine = local.myOptionId === o.id;
        return {
          id: o.id,
          label: displayCopy(o.label, language),
          imageUrl: o.imageUrl,
          percent: showResults && total > 0 ? Math.round((count / total) * 100) : undefined,
          selected: showResults && isMine,
          correct: showResults && quiz && isCorrect,
          incorrect: showResults && quiz && isMine && !isCorrect,
        };
      }),
    };
  }

  async function handleShare() {
    if (shareInflight.current || sharing) return;
    capture("share_clicked", {
      button_location: "moment_feed",
      share_medium: "image_card",
      user_id: user?.id ?? null,
    });
    shareInflight.current = true;
    setSharing(true);
    setShareError("");
    const prompt = displayCopy(local.prompt, language);
    const message = momentShareCaption(prompt, t("shareMoment"));
    const spec = momentShareSpec();
    try {
      let localUri: string | null = null;
      try {
        localUri = await captureShareCard(spec, `moment-${item.id}.png`);
      } catch {
        localUri = null;
      }
      if (!localUri && answered) {
        const card = await api<ShareCardResponse>(`/v1/moments/${item.id}/share-card`, { method: "POST" });
        localUri = await ensureLocalShareUri(card.assetUrl, `moment-${item.id}.png`);
      }
      if (localUri) {
        // Always send caption + Play Store link with the card (never image-only).
        await shareImageWithMessage({
          uri: localUri,
          message,
          mimeType: "image/png",
        });
      } else {
        await shareTextMessage(message);
      }
      recordShare(item.id)
        .then((r) => updateEngagement(item.id, { shares: r.shares }))
        .catch(() => {});
    } catch (e) {
      if (isShareCancelled(e)) return;
      // Card failed — still share text + download link.
      try {
        await shareTextMessage(message);
        recordShare(item.id)
          .then((r) => updateEngagement(item.id, { shares: r.shares }))
          .catch(() => {});
        return;
      } catch {
        /* fall through */
      }
      if (mounted.current) setShareError(shareErrorMessage(e));
    } finally {
      if (mounted.current) setSharing(false);
      shareInflight.current = false;
    }
  }

  const tagLabel = contentTag?.name
    ? categoryName(contentTag.slug, contentTag.name, language)
    : showResults
      ? t("hotTake")
      : categoryName(local.category?.slug, local.category?.name ?? "", language) || t("liveTag");
  const correctId = local.result?.correctOptionId;
  const disagreeingFriend = showResults
    ? local.friends?.find((f) => f.optionId && f.optionId !== local.myOptionId)
    : undefined;
  const imageOptions = local.options.some((o) => Boolean(o.imageUrl));
  const crowded = Boolean(local.promptImageUrl) || imageOptions || local.options.length > 3;
  const prompt = displayCopy(local.prompt, language);
  const promptStyle = promptTextStyle(prompt, { crowded });
  // Never fall back to raw label — that reintroduces the other language's script.
  const optionLabel = (label: string | null | undefined) => displayCopy(label, language);
  // While picking, stay on the unanswered copy so status + scores flip together once.
  const status = momentStatus(
    {
      respondError,
      shareError,
      answered: showResults,
      isQuiz,
      gotItRight: Boolean(correctId) && local.myOptionId === correctId,
      correctKnown: Boolean(correctId),
      friend: disagreeingFriend
        ? {
            name: disagreeingFriend.displayName,
            choice:
              optionLabel(local.options.find((o) => o.id === disagreeingFriend.optionId)?.label) ||
              t("somethingElse"),
          }
        : null,
      myChoice: myOption ? optionLabel(myOption.label) || t("selected") : null,
    },
    {
      pickQuizAnswer: t("pickQuizAnswer"),
      pickPollAnswer: t("pickPollAnswer"),
      correctExclaim: t("correctExclaim"),
      notThisTime: t("notThisTime"),
      friendChose: t("friendChose"),
    },
  );

  function renderOption(o: FeedMoment["options"][number], tile: boolean) {
    const label = optionLabel(o.label);
    if (!showResults) {
      return (
        <AnswerButton
          key={o.id}
          label={label}
          imageUrl={o.imageUrl}
          tile={tile}
          compact={local.options.length > 4}
          selected={selectedId === o.id}
          showCheck={selectedId === o.id}
          disabled={picking}
          onPress={() => void pick(o.id)}
        />
      );
    }
    const count = crowd.optionCounts[o.id] ?? 0;
    const isCorrect = Boolean(correctId) && correctId === o.id;
    const isMine = local.myOptionId === o.id;
    const revealQuiz = isQuiz && Boolean(correctId);
    return (
      <AnswerButton
        key={o.id}
        label={label}
        imageUrl={o.imageUrl}
        tile={tile}
        compact={local.options.length > 4}
        percent={total > 0 ? Math.round((count / total) * 100) : 0}
        selected={isMine}
        correct={revealQuiz ? isCorrect : false}
        incorrect={revealQuiz && isMine && !isCorrect}
        disabled
        // Quiz: tick only the right answer. Poll: tick the option you picked.
        showCheck={revealQuiz ? isCorrect : isMine}
      />
    );
  }

  const editorialTitle = local.category
    ? categoryName(local.category.slug, local.category.name, language)
    : isTriviaTag
      ? t("triviaTag")
      : isQuizTag
        ? t("quizTag")
        : tagLabel;
  const editorialKind = isTriviaTag
    ? t("triviaTag")
    : isQuizTag
      ? t("quizTag")
      : tagSlug === "poll"
        ? t("pollTag")
        : tagLabel;

  return (
    <View style={[styles.page, { height }]}>
      <View style={StyleSheet.absoluteFill}>
        <View style={[StyleSheet.absoluteFill, { backgroundColor: colors.background }]} />
        {local.promptImageUrl ? (
          <Image source={{ uri: local.promptImageUrl }} style={StyleSheet.absoluteFill} blurRadius={20} />
        ) : null}
        <LinearGradient
          colors={["rgba(255,77,141,0.10)", "transparent", "rgba(29,16,19,0.92)"]}
          style={StyleSheet.absoluteFill}
        />
        <View style={styles.ambientGlow} pointerEvents="none" />
      </View>

      <View style={styles.content}>
        <View style={styles.cardShell} collapsable={false}>
          <View style={[styles.card, !imageOptions && styles.cardCentered]}>
            {showResults ? <View style={styles.cardGlow} /> : null}
            <View style={styles.promptBlock}>
              {local.promptImageUrl ? (
                <Image
                  source={{ uri: local.promptImageUrl }}
                  style={[styles.promptImage, (imageOptions || local.options.length > 3) && styles.promptImageCompact]}
                  resizeMode="contain"
                />
              ) : null}
              <Text
                style={[feedCard.prompt, styles.prompt, promptStyle, { fontFamily: ui.display }]}
                numberOfLines={PROMPT_LINES}
                adjustsFontSizeToFit
                minimumFontScale={promptMinFontScale()}
              >
                {prompt || " "}
              </Text>
              <View style={styles.status}>
                {status ? (
                  <Text
                    style={[feedCard.lede, styles.statusText, { color: STATUS_COLOR[status.tone], fontFamily: ui.body }]}
                    numberOfLines={2}
                    accessibilityRole={status.tone === "error" ? "alert" : undefined}
                  >
                    {status.text}
                  </Text>
                ) : (
                  <Text style={[feedCard.lede, styles.lede, { fontFamily: ui.body }]} numberOfLines={2}>
                    {isQuiz ? t("pickQuizAnswer") : t("pickPollAnswer")}
                  </Text>
                )}
              </View>
            </View>
            {imageOptions ? (
              <View style={styles.grid}>
                {pairUp(local.options).map((row) => (
                  <View key={row[0].id} style={styles.gridRow}>
                    {row.map((o) => renderOption(o, true))}
                    {row.length === 1 ? <View style={styles.gridSpacer} /> : null}
                  </View>
                ))}
              </View>
            ) : (
              <View style={styles.list}>{local.options.map((o) => renderOption(o, false))}</View>
            )}
          </View>
          {picking && !showResults ? (
            <View style={styles.submitOverlay} pointerEvents="none" collapsable={false}>
              <ScreenLoading
                label={t("submitting")}
                style={styles.submitLoader}
                labelStyle={styles.submitLabel}
              />
            </View>
          ) : null}
        </View>

        <ActionRail
          likes={seededCount(item.id, "likes") + engagement.likes}
          liked={engagement.likedByMe}
          onToggleLike={() => void toggleLike()}
          comments={engagement.comments}
          onComments={() => {
            capture("moment_comments_opened", {
              moment_id: item.id,
              comment_count: engagement.comments,
              is_signed_in: isSignedIn,
            });
            setCommentsOpen(true);
          }}
          shares={seededCount(item.id, "shares") + engagement.shares}
          onShare={() => void handleShare()}
          shareDisabled={sharing}
          shareLoading={sharing}
          onChallenge={
            onChallengeFriend
              ? () => {
                  if (!isSignedIn) {
                    onSignIn?.();
                    return;
                  }
                  void refreshFriends();
                  setPickerOpen(true);
                }
              : undefined
          }
          playingCount={total}
        />

        <View style={styles.editorial}>
          <View style={styles.editorialLeft}>
            <View style={[styles.editorialBadge, (isTriviaTag || isQuizTag) && styles.editorialBadgeQuiz]}>
              <Ionicons
                name={isTriviaTag || isQuizTag ? "help-circle-outline" : "stats-chart-outline"}
                size={20}
                color={isTriviaTag || isQuizTag ? colors.lime : colors.pink}
              />
            </View>
            <View style={styles.editorialCopy}>
              <Text style={[styles.editorialTitle, { fontFamily: ui.bodyBold }]} numberOfLines={1}>
                {editorialTitle}
              </Text>
              <Text style={[styles.editorialSubtitle, { fontFamily: ui.bodyMedium }]} numberOfLines={1}>
                {editorialKind}
              </Text>
            </View>
          </View>
          <TimerPill active={isActive} resetKey={item.id} />
        </View>

        <CommentsSheet
          momentId={item.id}
          visible={commentsOpen}
          onClose={() => setCommentsOpen(false)}
          isSignedIn={isSignedIn}
          onSignIn={onSignIn}
          onTotalChange={onCommentTotal}
        />
        {sharePoster}
        <FriendPickerModal
          visible={pickerOpen}
          friends={friends}
          signedIn={isSignedIn}
          onClose={() => setPickerOpen(false)}
          onSignIn={onSignIn}
          onSelect={(f) => {
            setPickerOpen(false);
            capture("friend_challenge_prompt_clicked", { source: "moment_action_rail", moment_id: item.id });
            capture("friend_challenge_clicked", {
              entry_point: "moment_action_rail",
              is_signed_in: isSignedIn,
              moment_id: item.id,
            });
            onChallengeFriend?.(f.userId);
          }}
        />
      </View>
    </View>
  );
}

const STATUS_COLOR = { error: colors.pink, good: colors.lime, muted: colors.lilac } as const;

const styles = StyleSheet.create({
  page: {
    width: "100%",
    backgroundColor: colors.background,
    paddingHorizontal: 20,
    paddingTop: 88,
    paddingBottom: 8,
  },
  ambientGlow: {
    position: "absolute",
    top: "22%",
    alignSelf: "center",
    width: 280,
    height: 280,
    borderRadius: 140,
    backgroundColor: "rgba(255,77,141,0.08)",
  },
  content: { flex: 1, justifyContent: "center" },
  cardShell: {
    flex: 1,
    minHeight: 0,
    position: "relative",
  },
  card: {
    flex: 1,
    minHeight: 0,
    backgroundColor: colors.card,
    borderRadius: 28,
    borderWidth: 1,
    borderColor: "rgba(42, 27, 78, 0.9)",
    paddingHorizontal: 24,
    paddingVertical: 28,
    overflow: "hidden",
  },
  cardCentered: { justifyContent: "center" },
  cardGlow: {
    position: "absolute",
    top: -40,
    right: -40,
    width: 128,
    height: 128,
    borderRadius: 64,
    backgroundColor: "rgba(255,77,141,0.12)",
  },
  submitOverlay: {
    position: "absolute",
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    backgroundColor: "transparent",
    alignItems: "center",
    justifyContent: "center",
    zIndex: 10,
    elevation: 10,
  },
  submitLoader: {
    flex: 0,
    padding: 0,
    backgroundColor: "transparent",
  },
  submitLabel: {
    color: colors.paper,
    fontWeight: "600",
  },
  // Prefer shrinking the image / answer list over clipping the question text.
  promptBlock: { flexShrink: 0, marginBottom: 16 },
  promptImage: {
    width: "100%",
    height: 160,
    minHeight: 64,
    flexShrink: 1,
    borderRadius: radius.md,
    marginBottom: spacing.sm,
    backgroundColor: colors.ink,
  },
  promptImageCompact: { height: 110 },
  prompt: { color: colors.paper, textAlign: "center", marginBottom: 8, flexShrink: 0 },
  lede: {
    color: colors.lilac,
    textAlign: "center",
  },
  status: { minHeight: 24, justifyContent: "center", flexShrink: 0 },
  statusText: { textAlign: "center" },
  grid: { flexGrow: 1, flexShrink: 1, minHeight: 0, gap: 12, justifyContent: "center" },
  gridRow: { flexDirection: "row", gap: spacing.sm, minHeight: 140, alignItems: "stretch" },
  gridSpacer: { flex: 1 },
  list: { flexGrow: 0, flexShrink: 1, minHeight: 0, gap: 10 },
  editorial: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    paddingTop: 4,
    paddingBottom: 2,
  },
  editorialLeft: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    flex: 1,
    minWidth: 0,
  },
  editorialBadge: {
    width: 40,
    height: 40,
    borderRadius: 12,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.pinkFill,
    borderWidth: 1,
    borderColor: "rgba(255,77,141,0.3)",
  },
  editorialBadgeQuiz: {
    backgroundColor: "rgba(198,255,61,0.12)",
    borderColor: "rgba(198,255,61,0.28)",
  },
  editorialCopy: { flex: 1, minWidth: 0, gap: 2 },
  editorialTitle: { color: colors.paper, ...feedCard.editorialTitle },
  editorialSubtitle: { color: colors.lilac, ...feedCard.editorialSubtitle },
});
