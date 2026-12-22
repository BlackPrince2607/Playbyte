import Ionicons from "@expo/vector-icons/Ionicons";
import * as Clipboard from "expo-clipboard";
import { type ComponentProps, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import {
  api,
  Challenge,
  FeedGame,
  FeedMoment,
  formatCount,
  isApiError,
  MeProfile,
  OnlineMatch,
} from "../../api";
import { AvatarImage } from "../../components/AvatarImage";
import { ErrorState } from "../../components/ErrorState";
import { PrimaryButton } from "../../components/PrimaryButton";
import { ScreenLoading } from "../../components/ScreenLoading";
import { isMoment, useApp } from "../../context/AppContext";
import { useAuth } from "../../context/AuthContext";
import { isSupabaseConfigured } from "../../lib/supabase";
import { formatFriendCode, friendCodeFor, parseFriendCode } from "../../lib/friendCode";
import {
  acceptChallenge,
  declineChallenge,
  listChallenges,
} from "../../lib/challenges";
import {
  challengeCanShowResult,
  effectiveMatchStatus,
  matchCanShowResult,
  matchHistorySubtitle,
  matchIsFinished,
} from "../../lib/battleHistory";
import { capture } from "../../lib/analytics";
import { resolveFeedGame } from "../../lib/gameCatalog";
import { listMyMatches } from "../../lib/matchmaking";
import { withSeededCrowd } from "../../lib/seededEngagement";
import { shareAppInvite } from "../../lib/shareInvite";
import { useLanguage } from "../../context/LanguageContext";
import { fill } from "../../i18n/strings";
import { BattleResultScreen } from "../battle/BattleResultScreen";
import { colors, feedSpec, radius, spacing } from "../../theme/colors";
import { fonts, type } from "../../theme/typography";

type Props = {
  onSignIn: () => void;
  onOpenLeaderboard?: () => void;
  /** Opens Compete → challenge flow with this friend preselected. */
  onChallengeFriend?: (friendId: string) => void;
  onPlayChallenge?: (
    game: FeedGame,
    challenge: {
      id: string;
      seed: string;
      opponent?: { displayName: string; avatarKey: string | null };
    },
  ) => void;
  onPlayOnlineMatch?: (
    game: FeedGame,
    match: {
      id: string;
      seed: string;
      opponent?: { displayName: string; avatarKey: string | null };
    },
  ) => void;
  /** When embedded inside Compete, show a back control. */
  onBack?: () => void;
};

type Notice = { kind: "success" | "error"; text: string } | null;

export function FriendsScreen({
  onSignIn,
  onOpenLeaderboard,
  onChallengeFriend,
  onPlayChallenge,
  onPlayOnlineMatch,
  onBack,
}: Props) {
  const { t, fonts: ui } = useLanguage();
  const insets = useSafeAreaInsets();
  const { isSignedIn, user } = useAuth();
  const {
    friends,
    friendsLoading,
    friendsError,
    refreshFriends,
    friendRequests,
    friendRequestsLoading,
    friendRequestsError,
    refreshFriendRequests,
    items,
    jumpToMoment,
  } = useApp();
  const [me, setMe] = useState<MeProfile | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [addInput, setAddInput] = useState("");
  const [sending, setSending] = useState(false);
  const [challenges, setChallenges] = useState<Challenge[]>([]);
  const [onlineMatches, setOnlineMatches] = useState<OnlineMatch[]>([]);
  const [viewingResult, setViewingResult] = useState<
    | {
        kind: "match" | "challenge";
        gameTitle: string;
        myScore: number;
        theirScore: number | null;
        opponentName: string;
        opponentAvatarKey: string | null;
        status: string;
      }
    | null
  >(null);

  const parsedCode = parseFriendCode(addInput);
  const inputInvalid = addInput.trim().length >= 8 && !parsedCode;
  const myCode = me ? friendCodeFor(me.id) : null;
  const topPad = { paddingTop: insets.top + spacing.md };

  const friendLiveMoments = useMemo(
    () =>
      items
        .filter((i): i is FeedMoment => isMoment(i))
        .filter((m) => (m.friends?.length ?? 0) > 0)
        .slice(0, 8),
    [items],
  );

  const feedGames = useMemo(
    () => items.filter((i): i is FeedGame => i.type === "mini_game").slice(0, 12),
    [items],
  );

  const actionableChallenges = useMemo(
    () =>
      challenges.filter((c) => {
        if (c.status === "pending" && c.role === "opponent") return true;
        if ((c.status === "active" || c.status === "pending") && !c.iHavePlayed) return true;
        return false;
      }),
    [challenges],
  );

  const waitingOrDoneChallenges = useMemo(() => {
    const actionableIds = new Set(
      challenges
        .filter((c) => {
          if (c.status === "pending" && c.role === "opponent") return true;
          if ((c.status === "active" || c.status === "pending") && !c.iHavePlayed) return true;
          return false;
        })
        .map((c) => c.id),
    );
    return challenges.filter((c) => !actionableIds.has(c.id)).slice(0, 8);
  }, [challenges]);

  const actionableMatches = useMemo(
    () =>
      onlineMatches.filter(
        (m) => !matchIsFinished(m) && (m.status === "ready" || m.status === "playing") && !m.iHavePlayed,
      ),
    [onlineMatches],
  );

  const historyMatches = useMemo(
    () =>
      onlineMatches
        .filter((m) => matchIsFinished(m) || m.iHavePlayed)
        .slice(0, 8),
    [onlineMatches],
  );

  const loadMe = useCallback(async () => {
    try {
      setMe(await api<MeProfile>("/v1/me"));
    } catch {
      /* the ID row stays hidden until the profile loads */
    }
  }, []);

  const loadChallenges = useCallback(async () => {
    if (!isSignedIn) {
      setChallenges([]);
      return;
    }
    try {
      const all = await listChallenges();
      setChallenges(
        all.filter((c) => c.status === "pending" || c.status === "active" || c.status === "completed"),
      );
    } catch {
      /* keep prior list */
    }
  }, [isSignedIn]);

  const loadOnlineMatches = useCallback(async () => {
    if (!isSignedIn) {
      setOnlineMatches([]);
      return;
    }
    try {
      setOnlineMatches(await listMyMatches());
    } catch {
      /* keep prior list */
    }
  }, [isSignedIn]);

  useEffect(() => {
    if (!isSignedIn) {
      setMe(null);
      setChallenges([]);
      setOnlineMatches([]);
      return;
    }
    void loadMe();
    void loadChallenges();
    void loadOnlineMatches();
  }, [isSignedIn, user?.id, loadMe, loadChallenges, loadOnlineMatches]);

  const reloadAll = useCallback(async () => {
    await Promise.allSettled([
      refreshFriends(true),
      refreshFriendRequests(true),
      loadMe(),
      loadChallenges(),
      loadOnlineMatches(),
    ]);
  }, [refreshFriends, refreshFriendRequests, loadMe, loadChallenges, loadOnlineMatches]);

  async function onRefresh() {
    setRefreshing(true);
    try {
      await reloadAll();
    } finally {
      setRefreshing(false);
    }
  }

  async function runAction(
    key: string,
    action: () => Promise<unknown>,
    success: string,
    fallback: string,
    onResult?: (outcome: "success" | "failed", errorCode?: string) => void,
  ) {
    setBusy(key);
    setNotice(null);
    try {
      await action();
      setNotice({ kind: "success", text: success });
      onResult?.("success");
      await reloadAll();
    } catch (e) {
      setNotice({ kind: "error", text: isApiError(e) ? e.userMessage : fallback });
      onResult?.("failed", isApiError(e) ? e.code : "unknown");
    } finally {
      setBusy(null);
    }
  }

  async function gameCardFor(challenge: Challenge): Promise<FeedGame> {
    return resolveFeedGame(challenge.gameKey, {
      title: challenge.gameTitle,
      feed: feedGames,
      hint: {
        title: challenge.gameTitle,
        blurb: challenge.gameBlurb,
        engine: challenge.engine,
        variation: challenge.variation,
        config: challenge.config,
      },
    });
  }

  function challengeSubtitle(c: Challenge): string {
    const other = c.role === "challenger" ? c.opponent : c.challenger;
    if (c.status === "pending" && c.role === "opponent") {
      return fill(t("challengePendingYou"), { name: other.displayName });
    }
    if (c.status === "pending") {
      return fill(t("challengePendingThem"), { name: other.displayName });
    }
    if (c.status === "completed") {
      return fill(t("challengeCompleted"), {
        my: c.myScore ?? "—",
        their: c.theirScore ?? "—",
        name: other.displayName,
      });
    }
    if (c.iHavePlayed) {
      return fill(t("challengeWaitingThem"), { name: other.displayName });
    }
    return fill(t("challengeActivePlay"), { name: other.displayName });
  }

  async function onAcceptChallenge(c: Challenge) {
    setBusy(`chal-accept:${c.id}`);
    capture("friend_challenge_response_clicked", {
      action: "accept",
      challenge_id: c.id,
      game_id: c.gameKey,
      outcome: "started",
    });
    try {
      const res = await acceptChallenge(c.id);
      await loadChallenges();
      const game = await gameCardFor(c);
      const other = c.role === "challenger" ? c.opponent : c.challenger;
      capture("friend_challenge_response_clicked", {
        action: "accept",
        challenge_id: c.id,
        game_id: c.gameKey,
        outcome: "accepted",
      });
      onPlayChallenge?.(game, {
        id: c.id,
        seed: res.seed,
        opponent: {
          displayName: other.displayName,
          avatarKey: other.avatarKey ?? null,
        },
      });
    } catch (e) {
      capture("friend_challenge_response_clicked", {
        action: "accept",
        challenge_id: c.id,
        game_id: c.gameKey,
        outcome: "failed",
        reason: isApiError(e) ? e.code : "unknown",
      });
      setNotice({ kind: "error", text: isApiError(e) ? e.userMessage : t("challengeSendFailed") });
    } finally {
      setBusy(null);
    }
  }

  async function onDeclineChallenge(c: Challenge) {
    setBusy(`chal-decline:${c.id}`);
    try {
      await declineChallenge(c.id);
      capture("friend_challenge_response_clicked", {
        action: "decline",
        challenge_id: c.id,
        game_id: c.gameKey,
        outcome: "declined",
      });
      await loadChallenges();
    } catch (e) {
      capture("friend_challenge_response_clicked", {
        action: "decline",
        challenge_id: c.id,
        game_id: c.gameKey,
        outcome: "failed",
        reason: isApiError(e) ? e.code : "unknown",
      });
      setNotice({ kind: "error", text: isApiError(e) ? e.userMessage : t("challengeSendFailed") });
    } finally {
      setBusy(null);
    }
  }

  function onPlayOpenChallenge(c: Challenge) {
    capture("battle_resume_clicked", {
      entry_point: "friends_hub",
      duel_type: "challenge",
      challenge_id: c.id,
      game_id: c.gameKey,
    });
    const other = c.role === "challenger" ? c.opponent : c.challenger;
    void gameCardFor(c).then((game) =>
      onPlayChallenge?.(game, {
        id: c.id,
        seed: c.seed,
        opponent: {
          displayName: other.displayName,
          avatarKey: other.avatarKey ?? null,
        },
      }),
    );
  }

  function acceptRequest(id: string, name: string) {
    void runAction(
      `accept:${id}`,
      () => api(`/v1/friends/requests/${id}/accept`, { method: "POST" }),
      `You're now friends with ${name}.`,
      "Could not accept the request.",
      (outcome, errorCode) =>
        capture("friend_request_responded", {
          request_id: id,
          action: "accept",
          outcome,
          error_code: errorCode ?? null,
        }),
    );
  }

  function declineRequest(id: string, name: string) {
    void runAction(
      `decline:${id}`,
      () => api(`/v1/friends/requests/${id}`, { method: "DELETE" }),
      `Declined ${name}'s request.`,
      "Could not decline the request.",
      (outcome, errorCode) =>
        capture("friend_request_responded", {
          request_id: id,
          action: "decline",
          outcome,
          error_code: errorCode ?? null,
        }),
    );
  }

  function cancelRequest(id: string, name: string) {
    void runAction(
      `cancel:${id}`,
      () => api(`/v1/friends/requests/${id}`, { method: "DELETE" }),
      `Cancelled your request to ${name}.`,
      "Could not cancel the request.",
      (outcome, errorCode) =>
        capture("friend_request_cancelled", {
          request_id: id,
          outcome,
          error_code: errorCode ?? null,
        }),
    );
  }

  function confirmRemove(userId: string, name: string) {
    Alert.alert(`Remove ${name}?`, "They won't be notified. You can add them again with their friend code.", [
      { text: "Cancel", style: "cancel" },
      {
        text: "Remove",
        style: "destructive",
        onPress: () =>
          void runAction(
            `remove:${userId}`,
            () => api(`/v1/friends/${userId}`, { method: "DELETE" }),
            `Removed ${name} from your friends.`,
            "Could not remove this friend.",
            (outcome, errorCode) =>
              capture("friend_removed", {
                outcome,
                error_code: errorCode ?? null,
              }),
          ),
      },
    ]);
  }

  async function pasteCode() {
    const code = parseFriendCode(await Clipboard.getStringAsync());
    if (code) {
      capture("friend_code_pasted", { outcome: "valid", source: "friends" });
      setAddInput(formatFriendCode(code));
      setNotice(null);
    } else {
      capture("friend_code_pasted", { outcome: "invalid", source: "friends" });
      setNotice({ kind: "error", text: "There's no friend code on your clipboard." });
    }
  }

  async function addFriend() {
    if (!parsedCode) {
      setNotice({ kind: "error", text: "Enter your friend's 8-character code, like 7WN9-R6RD." });
      capture("friend_add_result", {
        method: "code",
        entry_point: "friends",
        outcome: "invalid_code",
      });
      return;
    }
    if (parsedCode === myCode) {
      setNotice({ kind: "error", text: "That's your own friend code. Share it with friends instead." });
      capture("friend_add_result", {
        method: "code",
        entry_point: "friends",
        outcome: "own_code",
      });
      return;
    }
    const friend = friends.find((f) => friendCodeFor(f.userId) === parsedCode);
    if (friend) {
      setNotice({ kind: "success", text: `You're already friends with ${friend.displayName}.` });
      capture("friend_add_result", {
        method: "code",
        entry_point: "friends",
        outcome: "already",
      });
      return;
    }

    setSending(true);
    setNotice(null);
    capture("friend_add_submitted", { method: "code", entry_point: "friends" });
    try {
      const res = await api<{ status: "added" | "already"; friend: { displayName: string } }>("/v1/friends/add", {
        method: "POST",
        body: JSON.stringify({ code: parsedCode }),
      });
      setAddInput("");
      setNotice({
        kind: "success",
        text:
          res.status === "already"
            ? `You're already friends with ${res.friend.displayName}.`
            : `You're now friends with ${res.friend.displayName}!`,
      });
      capture("friend_add_result", {
        method: "code",
        entry_point: "friends",
        outcome: res.status === "already" ? "already" : "added",
      });
      await reloadAll();
    } catch (e) {
      setNotice({ kind: "error", text: isApiError(e) ? e.userMessage : t("couldNotAddFriend") });
      capture("friend_add_result", {
        method: "code",
        entry_point: "friends",
        outcome: "failed",
        error_code: isApiError(e) ? e.code : "unknown",
      });
    } finally {
      setSending(false);
    }
  }

  async function inviteFriends() {
    await shareAppInvite(me?.id, "friends");
  }

  if (!isSignedIn) {
    return (
      <ScrollView style={styles.wrap} contentContainerStyle={[styles.inner, topPad]}>
        <Header subtitle={t("playWithPeople")} onInvite={() => void inviteFriends()} onBack={onBack} />
        <View style={[styles.card, styles.hero]}>
          <View style={styles.heroIcon}>
            <Ionicons name="people" size={30} color={colors.pink} />
          </View>
          <Text style={[type.bodyLg, styles.heroTitle, { fontFamily: ui.bodyBold }]}>{t("signInToAdd")}</Text>
          <Text style={[type.bodySm, styles.heroBody, { fontFamily: ui.body }]}>
            {t("signInFriendsBody")}
          </Text>
          <View style={styles.heroActions}>
            {isSupabaseConfigured() ? <PrimaryButton label={t("signIn")} onPress={onSignIn} /> : null}
            {onOpenLeaderboard ? (
              <PrimaryButton label={t("viewLeaderboard")} variant="secondary" icon="trophy-outline" onPress={onOpenLeaderboard} />
            ) : null}
          </View>
        </View>
      </ScrollView>
    );
  }

  const nothingLoaded = !friends.length && !friendRequests.incoming.length && !friendRequests.outgoing.length;

  if ((friendsLoading || friendRequestsLoading) && nothingLoaded && !me) {
    return <ScreenLoading label={t("loadingFriends")} style={styles.center} />;
  }

  if (friendsError && nothingLoaded && !me) {
    return (
      <View style={styles.wrap}>
        <ErrorState message={friendsError} onRetry={() => void reloadAll()} />
      </View>
    );
  }

  if (viewingResult) {
    return (
      <BattleResultScreen
        gameTitle={viewingResult.gameTitle}
        myScore={viewingResult.myScore}
        theirScore={viewingResult.theirScore}
        opponentName={viewingResult.opponentName}
        opponentAvatarKey={viewingResult.opponentAvatarKey}
        status={viewingResult.status}
        onClose={() => setViewingResult(null)}
      />
    );
  }

  return (
    <ScrollView
      style={styles.wrap}
      contentContainerStyle={[styles.inner, topPad]}
      keyboardShouldPersistTaps="handled"
      refreshControl={
        <RefreshControl refreshing={refreshing} onRefresh={() => void onRefresh()} tintColor={colors.lime} />
      }
    >
      <Header
        subtitle={
          friends.length
            ? fill(t(friends.length === 1 ? "friendCount" : "friendsCount"), { count: friends.length })
            : t("addWithCode")
        }
        onInvite={() => void inviteFriends()}
        onLeaderboard={onOpenLeaderboard}
        onBack={onBack}
      />

      {notice ? (
        <View style={[styles.notice, notice.kind === "error" ? styles.noticeError : styles.noticeSuccess]}>
          <Ionicons
            name={notice.kind === "error" ? "alert-circle" : "checkmark-circle"}
            size={18}
            color={notice.kind === "error" ? colors.pink : colors.lime}
          />
          <Text style={[type.bodySm, { color: colors.paper, flex: 1 }]} accessibilityRole="alert">
            {notice.text}
          </Text>
          <Pressable onPress={() => setNotice(null)} hitSlop={10} accessibilityLabel="Dismiss">
            <Ionicons name="close" size={16} color={colors.lilac} />
          </Pressable>
        </View>
      ) : null}

      <View style={styles.section}>
        <View style={styles.card}>
          {me ? <MyCodeRow playerId={me.id} /> : null}
          <View style={styles.addRow}>
            <View
              style={[styles.inputRow, parsedCode ? styles.inputValid : null, inputInvalid ? styles.inputInvalid : null]}
            >
              <TextInput
                value={addInput}
                onChangeText={(t) => {
                  setAddInput(t);
                  if (notice?.kind === "error") setNotice(null);
                }}
                placeholder="Friend's code"
                placeholderTextColor={colors.lilac}
                autoCapitalize="characters"
                autoCorrect={false}
                returnKeyType="done"
                onSubmitEditing={() => void addFriend()}
                style={styles.input}
                accessibilityLabel="Friend's code"
              />
              {addInput ? (
                <Pressable onPress={() => setAddInput("")} hitSlop={8} accessibilityLabel="Clear">
                  <Ionicons name="close-circle" size={18} color={colors.lilac} />
                </Pressable>
              ) : (
                <Pressable onPress={() => void pasteCode()} style={styles.pasteChip} accessibilityLabel="Paste friend code">
                  <Text style={[styles.pasteText, { fontFamily: ui.bodyBold }]}>{t("paste")}</Text>
                </Pressable>
              )}
            </View>
            <Pressable
              onPress={() => void addFriend()}
              disabled={sending || !parsedCode}
              accessibilityRole="button"
              accessibilityLabel="Add friend"
              style={({ pressed }) => [
                styles.sendButton,
                parsedCode ? styles.sendButtonReady : null,
                pressed && { opacity: 0.8 },
              ]}
            >
              {sending ? (
                <ActivityIndicator size="small" color={colors.ink} />
              ) : (
                <Text style={[styles.addText, { color: parsedCode ? colors.ink : colors.lilac, fontFamily: ui.bodyBold }]}>{t("add")}</Text>
              )}
            </Pressable>
          </View>
          {inputInvalid ? (
            <Text style={[type.metadata, { color: colors.pink, fontFamily: ui.body }]}>{t("codeHint")}</Text>
          ) : null}
        </View>
      </View>

      {friendRequests.incoming.length > 0 ? (
        <View style={styles.section}>
          <SectionTitle title="Friend requests" count={friendRequests.incoming.length} />
          <View style={styles.list}>
            {friendRequests.incoming.map((r, i) => (
              <PersonRow
                key={r.id}
                first={i === 0}
                name={r.displayName}
                avatarKey={r.avatarKey}
                subtitle="Wants to be friends"
              >
                <IconButton
                  icon="close"
                  label={`Decline ${r.displayName}`}
                  onPress={() => declineRequest(r.id, r.displayName)}
                  disabled={busy !== null}
                />
                <IconButton
                  icon="checkmark"
                  label={`Accept ${r.displayName}`}
                  tone="lime"
                  busy={busy === `accept:${r.id}`}
                  onPress={() => acceptRequest(r.id, r.displayName)}
                  disabled={busy !== null}
                />
              </PersonRow>
            ))}
          </View>
        </View>
      ) : null}

      {friendRequestsError ? (
        <Text style={[type.bodySm, { color: colors.pink, marginTop: spacing.md }]}>{friendRequestsError}</Text>
      ) : null}

      {friendLiveMoments.length > 0 ? (
        <View style={styles.section}>
          <SectionTitle title="Playing now" />
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.liveRow}>
            {friendLiveMoments.map((m) => {
              const friend = m.friends?.[0];
              const friendName = friend?.displayName ?? "Friend";
              const total = withSeededCrowd(m).totalResponses;
              return (
                <Pressable
                  key={m.id}
                  style={({ pressed }) => [styles.liveCard, pressed && { opacity: 0.85 }]}
                  onPress={() => {
                    capture("friend_moment_opened", {
                      moment_id: m.id,
                      source: "friends_hub",
                    });
                    jumpToMoment(m.id);
                  }}
                  accessibilityRole="button"
                  accessibilityLabel={`Join ${friendName} on ${m.prompt}`}
                >
                  <View style={styles.liveTop}>
                    <AvatarImage displayName={friendName} avatarKey={friend?.avatarKey} size={28} />
                    <Text style={[type.bodySm, styles.liveName]} numberOfLines={1}>
                      {friendName}
                    </Text>
                    <View style={styles.liveDot} />
                  </View>
                  <Text style={[type.bodySm, { color: colors.paper }]} numberOfLines={2}>
                    {m.prompt}
                  </Text>
                  <View style={styles.liveFooter}>
                    <Text style={[type.metadata, { color: colors.lilac }]}>{formatCount(total)} playing</Text>
                    <View style={styles.joinChip}>
                      <Text style={[styles.joinText, { fontFamily: ui.bodyBold }]}>{t("join")}</Text>
                    </View>
                  </View>
                </Pressable>
              );
            })}
          </ScrollView>
        </View>
      ) : null}

      {actionableChallenges.length > 0 || actionableMatches.length > 0 ? (
        <View style={styles.section}>
          <SectionTitle
            title={t("yourTurnTitle")}
            count={actionableChallenges.length + actionableMatches.length}
          />
          <View style={styles.list}>
            {actionableChallenges.map((c, i) => {
              const other = c.role === "challenger" ? c.opponent : c.challenger;
              const pendingIncoming = c.status === "pending" && c.role === "opponent";
              const canPlay =
                (c.status === "active" || c.status === "pending") &&
                !c.iHavePlayed &&
                Boolean(onPlayChallenge);
              return (
                <PersonRow
                  key={c.id}
                  first={i === 0}
                  name={c.gameTitle}
                  avatarKey={other.avatarKey}
                  subtitle={challengeSubtitle(c)}
                >
                  {pendingIncoming ? (
                    <>
                      <IconButton
                        icon="close-outline"
                        label={t("declineChallenge")}
                        busy={busy === `chal-decline:${c.id}`}
                        onPress={() => void onDeclineChallenge(c)}
                        disabled={busy !== null}
                        subtle
                      />
                      <IconButton
                        icon="checkmark"
                        label={t("acceptChallenge")}
                        tone="lime"
                        busy={busy === `chal-accept:${c.id}`}
                        onPress={() => void onAcceptChallenge(c)}
                        disabled={busy !== null}
                      />
                    </>
                  ) : canPlay ? (
                    <Pressable
                      onPress={() => onPlayOpenChallenge(c)}
                      style={({ pressed }) => [styles.textButton, pressed && { opacity: 0.7 }]}
                      accessibilityRole="button"
                      accessibilityLabel={t("playChallenge")}
                    >
                      <Text style={[styles.textButtonLabel, { fontFamily: ui.bodyBold }]}>
                        {t("playChallenge")}
                      </Text>
                    </Pressable>
                  ) : null}
                </PersonRow>
              );
            })}
            {actionableMatches.map((m, i) => {
              const name = m.opponent?.displayName ?? t("opponent");
              const first = actionableChallenges.length === 0 && i === 0;
              return (
                <PersonRow
                  key={m.id}
                  first={first}
                  name={m.gameTitle}
                  avatarKey={m.opponent?.avatarKey ?? null}
                  subtitle={fill(t("matchFoundVs"), { name })}
                >
                  {onPlayOnlineMatch ? (
                    <Pressable
                      onPress={() => {
                        void resolveFeedGame(m.gameKey, {
                          title: m.gameTitle,
                          feed: feedGames,
                          hint: {
                            title: m.gameTitle,
                            blurb: m.gameBlurb,
                            engine: m.engine,
                            variation: m.variation,
                            config: m.config,
                          },
                        }).then((game) =>
                          onPlayOnlineMatch(game, {
                            id: m.id,
                            seed: m.seed,
                            opponent: m.opponent
                              ? {
                                  displayName: m.opponent.displayName,
                                  avatarKey: m.opponent.avatarKey ?? null,
                                }
                              : undefined,
                          }),
                        );
                      }}
                      style={({ pressed }) => [styles.textButton, pressed && { opacity: 0.7 }]}
                      accessibilityRole="button"
                      accessibilityLabel={t("playChallenge")}
                    >
                      <Text style={[styles.textButtonLabel, { fontFamily: ui.bodyBold }]}>
                        {t("playChallenge")}
                      </Text>
                    </Pressable>
                  ) : null}
                </PersonRow>
              );
            })}
          </View>
        </View>
      ) : null}

      <View style={styles.section}>
        <SectionTitle title="Your friends" count={friends.length || undefined} />
        {friendsError ? (
          <Text style={[type.bodySm, { color: colors.pink }]} accessibilityRole="alert">
            {friendsError}
          </Text>
        ) : null}
        {friends.length ? (
          <View style={styles.list}>
            {friends.map((f, i) => (
              <PersonRow
                key={f.userId}
                first={i === 0}
                name={f.displayName}
                avatarKey={f.avatarKey}
                subtitle={formatFriendCode(friendCodeFor(f.userId))}
                mono
              >
                {onChallengeFriend ? (
                  <IconButton
                    icon="flash-outline"
                    label={fill(t("challengeNamed"), { name: f.displayName })}
                    onPress={() => {
                      capture("friend_challenge_clicked", {
                        entry_point: "friends_hub",
                        is_signed_in: true,
                      });
                      onChallengeFriend(f.userId);
                    }}
                    disabled={busy !== null}
                  />
                ) : null}
                <IconButton
                  icon="person-remove-outline"
                  label={`Remove ${f.displayName}`}
                  busy={busy === `remove:${f.userId}`}
                  onPress={() => confirmRemove(f.userId, f.displayName)}
                  disabled={busy !== null}
                  subtle
                />
              </PersonRow>
            ))}
          </View>
        ) : (
          <View style={[styles.card, styles.empty]}>
            <View style={styles.emptyIcon}>
              <Ionicons name="people-outline" size={26} color={colors.lilac} />
            </View>
            <Text style={[type.bodyLg, { color: colors.paper, fontFamily: ui.bodyBold }]}>{t("noFriends")}</Text>
            <Text style={[type.bodySm, { color: colors.lilac, textAlign: "center" }]}>
              Send your invite link. Friends who open it are added straight away.
            </Text>
            <PrimaryButton
              label={t("inviteFriends")}
              icon="share-outline"
              onPress={() => void inviteFriends()}
              style={{ alignSelf: "stretch", marginTop: spacing.xs }}
            />
          </View>
        )}
      </View>

      {historyMatches.length > 0 || waitingOrDoneChallenges.length > 0 ? (
        <View style={styles.section}>
          <SectionTitle title={t("battleHistoryTitle")} />
          <View style={styles.list}>
            {waitingOrDoneChallenges.map((c, i) => {
              const other = c.role === "challenger" ? c.opponent : c.challenger;
              const canSee = challengeCanShowResult(c);
              return (
                <PersonRow
                  key={c.id}
                  first={i === 0}
                  name={c.gameTitle}
                  avatarKey={other.avatarKey}
                  subtitle={challengeSubtitle(c)}
                >
                  {canSee ? (
                    <Pressable
                      onPress={() => {
                        capture("battle_result_opened", {
                          entry_point: "friends_hub",
                          duel_type: "challenge",
                          challenge_id: c.id,
                          game_id: c.gameKey,
                          status: c.status,
                        });
                        setViewingResult({
                          kind: "challenge",
                          gameTitle: c.gameTitle,
                          myScore: c.myScore ?? 0,
                          theirScore: c.theirScore ?? null,
                          opponentName: other.displayName,
                          opponentAvatarKey: other.avatarKey ?? null,
                          status: c.status,
                        });
                      }}
                      style={({ pressed }) => [styles.resultChip, pressed && { opacity: 0.8 }]}
                      accessibilityRole="button"
                      accessibilityLabel={t("seeChallengeResult")}
                    >
                      <Text style={styles.resultChipText}>{t("seeChallengeResult")}</Text>
                    </Pressable>
                  ) : null}
                </PersonRow>
              );
            })}
            {historyMatches.map((m, i) => {
              const first = waitingOrDoneChallenges.length === 0 && i === 0;
              const canSee = matchCanShowResult(m);
              const subtitle = matchHistorySubtitle(m, {
                opponent: t("opponent"),
                waiting: (name) => fill(t("waitingForOpponent"), { name }),
                matched: (name) => fill(t("matchFoundVs"), { name }),
                scored: (my, their, name) => fill(t("challengeCompleted"), { my, their, name }),
                cancelled: t("matchCancelled"),
              });
              return (
                <PersonRow
                  key={m.id}
                  first={first}
                  name={m.gameTitle}
                  avatarKey={m.opponent?.avatarKey ?? null}
                  subtitle={subtitle}
                >
                  {canSee ? (
                    <Pressable
                      onPress={() => {
                        capture("battle_result_opened", {
                          entry_point: "friends_hub",
                          duel_type: "online",
                          match_id: m.id,
                          game_id: m.gameKey,
                          status: effectiveMatchStatus(m),
                        });
                        setViewingResult({
                          kind: "match",
                          gameTitle: m.gameTitle,
                          myScore: m.myScore ?? 0,
                          theirScore: m.theirScore ?? null,
                          opponentName: m.opponent?.displayName ?? t("opponent"),
                          opponentAvatarKey: m.opponent?.avatarKey ?? null,
                          status: effectiveMatchStatus(m),
                        });
                      }}
                      style={({ pressed }) => [styles.resultChip, pressed && { opacity: 0.8 }]}
                      accessibilityRole="button"
                      accessibilityLabel={t("seeChallengeResult")}
                    >
                      <Text style={styles.resultChipText}>{t("seeChallengeResult")}</Text>
                    </Pressable>
                  ) : null}
                </PersonRow>
              );
            })}
          </View>
        </View>
      ) : null}

      {friendRequests.outgoing.length > 0 ? (
        <View style={styles.section}>
          <SectionTitle title="Sent requests" />
          <View style={styles.list}>
            {friendRequests.outgoing.map((r, i) => (
              <PersonRow
                key={r.id}
                first={i === 0}
                name={r.displayName}
                avatarKey={r.avatarKey}
                subtitle="Waiting for reply"
              >
                <Pressable
                  onPress={() => cancelRequest(r.id, r.displayName)}
                  disabled={busy !== null}
                  style={({ pressed }) => [styles.textButton, pressed && { opacity: 0.7 }]}
                  accessibilityRole="button"
                  accessibilityLabel={`Cancel request to ${r.displayName}`}
                >
                  {busy === `cancel:${r.id}` ? (
                    <ActivityIndicator size="small" color={colors.lime} />
                  ) : (
                    <Text style={[styles.textButtonLabel, { fontFamily: ui.bodyBold }]}>{t("cancel")}</Text>
                  )}
                </Pressable>
              </PersonRow>
            ))}
          </View>
        </View>
      ) : null}
    </ScrollView>
  );
}

function Header({
  subtitle,
  onInvite,
  onLeaderboard,
  onBack,
}: {
  subtitle: string;
  onInvite: () => void;
  onLeaderboard?: () => void;
  onBack?: () => void;
}) {
  const { t, fonts: ui } = useLanguage();
  return (
    <View style={styles.header}>
      {onBack ? (
        <Pressable
          onPress={onBack}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel={t("goBack")}
          style={({ pressed }) => [styles.backBtn, pressed && { opacity: 0.75 }]}
        >
          <Ionicons name="arrow-back" size={20} color={colors.pinkSoft} />
        </Pressable>
      ) : null}
      <View style={{ flex: 1 }}>
        <Text style={[type.screenTitle, { color: colors.paper, fontFamily: ui.display }]}>{t("friendsTitle")}</Text>
        <Text style={[type.bodySm, { color: colors.lilac }]}>{subtitle}</Text>
      </View>
      {onLeaderboard ? <IconButton icon="trophy-outline" label={t("leaderboard")} onPress={onLeaderboard} /> : null}
      <Pressable
        onPress={onInvite}
        accessibilityRole="button"
        accessibilityLabel={t("inviteFriends")}
        style={({ pressed }) => [styles.invitePill, pressed && { opacity: 0.8 }]}
      >
        <Ionicons name="person-add-outline" size={16} color={colors.ink} />
        <Text style={[styles.invitePillText, { fontFamily: ui.bodyBold }]}>{t("invite")}</Text>
      </Pressable>
    </View>
  );
}

function MyCodeRow({ playerId }: { playerId: string }) {
  const { t, fonts: ui } = useLanguage();
  const code = formatFriendCode(friendCodeFor(playerId));
  const [copied, setCopied] = useState(false);
  const resetTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (resetTimer.current) clearTimeout(resetTimer.current);
  }, []);

  async function copy() {
    await Clipboard.setStringAsync(code);
    capture("friend_code_copied", { source: "friends" });
    setCopied(true);
    if (resetTimer.current) clearTimeout(resetTimer.current);
    resetTimer.current = setTimeout(() => setCopied(false), 2000);
  }

  return (
    <View style={styles.myIdRow}>
      <Text style={[type.bodySm, { color: colors.lilac, fontFamily: ui.body }]}>{t("yourCode")}</Text>
      <Text style={styles.myId} numberOfLines={1} selectable>
        {code}
      </Text>
      <IconButton
        icon={copied ? "checkmark" : "copy-outline"}
        label={copied ? "Copied" : "Copy friend code"}
        tone={copied ? "lime" : "neutral"}
        onPress={() => void copy()}
        small
      />
      <IconButton
        icon="share-social-outline"
        label="Share invite link"
        onPress={() => void shareAppInvite(playerId, "friends_profile")}
        small
      />
    </View>
  );
}

function SectionTitle({ title, count }: { title: string; count?: number }) {
  return (
    <View style={styles.sectionHeader}>
      <Text style={[type.micro, styles.sectionLabel]}>{title.toUpperCase()}</Text>
      {count ? (
        <View style={styles.countBadge}>
          <Text style={styles.countText}>{count}</Text>
        </View>
      ) : null}
    </View>
  );
}

function PersonRow({
  name,
  avatarKey,
  subtitle,
  first,
  mono,
  children,
}: {
  name: string;
  avatarKey: string | null;
  subtitle: string;
  first: boolean;
  mono?: boolean;
  children: ReactNode;
}) {
  return (
    <View style={[styles.personRow, !first && styles.personDivider]}>
      <AvatarImage displayName={name} avatarKey={avatarKey} size={44} />
      <View style={{ flex: 1 }}>
        <Text style={[type.bodyLg, { color: colors.paper, fontFamily: fonts.bodyBold }]} numberOfLines={1}>
          {name}
        </Text>
        <Text style={[type.metadata, { color: colors.lilac }, mono && { fontFamily: fonts.mono }]} numberOfLines={1}>
          {subtitle}
        </Text>
      </View>
      <View style={styles.rowActions}>{children}</View>
    </View>
  );
}

function IconButton({
  icon,
  label,
  onPress,
  tone = "neutral",
  busy,
  disabled,
  subtle,
  small,
}: {
  icon: ComponentProps<typeof Ionicons>["name"];
  label: string;
  onPress: () => void;
  tone?: "neutral" | "lime";
  busy?: boolean;
  disabled?: boolean;
  subtle?: boolean;
  small?: boolean;
}) {
  const fg = tone === "lime" ? colors.ink : subtle ? colors.lilac : colors.paper;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      disabled={disabled}
      hitSlop={4}
      style={({ pressed }) => [
        styles.iconButton,
        small && styles.iconButtonSmall,
        subtle && styles.iconButtonSubtle,
        tone === "lime" && styles.iconButtonLime,
        (pressed || (disabled && !busy)) && { opacity: 0.6 },
      ]}
    >
      {busy ? <ActivityIndicator size="small" color={fg} /> : <Ionicons name={icon} size={small ? 16 : 18} color={fg} />}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  wrap: { flex: 1, backgroundColor: feedSpec.screen },
  inner: { paddingHorizontal: spacing.margin, paddingBottom: spacing.xl },
  center: {
    flex: 1,
    backgroundColor: colors.ink,
    alignItems: "center",
    justifyContent: "center",
  },
  header: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  backBtn: {
    width: 40,
    height: 40,
    borderRadius: 20,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.cardAlt,
  },
  invitePill: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    height: 38,
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    backgroundColor: colors.lime,
  },
  invitePillText: { fontFamily: fonts.bodyBold, fontSize: 14, color: colors.ink },
  card: {
    backgroundColor: colors.card,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.line,
    padding: spacing.md,
    gap: spacing.sm,
  },
  hero: { marginTop: spacing.lg, alignItems: "center", paddingVertical: spacing.xl, gap: spacing.sm },
  heroIcon: {
    width: 64,
    height: 64,
    borderRadius: 32,
    backgroundColor: colors.pinkFill,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: spacing.xs,
  },
  heroTitle: { color: colors.paper, fontFamily: fonts.bodyBold, fontSize: 18, textAlign: "center" },
  heroBody: { color: colors.lilac, textAlign: "center", maxWidth: 300 },
  heroActions: { alignSelf: "stretch", gap: spacing.sm, marginTop: spacing.md },
  notice: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    marginTop: spacing.md,
    padding: 12,
    borderRadius: radius.md,
    borderWidth: 1,
  },
  noticeSuccess: { backgroundColor: colors.limeFill, borderColor: "rgba(198, 255, 61, 0.4)" },
  noticeError: { backgroundColor: colors.pinkFill, borderColor: colors.pinkGlow },
  section: { marginTop: spacing.lg, gap: spacing.sm },
  sectionHeader: { flexDirection: "row", alignItems: "center", gap: spacing.sm, paddingHorizontal: 4 },
  sectionLabel: { color: colors.lilac, letterSpacing: 1.2, fontFamily: fonts.bodyBold },
  countBadge: {
    minWidth: 20,
    height: 20,
    paddingHorizontal: 6,
    borderRadius: 10,
    backgroundColor: colors.pink,
    alignItems: "center",
    justifyContent: "center",
  },
  countText: { fontFamily: fonts.bodyBold, fontSize: 11, color: colors.paper },
  myIdRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  myId: { flex: 1, fontFamily: fonts.mono, fontSize: 16, lineHeight: 22, color: colors.lime, letterSpacing: 1 },
  addRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  inputRow: {
    flex: 1,
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    height: 42,
    backgroundColor: colors.ink,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.line,
    paddingLeft: 12,
    paddingRight: 6,
  },
  inputValid: { borderColor: colors.lime },
  inputInvalid: { borderColor: colors.pink },
  input: {
    flex: 1,
    height: "100%",
    color: colors.paper,
    fontFamily: fonts.mono,
    fontSize: 15,
    letterSpacing: 1,
  },
  pasteChip: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: radius.pill,
    backgroundColor: colors.cardAlt,
  },
  pasteText: { fontFamily: fonts.bodyBold, fontSize: 12, color: colors.paper },
  sendButton: {
    paddingHorizontal: 16,
    height: 42,
    borderRadius: radius.md,
    backgroundColor: colors.cardAlt,
    borderWidth: 1,
    borderColor: colors.line,
    alignItems: "center",
    justifyContent: "center",
  },
  sendButtonReady: { backgroundColor: colors.lime, borderColor: colors.lime },
  addText: { fontFamily: fonts.bodyBold, fontSize: 14 },
  liveRow: { gap: spacing.sm, paddingRight: spacing.margin },
  liveCard: {
    width: 200,
    backgroundColor: colors.card,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.line,
    padding: spacing.md,
    gap: spacing.sm,
  },
  liveTop: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  liveName: { flex: 1, color: colors.paper, fontFamily: fonts.bodyBold },
  liveDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: colors.limeLive },
  liveFooter: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginTop: "auto" },
  joinChip: {
    paddingHorizontal: 12,
    paddingVertical: 5,
    borderRadius: radius.pill,
    backgroundColor: colors.pink,
  },
  joinText: { fontFamily: fonts.bodyBold, fontSize: 12, color: colors.paper },
  list: {
    backgroundColor: colors.card,
    borderRadius: radius.lg,
    borderWidth: 1,
    borderColor: colors.line,
    paddingHorizontal: spacing.md,
  },
  personRow: { flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 12 },
  personDivider: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.line },
  rowActions: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  iconButton: {
    width: 38,
    height: 38,
    borderRadius: 19,
    backgroundColor: colors.cardAlt,
    borderWidth: 1,
    borderColor: colors.line,
    alignItems: "center",
    justifyContent: "center",
  },
  iconButtonSmall: { width: 32, height: 32, borderRadius: 16 },
  iconButtonSubtle: { backgroundColor: "transparent", borderColor: "transparent" },
  iconButtonLime: { backgroundColor: colors.lime, borderColor: colors.lime },
  textButton: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    minWidth: 72,
    alignItems: "center",
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: colors.line,
  },
  textButtonLabel: { fontFamily: fonts.bodyBold, fontSize: 13, color: colors.lilac },
  resultChip: {
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: radius.pill,
    backgroundColor: colors.cardAlt,
  },
  resultChipText: { fontFamily: fonts.bodyBold, fontSize: 12, color: colors.lime },
  empty: { alignItems: "center", paddingVertical: spacing.lg, gap: spacing.sm },
  emptyIcon: {
    width: 52,
    height: 52,
    borderRadius: 26,
    backgroundColor: colors.cardAlt,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: spacing.xs,
  },
});
