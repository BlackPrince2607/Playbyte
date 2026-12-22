import Ionicons from "@expo/vector-icons/Ionicons";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  FlatList,
  Keyboard,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { isApiError, type MomentComment } from "../api";
import { capture } from "../lib/analytics";
import { COMMENT_MAX, deleteComment, fetchComments, postComment, reportComment } from "../lib/social";
import { timeAgo } from "../lib/timeAgo";
import { useMountedRef } from "../lib/useMounted";
import { colors, radius, spacing } from "../theme/colors";
import { fonts, type } from "../theme/typography";
import { AvatarImage } from "./AvatarImage";
import { BottomSheetShell } from "./BottomSheetShell";
import { ErrorState } from "./ErrorState";
import { PrimaryButton } from "./PrimaryButton";
import { ScreenLoading } from "./ScreenLoading";

type Props = {
  momentId?: string;
  /** Mini-game thread. When set, comments load from the game endpoints. */
  gameKey?: string;
  /** Stable analytics id for a feed moment, such as trivia, quiz, or poll. */
  analyticsGameId?: string;
  visible: boolean;
  onClose: () => void;
  isSignedIn: boolean;
  onSignIn?: () => void;
  onTotalChange: (total: number) => void;
};

const errorText = (e: unknown, fallback: string) =>
  isApiError(e) ? e.userMessage : e instanceof Error ? e.message : fallback;

export function CommentsSheet({ momentId = "", gameKey, analyticsGameId, visible, onClose, isSignedIn, onSignIn, onTotalChange }: Props) {
  const commentGameId = gameKey ?? analyticsGameId ?? "moment";
  const mounted = useMountedRef();
  const insets = useSafeAreaInsets();
  const [comments, setComments] = useState<MomentComment[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [draft, setDraft] = useState("");
  const [posting, setPosting] = useState(false);
  const [postError, setPostError] = useState("");
  /** Extra bottom space so the composer sits above the keyboard (Modal ignores adjustResize). */
  const [keyboardInset, setKeyboardInset] = useState(0);
  /** Drops responses from a previous open or moment. */
  const generation = useRef(0);

  useEffect(() => {
    if (!visible) {
      setKeyboardInset(0);
      return;
    }
    const showEvent = Platform.OS === "ios" ? "keyboardWillShow" : "keyboardDidShow";
    const hideEvent = Platform.OS === "ios" ? "keyboardWillHide" : "keyboardDidHide";
    const show = Keyboard.addListener(showEvent, (e) => {
      // BottomSheetShell already pads safe-area bottom; keyboard height is from screen bottom.
      setKeyboardInset(Math.max(0, e.endCoordinates.height - insets.bottom));
    });
    const hide = Keyboard.addListener(hideEvent, () => setKeyboardInset(0));
    return () => {
      show.remove();
      hide.remove();
    };
  }, [visible, insets.bottom]);

  const applyTotal = useCallback(
    (n: number) => {
      setTotal(n);
      onTotalChange(n);
    },
    [onTotalChange],
  );

  const loadFirst = useCallback(async () => {
    const gen = ++generation.current;
    setLoading(true);
    setLoadError("");
    try {
      const page = await fetchComments(momentId, null, gameKey);
      if (!mounted.current || gen !== generation.current) return;
      setComments(page.comments);
      setCursor(page.nextCursor);
      applyTotal(page.total);
    } catch (e) {
      if (mounted.current && gen === generation.current) setLoadError(errorText(e, "Could not load comments."));
    } finally {
      if (mounted.current && gen === generation.current) setLoading(false);
    }
  }, [momentId, gameKey, mounted, applyTotal]);

  useEffect(() => {
    if (!visible) return;
    setPostError("");
    void loadFirst();
  }, [visible, loadFirst]);

  async function loadMore() {
    if (!cursor || loadingMore || loading) return;
    const gen = generation.current;
    setLoadingMore(true);
    try {
      const page = await fetchComments(momentId, cursor, gameKey);
      if (!mounted.current || gen !== generation.current) return;
      setComments((prev) => {
        const seen = new Set(prev.map((c) => c.id));
        return [...prev, ...page.comments.filter((c) => !seen.has(c.id))];
      });
      setCursor(page.nextCursor);
    } catch {
      /* the next scroll retries */
    } finally {
      if (mounted.current) setLoadingMore(false);
    }
  }

  async function send() {
    const body = draft.trim();
    if (!body || posting) return;
    setPosting(true);
    setPostError("");
    try {
      const res = await postComment(momentId, body, gameKey);
      if (!mounted.current) return;
      setComments((prev) => [res.comment, ...prev]);
      applyTotal(res.total);
      setDraft("");
      capture("moment_comment_posted", {
        moment_id: gameKey ? null : momentId,
        game_id: commentGameId,
        comment_id: res.comment.id,
      });
    } catch (e) {
      if (mounted.current) setPostError(errorText(e, "Could not post your comment."));
    } finally {
      if (mounted.current) setPosting(false);
    }
  }

  function remove(c: MomentComment) {
    Alert.alert("Delete comment?", "This can't be undone.", [
      { text: "Cancel", style: "cancel" },
      {
        text: "Delete",
        style: "destructive",
        onPress: async () => {
          try {
            const res = await deleteComment(momentId, c.id, gameKey);
            if (!mounted.current) return;
            setComments((prev) => prev.filter((x) => x.id !== c.id));
            applyTotal(res.total);
            capture("moment_comment_deleted", {
              moment_id: gameKey ? null : momentId,
        game_id: commentGameId,
              comment_id: c.id,
            });
          } catch (e) {
            Alert.alert("Could not delete", errorText(e, "Try again."));
          }
        },
      },
    ]);
  }

  function report(c: MomentComment) {
    Alert.alert("Report comment?", `Report ${c.author.displayName}'s comment for review?`, [
      { text: "Cancel", style: "cancel" },
      {
        text: "Report",
        style: "destructive",
        onPress: async () => {
          try {
            await reportComment(c.id);
            capture("moment_comment_reported", {
              moment_id: gameKey ? null : momentId,
        game_id: commentGameId,
              comment_id: c.id,
            });
            Alert.alert("Thanks", "We'll take a look.");
          } catch (e) {
            Alert.alert("Could not report", errorText(e, "Try again."));
          }
        },
      },
    ]);
  }

  const renderComment = ({ item: c }: { item: MomentComment }) => (
    <Pressable
      style={styles.row}
      onLongPress={() => (c.mine ? remove(c) : report(c))}
      delayLongPress={350}
      accessibilityHint={c.mine ? "Long press to delete" : "Long press to report"}
    >
      <AvatarImage displayName={c.author.displayName} avatarKey={c.author.avatarKey} size={34} />
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={[type.metadata, { color: colors.lilac }]}>
          <Text style={{ color: colors.paper, fontFamily: fonts.bodyBold }}>{c.mine ? "You" : c.author.displayName}</Text>
          {"  "}
          {timeAgo(c.createdAt)}
        </Text>
        <Text style={[type.bodySm, { color: colors.paper }]}>{c.body}</Text>
      </View>
      {c.mine ? (
        <Pressable onPress={() => remove(c)} hitSlop={10} accessibilityRole="button" accessibilityLabel="Delete comment">
          <Ionicons name="trash-outline" size={16} color={colors.lilac} />
        </Pressable>
      ) : null}
    </Pressable>
  );

  let body: ReactNode;
  if (loading && comments.length === 0) {
    body = <ScreenLoading style={styles.center} />;
  } else if (loadError && comments.length === 0) {
    body = (
      <ErrorState
        message={loadError}
        onRetry={() => void loadFirst()}
        compact
        style={styles.center}
      />
    );
  } else {
    body = (
      <FlatList
        data={comments}
        keyExtractor={(c) => c.id}
        renderItem={renderComment}
        contentContainerStyle={comments.length ? styles.list : styles.center}
        keyboardShouldPersistTaps="handled"
        onEndReached={() => void loadMore()}
        onEndReachedThreshold={0.5}
        ListEmptyComponent={
          <Text style={[type.bodySm, { color: colors.lilac, textAlign: "center" }]}>
            No comments yet. Start the conversation.
          </Text>
        }
        ListFooterComponent={loadingMore ? <ActivityIndicator color={colors.lime} size="small" /> : null}
      />
    );
  }

  const title = total > 0 ? `${total} ${total === 1 ? "comment" : "comments"}` : "Comments";

  return (
    <BottomSheetShell
      visible={visible}
      onClose={onClose}
      title={title}
      sheetStyle={styles.sheet}
    >
      <View style={{ flex: 1, paddingBottom: keyboardInset }}>
        <View style={{ flex: 1 }}>{body}</View>

        {isSignedIn ? (
          <View style={{ gap: spacing.xs }}>
            {postError ? (
              <Text style={[type.metadata, { color: colors.pink }]} accessibilityRole="alert">
                {postError}
              </Text>
            ) : null}
            <View style={styles.composer}>
              <TextInput
                value={draft}
                onChangeText={setDraft}
                placeholder="Add a comment…"
                placeholderTextColor={colors.lilac}
                style={[type.bodySm, styles.input]}
                maxLength={COMMENT_MAX}
                multiline
                editable={!posting}
                accessibilityLabel="Comment"
              />
              <Pressable
                onPress={() => void send()}
                disabled={!draft.trim() || posting}
                style={[styles.send, (!draft.trim() || posting) && { opacity: 0.55 }]}
                accessibilityRole="button"
                accessibilityLabel="Post comment"
              >
                {posting ? (
                  <ActivityIndicator color={colors.ink} size="small" />
                ) : (
                  <Ionicons name="arrow-up" size={18} color={colors.ink} />
                )}
              </Pressable>
            </View>
            {draft.length > COMMENT_MAX - 40 ? (
              <Text style={[type.micro, { color: colors.lilac, textAlign: "right" }]}>
                {COMMENT_MAX - draft.length} left
              </Text>
            ) : null}
          </View>
        ) : onSignIn ? (
          <PrimaryButton
            label="Sign in to comment"
            onPress={() => {
              onClose();
              onSignIn();
            }}
          />
        ) : (
          <Text style={[type.bodySm, { color: colors.lilac, textAlign: "center" }]}>Sign in to comment.</Text>
        )}
      </View>
    </BottomSheetShell>
  );
}

const styles = StyleSheet.create({
  sheet: {
    height: "70%",
    maxHeight: "88%",
  },
  list: { paddingVertical: spacing.sm, gap: spacing.md },
  center: { flexGrow: 1, alignItems: "center", justifyContent: "center", gap: spacing.md },
  row: { flexDirection: "row", gap: spacing.sm, alignItems: "flex-start" },
  composer: {
    flexDirection: "row",
    alignItems: "flex-end",
    gap: spacing.sm,
    backgroundColor: colors.cardAlt,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: colors.line,
    paddingLeft: spacing.md,
    paddingRight: 6,
    paddingVertical: 6,
  },
  input: { flex: 1, color: colors.paper, maxHeight: 96, paddingVertical: 6 },
  send: {
    width: 34,
    height: 34,
    borderRadius: 17,
    backgroundColor: colors.lime,
    alignItems: "center",
    justifyContent: "center",
  },
});
