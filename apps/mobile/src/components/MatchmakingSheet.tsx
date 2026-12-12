import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Modal, Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import type { OnlineMatch } from "../api";
import { isApiError } from "../api";
import { useLanguage } from "../context/LanguageContext";
import { fill } from "../i18n/strings";
import { capture, trackScreen } from "../lib/analytics";
import {
  cancelMatchmakingTicket,
  enqueueMatchmaking,
  getMatch,
  getMatchmakingTicket,
  matchmakingHeartbeat,
} from "../lib/matchmaking";
import { colors, radius, spacing } from "../theme/colors";
import { type } from "../theme/typography";
import { PrimaryButton } from "./PrimaryButton";

type Props = {
  visible: boolean;
  gameKey: string;
  gameTitle: string;
  onClose: () => void;
  onMatched: (match: OnlineMatch) => void;
  onNeedSignIn: () => void;
  signedIn: boolean;
  entryPoint?: string;
};

type Phase = "searching" | "countdown" | "failed";

export function MatchmakingSheet({
  visible,
  gameKey,
  gameTitle,
  onClose,
  onMatched,
  onNeedSignIn,
  signedIn,
  entryPoint = "game_result",
}: Props) {
  const { t, fonts: ui } = useLanguage();
  const insets = useSafeAreaInsets();
  const [phase, setPhase] = useState<Phase>("searching");
  const [error, setError] = useState("");
  const [countdown, setCountdown] = useState(0);
  const [opponentName, setOpponentName] = useState("");
  const ticketId = useRef<string | null>(null);
  const matchRef = useRef<OnlineMatch | null>(null);
  const started = useRef(false);
  const searchStartedAt = useRef(Date.now());
  const searchAttemptId = useRef(`mm_${Date.now().toString(36)}`);
  const attemptNumber = useRef(1);
  const matchedOnce = useRef(false);

  useEffect(() => {
    if (!visible) {
      started.current = false;
      ticketId.current = null;
      matchRef.current = null;
      matchedOnce.current = false;
      attemptNumber.current = 1;
      setPhase("searching");
      setError("");
      setCountdown(0);
      return;
    }
    trackScreen("battle_matchmaking");
    if (!signedIn) {
      onNeedSignIn();
      onClose();
      return;
    }
    if (started.current) return;
    started.current = true;
    let cancelled = false;
    let pollTimer: ReturnType<typeof setInterval> | undefined;
    let heartbeatTimer: ReturnType<typeof setInterval> | undefined;
    searchStartedAt.current = Date.now();
    searchAttemptId.current = `mm_${Date.now().toString(36)}`;
    matchedOnce.current = false;
    capture("matchmaking_started", {
      entry_point: entryPoint,
      game_id: gameKey,
      search_attempt_id: searchAttemptId.current,
      attempt_number: attemptNumber.current,
    });

    function emitMatched(match: OnlineMatch) {
      if (matchedOnce.current) return;
      matchedOnce.current = true;
      capture("matchmaking_matched", {
        entry_point: entryPoint,
        game_id: gameKey,
        ticket_id: ticketId.current,
        match_id: match.id,
        search_attempt_id: searchAttemptId.current,
        attempt_number: attemptNumber.current,
        elapsed_ms: Date.now() - searchStartedAt.current,
      });
      trackScreen("battle_opponent_found");
    }

    async function begin() {
      try {
        const ticket = await enqueueMatchmaking({ gameKey });
        if (cancelled) return;
        ticketId.current = ticket.id;
        if (ticket.match) {
          await enterMatch(ticket.match);
          return;
        }
        pollTimer = setInterval(() => {
          void poll();
        }, 1200);
        heartbeatTimer = setInterval(() => {
          if (ticketId.current) void matchmakingHeartbeat(ticketId.current).catch(() => {});
        }, 5000);
      } catch (e) {
        if (cancelled) return;
        setPhase("failed");
        setError(isApiError(e) ? e.userMessage : t("matchSearchFailed"));
        capture("matchmaking_failed", {
          entry_point: entryPoint,
          game_id: gameKey,
          search_attempt_id: searchAttemptId.current,
          attempt_number: attemptNumber.current,
          reason: isApiError(e) ? e.code : "enqueue_error",
          elapsed_ms: Date.now() - searchStartedAt.current,
        });
      }
    }

    async function poll() {
      if (!ticketId.current) return;
      try {
        const ticket = await getMatchmakingTicket(ticketId.current);
        if (ticket.match) {
          await enterMatch(ticket.match);
          return;
        }
        if (ticket.status === "expired" || ticket.status === "cancelled") {
          setPhase("failed");
          setError(t("noOpponent"));
          capture("matchmaking_failed", {
            entry_point: entryPoint,
            game_id: gameKey,
            ticket_id: ticketId.current,
            search_attempt_id: searchAttemptId.current,
            attempt_number: attemptNumber.current,
            reason: ticket.status,
            elapsed_ms: Date.now() - searchStartedAt.current,
          });
          cleanup();
        }
      } catch {
        /* keep polling */
      }
    }

    async function enterMatch(match: OnlineMatch) {
      cleanup();
      emitMatched(match);
      matchRef.current = match;
      setOpponentName(match.opponent?.displayName ?? t("opponent"));
      const secs = match.countdownSeconds ?? 0;
      if (secs > 0) {
        setPhase("countdown");
        setCountdown(secs);
        const end = Date.now() + secs * 1000;
        const tick = setInterval(() => {
          const left = Math.max(0, Math.ceil((end - Date.now()) / 1000));
          setCountdown(left);
          if (left <= 0) {
            clearInterval(tick);
            void finishCountdown(match.id);
          }
        }, 250);
      } else {
        onMatched(match);
        onClose();
      }
    }

    async function finishCountdown(matchId: string) {
      try {
        const fresh = await getMatch(matchId);
        onMatched(fresh);
      } catch {
        if (matchRef.current) onMatched(matchRef.current);
      }
      onClose();
    }

    function cleanup() {
      if (pollTimer) clearInterval(pollTimer);
      if (heartbeatTimer) clearInterval(heartbeatTimer);
    }

    void begin();
    return () => {
      cancelled = true;
      cleanup();
    };
  }, [visible, signedIn, gameKey, onClose, onMatched, onNeedSignIn, t, entryPoint]);

  async function onCancel() {
    if (ticketId.current && phase === "searching") {
      capture("matchmaking_cancelled", {
        entry_point: entryPoint,
        game_id: gameKey,
        ticket_id: ticketId.current,
        search_attempt_id: searchAttemptId.current,
        attempt_number: attemptNumber.current,
        cancel_method: "user",
        elapsed_ms: Date.now() - searchStartedAt.current,
      });
      try {
        await cancelMatchmakingTicket(ticketId.current);
      } catch {
        /* ignore */
      }
    }
    onClose();
  }

  async function onExtend() {
    attemptNumber.current += 1;
    searchStartedAt.current = Date.now();
    searchAttemptId.current = `mm_${Date.now().toString(36)}`;
    matchedOnce.current = false;
    capture("matchmaking_retried", {
      entry_point: entryPoint,
      game_id: gameKey,
      search_attempt_id: searchAttemptId.current,
      attempt_number: attemptNumber.current,
    });
    try {
      const ticket = await enqueueMatchmaking({ gameKey, extend: true });
      ticketId.current = ticket.id;
      setPhase("searching");
      setError("");
      if (ticket.match) {
        if (!matchedOnce.current) {
          matchedOnce.current = true;
          capture("matchmaking_matched", {
            entry_point: entryPoint,
            game_id: gameKey,
            ticket_id: ticket.id,
            match_id: ticket.match.id,
            search_attempt_id: searchAttemptId.current,
            attempt_number: attemptNumber.current,
            elapsed_ms: Date.now() - searchStartedAt.current,
          });
          trackScreen("battle_opponent_found");
        }
        setOpponentName(ticket.match.opponent?.displayName ?? t("opponent"));
        setPhase("countdown");
        setCountdown(ticket.match.countdownSeconds ?? 0);
        matchRef.current = ticket.match;
      }
    } catch (e) {
      setError(isApiError(e) ? e.userMessage : t("matchSearchFailed"));
      capture("matchmaking_failed", {
        entry_point: entryPoint,
        game_id: gameKey,
        search_attempt_id: searchAttemptId.current,
        attempt_number: attemptNumber.current,
        reason: isApiError(e) ? e.code : "enqueue_error",
        elapsed_ms: Date.now() - searchStartedAt.current,
      });
    }
  }

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={() => void onCancel()}>
      <View style={[styles.backdrop, { paddingTop: insets.top + 24, paddingBottom: insets.bottom + 24 }]}>
        <View style={styles.card}>
          <Text style={[type.metadata, styles.eyebrow, { fontFamily: ui.bodyBold }]}>
            {t("playOnline").toUpperCase()}
          </Text>
          <Text style={[type.bodyLg, styles.title, { fontFamily: ui.display, color: colors.paper }]}>
            {gameTitle}
          </Text>
          {phase === "searching" ? (
            <>
              <ActivityIndicator color={colors.lime} size="large" style={{ marginVertical: spacing.lg }} />
              <Text style={[type.bodyLg, { color: colors.lilac, textAlign: "center", fontFamily: ui.body }]}>
                {t("searchingOpponent")}
              </Text>
              <PrimaryButton label={t("cancelSearch")} variant="secondary" onPress={() => void onCancel()} />
            </>
          ) : null}
          {phase === "countdown" ? (
            <>
              <Text style={[type.bodyLg, { color: colors.lime, textAlign: "center", fontFamily: ui.bodyBold }]}>
                {fill(t("matchFoundVs"), { name: opponentName })}
              </Text>
              <Text style={[type.largeScore, { color: colors.paper, marginVertical: spacing.md }]}>{countdown}</Text>
              <Text style={[type.bodySm, { color: colors.lilac, textAlign: "center", fontFamily: ui.body }]}>
                {t("getReady")}
              </Text>
            </>
          ) : null}
          {phase === "failed" ? (
            <>
              <Text style={[type.bodyLg, { color: colors.paper, textAlign: "center", fontFamily: ui.body, marginVertical: spacing.md }]}>
                {error || t("noOpponent")}
              </Text>
              <PrimaryButton label={t("tryAgain")} onPress={() => void onExtend()} />
              <PrimaryButton label={t("close")} variant="secondary" onPress={() => void onCancel()} />
            </>
          ) : null}
          {phase === "searching" ? (
            <Pressable onPress={() => void onExtend()} style={{ marginTop: spacing.sm }}>
              <Text style={[type.bodySm, { color: colors.lilac, textAlign: "center" }]}>{t("keepSearching")}</Text>
            </Pressable>
          ) : null}
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: "rgba(12,8,24,0.82)",
    justifyContent: "center",
    paddingHorizontal: spacing.margin,
  },
  card: {
    backgroundColor: colors.card,
    borderRadius: radius.lg,
    padding: spacing.lg,
    gap: spacing.sm,
    alignItems: "center",
  },
  eyebrow: { color: colors.lilac, letterSpacing: 2 },
  title: { textAlign: "center" },
});
