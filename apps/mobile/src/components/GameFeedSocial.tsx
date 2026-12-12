import { useCallback, useRef, useState } from "react";
import { Alert } from "react-native";
import { FeedGame, isApiError, isShareCancelled, shareErrorMessage } from "../api";
import { useApp } from "../context/AppContext";
import { useAuth } from "../context/AuthContext";
import { useLanguage } from "../context/LanguageContext";
import { fill } from "../i18n/strings";
import { capture } from "../lib/analytics";
import { createChallenge } from "../lib/challenges";
import { seededCount } from "../lib/seededEngagement";
import { shareImageWithMessage, shareTextMessage } from "../lib/shareMedia";
import { momentShareCaption } from "../lib/shareMessage";
import { useSharePoster } from "../lib/useSharePoster";
import type { GameSharePosterSpec } from "./SharePoster";
import { recordGameShare, setGameLike } from "../lib/social";
import { useMountedRef } from "../lib/useMounted";
import { ActionRail } from "./ActionRail";
import { CommentsSheet } from "./CommentsSheet";
import { FriendPickerModal } from "./FriendPickerModal";

type Props = {
  item: FeedGame;
  onSignIn?: () => void;
  /** Start this game against a friend challenge seed, when the feed can hand off a challenge run. */
  onChallengeStart?: (challenge: { id: string; seed: string }) => void;
};

/** Same like / comment / share / challenge rail as poll and trivia feed cards. */
export function GameFeedSocial({ item, onSignIn, onChallengeStart }: Props) {
  const { t } = useLanguage();
  const { isSignedIn } = useAuth();
  const { engagementForGame, updateEngagement, friends, refreshFriends } = useApp();
  const mounted = useMountedRef();
  const engagement = engagementForGame(item);
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [busyFriend, setBusyFriend] = useState<string | null>(null);
  const [sharing, setSharing] = useState(false);
  const likeInflight = useRef(false);
  const shareInflight = useRef(false);
  const { captureShareCard, sharePoster } = useSharePoster();

  function gameShareSpec(): GameSharePosterSpec {
    const tag = item.config?.tag ?? item.config?.genre;
    const chip = typeof tag === "string" && tag.trim() ? tag.trim().toUpperCase() : t("gameTag");
    return {
      kind: "game",
      title: item.title,
      blurb: item.blurb,
      emoji: GAME_EMOJI[chip] ?? "🎯",
      chip,
      footer: fill(t("shareGame"), { title: item.title, blurb: item.blurb }),
    };
  }

  const onCommentTotal = useCallback(
    (comments: number) => updateEngagement(item.key, { comments }),
    [item.key, updateEngagement],
  );

  async function toggleLike() {
    if (likeInflight.current) return;
    likeInflight.current = true;
    const before = { likedByMe: engagement.likedByMe, likes: engagement.likes };
    const next = !before.likedByMe;
    updateEngagement(item.key, { likedByMe: next, likes: Math.max(0, before.likes + (next ? 1 : -1)) });
    try {
      const res = await setGameLike(item.key, next);
      updateEngagement(item.key, { likedByMe: res.liked, likes: res.likes });
      capture("moment_like_changed", { game_id: item.key, liked: res.liked });
    } catch {
      updateEngagement(item.key, before);
    } finally {
      likeInflight.current = false;
    }
  }

  async function handleShare() {
    if (shareInflight.current || sharing) return;
    capture("share_clicked", {
      button_location: "game_feed",
      share_medium: "image_card",
      game_id: item.key,
    });
    shareInflight.current = true;
    setSharing(true);
    const pitch = fill(t("shareGame"), { title: item.title, blurb: item.blurb });
    const message = momentShareCaption(item.title, pitch);
    try {
      let localUri: string | null = null;
      try {
        localUri = await captureShareCard(gameShareSpec(), `game-${item.key}.png`);
      } catch {
        localUri = null;
      }
      if (localUri) {
        await shareImageWithMessage({ uri: localUri, message, mimeType: "image/png" });
      } else {
        await shareTextMessage(message);
      }
      recordGameShare(item.key)
        .then((r) => updateEngagement(item.key, { shares: r.shares }))
        .catch(() => {});
    } catch (e) {
      if (isShareCancelled(e)) return;
      try {
        await shareTextMessage(message);
        recordGameShare(item.key)
          .then((r) => updateEngagement(item.key, { shares: r.shares }))
          .catch(() => {});
        return;
      } catch {
        /* fall through */
      }
      if (mounted.current) {
        Alert.alert(t("shareFailed"), shareErrorMessage(e));
      }
    } finally {
      if (mounted.current) setSharing(false);
      shareInflight.current = false;
    }
  }

  async function challengeFriend(userId: string, name: string) {
    setBusyFriend(userId);
    capture("friend_challenge_send_started", {
      entry_point: "game_feed_rail",
      game_id: item.key,
    });
    try {
      const created = await createChallenge({
        opponentUserId: userId,
        gameKey: item.key,
        shareMethod: "game_feed_rail",
        entryPoint: "game_feed_rail",
      });
      setPickerOpen(false);
      Alert.alert(t("challengeFriend"), fill(t("challengeSent"), { name }));
      onChallengeStart?.({ id: created.id, seed: created.seed });
    } catch (e) {
      capture("friend_challenge_send_failed", {
        entry_point: "game_feed_rail",
        game_id: item.key,
        reason: isApiError(e) ? e.code : "unknown",
      });
      Alert.alert(t("challengeFriend"), isApiError(e) ? e.userMessage : t("challengeSendFailed"));
    } finally {
      setBusyFriend(null);
    }
  }

  return (
    <>
      <ActionRail
        likes={seededCount(item.key, "likes") + engagement.likes}
        liked={engagement.likedByMe}
        onToggleLike={() => void toggleLike()}
        comments={engagement.comments}
        onComments={() => {
          capture("moment_comments_opened", {
            game_id: item.key,
            comment_count: engagement.comments,
            is_signed_in: isSignedIn,
          });
          setCommentsOpen(true);
        }}
        shares={seededCount(item.key, "shares") + engagement.shares}
        onShare={() => void handleShare()}
        shareDisabled={sharing}
        shareLoading={sharing}
        onChallenge={() => {
          if (!isSignedIn) {
            onSignIn?.();
            return;
          }
          void refreshFriends();
          setPickerOpen(true);
        }}
        playingCount={seededCount(item.key, "responses")}
      />
      <CommentsSheet
        gameKey={item.key}
        visible={commentsOpen}
        onClose={() => setCommentsOpen(false)}
        isSignedIn={isSignedIn}
        onSignIn={onSignIn}
        onTotalChange={onCommentTotal}
      />
      <FriendPickerModal
        visible={pickerOpen}
        friends={friends}
        signedIn={isSignedIn}
        busyUserId={busyFriend}
        onClose={() => setPickerOpen(false)}
        onSignIn={onSignIn}
        onSelect={(f) => void challengeFriend(f.userId, f.displayName)}
      />
      {sharePoster}
    </>
  );
}

const GAME_EMOJI: Record<string, string> = {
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
