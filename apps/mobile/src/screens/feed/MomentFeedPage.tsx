import { useCallback, useEffect, useRef, useState } from "react";
import { StyleSheet, Text, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api, type CrowdSnapshot, FeedMoment, isShareCancelled, shareErrorMessage, ShareCardResponse } from "../../api";
import { ActionRail } from "../../components/ActionRail";
import { AnswerButton } from "../../components/AnswerButton";
import { CommentsSheet } from "../../components/CommentsSheet";
import { FriendPickerModal } from "../../components/FriendPickerModal";
import { useImageCredits } from "../../components/ImageCreditsSheet";
import { TimerPill } from "../../components/MajaLogo";
import { MomentImage, MomentImageCredit, MomentImageFallback } from "../../components/MomentImage";
import { ScreenLoading } from "../../components/ScreenLoading";
import { useApp } from "../../context/AppContext";
import { useAuth } from "../../context/AuthContext";
import { displayCopy } from "../../lib/displayLang";
import { scoreLocalVote } from "../../lib/localResponses";
import { momentStatus, pairUp } from "../../lib/momentCard";
import { DENSE, denseMediaLayout, fallbackFrameHeight, MEDIA_RADIUS, numericLabel, optionMedia, optionsCreditLinks, promptFit, promptFrame, promptMedia, safeImageUrl, TILE, tileLayout, tileRatio, tileReserve, uncreditedImageUrl } from "../../lib/momentImage";
import { lineHeightFor, promptMinFontScale, promptTextStyle } from "../../lib/promptSize";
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
import { categoryIcon } from "../../lib/categoryIcons";
import { FEED_CHROME, feedContentTop } from "../../lib/feedLayout";
import { colors, feedSpec, spacing } from "../../theme/colors";
import { feedCard } from "../../theme/typography";
import { isQuizMoment, mergeMomentFeedItem, momentAnswerPhase, momentGameId } from "./momentAnswer";
import { TrailerPlayer } from "./TrailerPlayer";
import { youtubeId } from "./trailerUrl";

const POLL_MS = 3000;
const PROMPT_LINES = 5;

type Props = {
  item: FeedMoment;
  height: number;
  isActive: boolean;
  /** False while the feed is mid-swipe so a stray touch cannot answer. */
  inputEnabled?: boolean;
  /** Current scroll guard, checked when an option is pressed. */
  inputOpen?: () => boolean;
  onSignIn?: () => void;
  /** Opens Compete challenge flow with this friend preselected. */
  onChallengeFriend?: (friendId: string) => void;
};

export function MomentFeedPage({ item, height, isActive, inputEnabled = true, inputOpen, onSignIn, onChallengeFriend }: Props) {
  const { t, language, fonts: ui } = useLanguage();
  const insets = useSafeAreaInsets();
  const { width: pageWidth, fontScale } = useWindowDimensions();
  const credits = useImageCredits();
  const closeCredits = credits.close;
  const [failedImages, setFailedImages] = useState<string[]>([]);
  const onImageFailed = useCallback((url: string) => setFailedImages((prev) => (prev.includes(url) ? prev : [...prev, url])), []);
  const { respond, engagementFor, updateEngagement, friends, refreshFriends } = useApp();
  const { isSignedIn, user } = useAuth();
  const mounted = useMountedRef();
  const engagement = engagementFor(item);
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const likeInflight = useRef(false);
  const pollInflight = useRef(false);
  const pickInFlight = useRef(false);
  const [local, setLocal] = useState(item);
  const [respondError, setRespondError] = useState("");
  const [shareError, setShareError] = useState("");
  const [sharing, setSharing] = useState(false);
  const [pendingOptionId, setPendingOptionId] = useState<string | null>(null);
  const shareInflight = useRef(false);
  const { captureShareCard, sharePoster } = useSharePoster();
  const answered = Boolean(local.myOptionId);
  const isQuiz = isQuizMoment(local);
  const correctId = local.result?.correctOptionId;
  const phase = momentAnswerPhase({ pendingOptionId, myOptionId: local.myOptionId, isQuiz, correctOptionId: correctId });
  const picking = phase === "submitting";
  const showResults = phase === "results";
  const crowd = withSeededCrowd(local);
  const total = crowd.totalResponses;
  const contentTag = local.tags?.[0];
  const tagSlug = contentTag?.slug;
  const isTriviaTag = tagSlug === "trivia";
  const isQuizTag = tagSlug === "quiz" || (!contentTag && isQuiz);
  const myOption = local.options.find((o) => o.id === local.myOptionId);
  const selectedId = pendingOptionId ?? local.myOptionId ?? null;

  useEffect(() => {
    setLocal((prev) => mergeMomentFeedItem(prev, item));
  }, [item]);

  useEffect(() => {
    if (!isActive) closeCredits();
  }, [isActive, closeCredits]);

  // Prefetch + silent refresh while the card is on screen — never tied to a tap.
  useEffect(() => {
    if (!isActive) return;

    let cancelled = false;

    async function pollOnce() {
      if (cancelled || pollInflight.current) return;
      pollInflight.current = true;
      try {
        const snap = await api<CrowdSnapshot>(`/v1/moments/${item.id}/result`);
        if (!mounted.current || cancelled) return;
        setLocal((prev) => ({
          ...prev,
          result: {
            ...prev.result,
            ...snap,
            // API only returns the key after the user has answered a quiz.
            correctOptionId: snap.correctOptionId ?? prev.result?.correctOptionId,
          },
        }));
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
  }, [isActive, item.id, mounted]);

  async function pick(optionId: string) {
    if (!isActive || !inputEnabled || (inputOpen && !inputOpen()) || answered || pickInFlight.current) return;
    pickInFlight.current = true;
    setRespondError("");

    const analyticsGameId = momentGameId(local);
    if (isQuiz) setPendingOptionId(optionId);
    else {
      // Polls show their vote and bars immediately while the server response is pending.
      setLocal((prev) => scoreLocalVote(prev, optionId));
    }

    try {
      let outcome = await respond(item.id, optionId);
      if (!outcome.ok && outcome.queued) {
        // Keep the tap visible while one idempotent retry handles a transient failure.
        if (mounted.current && isQuiz) {
          setLocal((prev) => ({ ...prev, myOptionId: optionId }));
          setPendingOptionId(null);
        }
        outcome = await respond(item.id, optionId);
      }
      if (!outcome.ok && !outcome.queued) {
        if (mounted.current) {
          setLocal(local);
          setRespondError(outcome.message);
        }
        return;
      }
      const result = outcome.ok ? outcome.result : null;
      const picked = outcome.ok ? outcome.optionId : optionId;
      if (mounted.current) {
        setLocal((prev) => ({
          ...prev,
          myOptionId: picked,
          result: result
            ? { ...result, correctOptionId: result.correctOptionId ?? prev.result?.correctOptionId }
            : prev.result,
        }));
        if (!outcome.ok) setRespondError(outcome.message);
      }
      if (isQuiz) {
        const isCorrect = result?.correctOptionId ? picked === result.correctOptionId : null;
        capture("moment_quiz_answered", {
          moment_id: item.id,
          game_id: analyticsGameId,
          category: local.category?.slug ?? null,
          is_correct: isCorrect,
          outcome: outcome.ok ? "answered" : "answered_optimistic",
        });
        capture("game_completed", {
          game_id: analyticsGameId,
          game_type: "moment",
          moment_id: item.id,
          category: local.category?.slug ?? null,
          is_correct: isCorrect,
          score: isCorrect == null ? null : isCorrect ? 1 : 0,
          source: "feed_moment",
        });
      } else {
        capture("poll_voted", {
          poll_id: item.id,
          game_id: analyticsGameId,
          category: local.category?.slug ?? null,
        });
        capture("game_completed", {
          game_id: analyticsGameId,
          game_type: "moment",
          moment_id: item.id,
          category: local.category?.slug ?? null,
          source: "feed_moment",
        });
      }
    } catch {
      if (mounted.current) {
        setLocal(local);
        setRespondError(t("couldNotSubmit"));
      }
    } finally {
      pickInFlight.current = false;
      if (isQuiz && mounted.current) setPendingOptionId(null);
    }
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
      capture("moment_like_changed", { moment_id: item.id, game_id: momentGameId(local), liked: res.liked });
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
    return {
      kind: "moment",
      prompt: promptText,
      promptImageUrl: uncreditedImageUrl(local.promptImageUrl, local.promptImage),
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
          label: displayCopy(o.label, language) || numericLabel(o.label),
          imageUrl: local.options.every((x) => !x.imageUrl || uncreditedImageUrl(x.imageUrl, x.image)) ? safeImageUrl(o.imageUrl) : null,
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
      game_id: momentGameId(local),
      moment_id: item.id,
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
  const disagreeingFriend = showResults
    ? local.friends?.find((f) => f.optionId && f.optionId !== local.myOptionId)
    : undefined;
  const imageOptions = local.options.some((o) => Boolean(safeImageUrl(o.imageUrl)));
  const media = promptMedia(local);
  const trailerId = youtubeId(local.promptVideoUrl);
  const hasMedia = !trailerId && media.kind !== "none";
  const crowded = hasMedia || Boolean(trailerId) || imageOptions || local.options.length > 3;
  const prompt = displayCopy(local.prompt, language);
  const promptStyle = promptTextStyle(prompt, { crowded, compact: hasMedia && height < 680 && local.options.length > 3 });
  const denseList = media.kind === "image" && hasMedia && !imageOptions && denseMediaLayout(height, local.options.length);
  const frameInput = {
    pageWidth,
    pageHeight: height,
    insetTop: insets.top,
    optionCount: local.options.length,
    promptLength: [...prompt].length,
    promptFontSize: promptStyle.fontSize,
    promptLineHeight: promptStyle.lineHeight,
    extra: item.feedTier === "seen" ? 26 : 0,
    prompt,
    optionLabels: local.options.map((o) => displayCopy(o.label, language) || numericLabel(o.label)),
    status: isQuiz ? t("notThisTime") : t("pickPollAnswer"),
    dense: denseList,
  };
  // Never fall back to raw label — that reintroduces the other language's script.
  const optionLabel = (label: string | null | undefined) => displayCopy(label, language) || numericLabel(label);
  const allTileCredits = imageOptions ? optionsCreditLinks(local.options, (o) => optionLabel(o.label)) : [];
  const tilesCredit = allTileCredits.filter((c) => c.urls.some((url) => !failedImages.includes(url)));
  const promptInput = imageOptions
    ? { ...frameInput, optionCount: 0, optionLabels: [], extra: frameInput.extra + tileReserve(local.options.length, allTileCredits.length) }
    : frameInput;
  const frame = media.kind === "image" && hasMedia ? promptFrame(promptInput, media.image.ratio, local.imageRequired === true, media.image) : null;
  const fallbackIcon = categoryIcon(local.category?.slug ?? tagSlug, local.category?.name);
  const fallbackHeight = media.kind === "fallback" ? fallbackFrameHeight(frameInput, media.required) : 0;
  const tileLabels = imageOptions ? local.options.map((o) => optionLabel(o.label)) : [];
  const tiles = imageOptions
    ? tileLayout(
        { ...frameInput, extra: frameInput.extra + (frame ? frame.height + 12 : 0) },
        {
          labels: tileLabels,
          ratio: tileRatio(local.options.map(optionMedia)),
          credits: allTileCredits.length,
          fontScale,
          labelFontSize: feedCard.option.fontSize,
          labelLineHeight: Math.max(feedCard.option.lineHeight, language === "hi" ? lineHeightFor("अ", feedCard.option.fontSize) : 0),
        },
      )
    : null;
  const dense = denseList || Boolean(tiles?.dense);
  // On short screens the picture gives way if real text runs longer than estimated, so no answer is clipped.
  const yielding = denseList && Boolean(frame);
  // While picking, stay on the unanswered copy so status + scores flip together once.
  const status = momentStatus(
    {
      respondError: correctId ? "" : respondError,
      shareError,
      answered: answered && !picking,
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

  function renderOption(o: FeedMoment["options"][number]) {
    const label = optionLabel(o.label);
    if (!showResults) {
      return (
        <AnswerButton
          key={o.id}
          label={label}
          imageUrl={o.imageUrl}
          imageMeta={o.image}
          fallbackIcon={fallbackIcon}
          tile={tiles}
          onImageFailed={onImageFailed}
          compact={local.options.length > 4 || (hasMedia && local.options.length > 3)}
          dense={dense}
          selected={selectedId === o.id}
          showCheck={selectedId === o.id}
          disabled={phase !== "open" || !isActive || !inputEnabled}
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
        imageMeta={o.image}
        fallbackIcon={fallbackIcon}
        tile={tiles}
        onImageFailed={onImageFailed}
        compact={local.options.length > 4 || (hasMedia && local.options.length > 3)}
        dense={dense}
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
    <View style={[styles.page, { height, paddingTop: feedContentTop(insets.top) }]}>
      <View style={styles.content}>
        <View style={styles.cardShell} collapsable={false}>
          <View style={[styles.card, styles.cardCentered, dense && styles.cardDense]}>
            <View style={[styles.promptBlock, (hasMedia || imageOptions) && styles.promptBlockMedia, dense && styles.promptBlockDense, yielding && styles.promptBlockYield]}>
              {item.feedTier === "seen" ? (
                <Text style={[styles.seenChip, { fontFamily: ui.bodyBold }]}>{t("seenLabel")}</Text>
              ) : null}
              <Text
                style={[feedCard.prompt, styles.prompt, dense && styles.promptDense, promptStyle, { fontFamily: ui.display }]}
                numberOfLines={PROMPT_LINES}
                adjustsFontSizeToFit
                minimumFontScale={promptMinFontScale()}
              >
                {prompt || " "}
              </Text>
              {/* Stitch order: question, picture, status, answers. */}
              {frame && media.kind === "image" ? (
                <MomentImage
                  key={local.id}
                  image={{ ...media.image, fit: promptFit(media.image, frame) }}
                  style={[styles.promptImage, dense && styles.promptImageDense, frame, yielding && styles.promptImageYield]}
                  fallbackIcon={fallbackIcon}
                  fallbackLabel={local.imageRequired ? (language === "hi" ? "तस्वीर लोड नहीं हुई" : "Image unavailable") : undefined}
                  showCredit
                  frameWidth={frame.width}
                  creditCopy={credits.copy}
                  onCreditPress={credits.openOne}
                />
              ) : null}
              {!trailerId && media.kind === "fallback" && fallbackHeight > 0 ? (
                <MomentImageFallback
                  icon={fallbackIcon}
                  label={media.required ? (language === "hi" ? "तस्वीर उपलब्ध नहीं है" : "Image unavailable") : undefined}
                  style={[styles.promptImage, styles.promptFallback, dense && styles.promptImageDense, { height: fallbackHeight }]}
                />
              ) : null}
              {trailerId ? <TrailerPlayer videoId={trailerId} active={isActive} inputEnabled={inputEnabled} /> : null}
              <View style={[styles.status, dense && styles.statusDense]}>
                {status ? (
                  <Text
                    style={[feedCard.lede, styles.statusText, { color: STATUS_COLOR[status.tone], fontFamily: ui.body }]}
                    numberOfLines={2}
                    accessibilityRole={status.tone === "error" ? "alert" : undefined}
                  >
                    {status.text}
                  </Text>
                ) : null}
              </View>
            </View>
            {tiles ? (
              <View style={styles.gridBlock}>
                <View style={[styles.grid, { width: tiles.gridWidth, gap: tiles.rowGap }]}>
                  {(tiles.stacked ? local.options.map((o) => [o]) : pairUp(local.options)).map((row) => (
                    <View key={row[0].id} style={styles.gridRow}>
                      {row.map((o) => renderOption(o))}
                    </View>
                  ))}
                </View>
                {allTileCredits.length ? (
                  <MomentImageCredit
                    links={tilesCredit}
                    reserved={allTileCredits.length}
                    copy={credits.copy}
                    onPress={() => credits.openAll(tilesCredit)}
                  />
                ) : null}
              </View>
            ) : (
              <View style={[styles.list, dense && styles.listDense, yielding && styles.listFixed]}>{local.options.map((o) => renderOption(o))}</View>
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
              game_id: momentGameId(local),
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
              <Text style={styles.editorialBadgeText}>
                {local.category
                  ? categoryIcon(local.category.slug, local.category.name)
                  : categoryIcon(isTriviaTag ? "trivia" : isQuizTag ? "quiz" : tagSlug ?? "poll")}
              </Text>
            </View>
            <View style={styles.editorialCopy}>
              <Text style={[styles.editorialTitle, { fontFamily: ui.display }]} numberOfLines={1}>
                {editorialTitle}
              </Text>
              <Text style={[styles.editorialSubtitle, { fontFamily: ui.displaySemiBold }]} numberOfLines={1}>
                {editorialKind}
              </Text>
            </View>
          </View>
          <TimerPill active={isActive} resetKey={item.id} />
        </View>

        <CommentsSheet
          momentId={item.id}
          analyticsGameId={momentGameId(local)}
          visible={commentsOpen}
          onClose={() => setCommentsOpen(false)}
          isSignedIn={isSignedIn}
          onSignIn={onSignIn}
          onTotalChange={onCommentTotal}
        />
        {sharePoster}
        {credits.sheet}
        <FriendPickerModal
          visible={pickerOpen}
          friends={friends}
          signedIn={isSignedIn}
          onClose={() => setPickerOpen(false)}
          onSignIn={onSignIn}
          onSelect={(f) => {
            setPickerOpen(false);
            capture("friend_challenge_prompt_clicked", {
              source: "moment_action_rail",
              moment_id: item.id,
              game_id: momentGameId(local),
            });
            capture("friend_challenge_clicked", {
              entry_point: "moment_action_rail",
              is_signed_in: isSignedIn,
              moment_id: item.id,
              game_id: momentGameId(local),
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
    backgroundColor: feedSpec.screen,
    paddingHorizontal: FEED_CHROME.pagePadH,
    paddingBottom: FEED_CHROME.pagePadBottom,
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
    backgroundColor: feedSpec.card,
    borderRadius: FEED_CHROME.cardRadius,
    borderWidth: 1,
    borderColor: feedSpec.cardBorder,
    paddingHorizontal: FEED_CHROME.cardPadH,
    paddingTop: FEED_CHROME.cardPadTop,
    paddingBottom: FEED_CHROME.cardPadBottom,
    overflow: "hidden",
  },
  cardCentered: { justifyContent: "center" },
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
  promptBlockMedia: { marginBottom: 12 },
  promptImage: {
    alignSelf: "center",
    flexShrink: 0,
    marginTop: 4,
    marginBottom: 8,
    borderRadius: MEDIA_RADIUS,
    borderWidth: 1,
    borderColor: feedSpec.wellBorder,
  },
  promptFallback: { width: "100%" },
  cardDense: { paddingTop: DENSE.pad, paddingBottom: DENSE.pad },
  promptBlockDense: { marginBottom: DENSE.blockGap },
  promptImageDense: { marginTop: 0, marginBottom: DENSE.imageGap },
  promptDense: { marginBottom: DENSE.promptGap },
  statusDense: { minHeight: DENSE.status },
  listDense: { gap: DENSE.gap },
  promptBlockYield: { flexShrink: 1, minHeight: 0 },
  promptImageYield: { flexShrink: 1, minHeight: DENSE.minImage },
  listFixed: { flexShrink: 0 },
  seenChip: {
    alignSelf: "center",
    color: feedSpec.lime,
    ...feedCard.helper,
    marginBottom: 8,
    letterSpacing: 0.6,
    textTransform: "uppercase",
  },
  prompt: { color: feedSpec.text, textAlign: "center", marginBottom: 8, flexShrink: 0 },
  status: { minHeight: 24, justifyContent: "center", flexShrink: 0 },
  statusText: { textAlign: "center" },
  // Rows take the height of their tallest tile; `tileLayout` sizes the images to fit beforehand.
  gridBlock: { flexGrow: 0, flexShrink: 0, marginHorizontal: -TILE.bleed },
  grid: { alignSelf: "center" },
  gridRow: { flexDirection: "row", gap: TILE.gap, alignItems: "stretch" },
  list: { flexGrow: 0, flexShrink: 1, minHeight: 0, gap: FEED_CHROME.optionGap },
  editorial: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
    marginTop: FEED_CHROME.editorialMarginTop,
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
    backgroundColor: feedSpec.lime,
  },
  editorialBadgeText: { fontSize: 20, lineHeight: 24 },
  editorialBadgeQuiz: {
    backgroundColor: feedSpec.lime,
  },
  editorialCopy: { flex: 1, minWidth: 0, gap: 2 },
  editorialTitle: { color: feedSpec.text, ...feedCard.editorialTitle },
  editorialSubtitle: { color: feedSpec.muted, ...feedCard.editorialSubtitle },
});
