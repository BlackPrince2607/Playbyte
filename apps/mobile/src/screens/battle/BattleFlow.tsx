import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, StyleSheet, Text, View } from "react-native";
import type { FeedGame, Friend, OnlineMatch } from "../../api";
import { isApiError } from "../../api";
import { useApp } from "../../context/AppContext";
import { useLanguage } from "../../context/LanguageContext";
import { capture, trackScreen } from "../../lib/analytics";
import { createChallenge } from "../../lib/challenges";
import { canLaunchGame, pickCategoryGame, resolveFeedGame } from "../../lib/gameCatalog";
import { getMatch } from "../../lib/matchmaking";
import { colors, feedSpec, spacing } from "../../theme/colors";
import { fonts, type } from "../../theme/typography";
import { FriendsScreen } from "../friends/FriendsScreen";
import { BattleHistoryScreen } from "./BattleHistoryScreen";
import { BattleHomeScreen } from "./BattleHomeScreen";
import type { BattleCategory } from "./categories";
import { ChooseGameScreen } from "./ChooseGameScreen";
import { MatchmakingScreen } from "./MatchmakingScreen";
import { OpponentFoundScreen } from "./OpponentFoundScreen";
import { PickFriendScreen } from "./PickFriendScreen";

type Step = "home" | "friends" | "pickFriend" | "choose" | "creating" | "matchmaking" | "found" | "history";
type Mode = "random" | "friend";

function battleScreenName(step: Step, mode: Mode): string | null {
  switch (step) {
    case "home":
      return "battle_home";
    case "friends":
      return "battle_friends";
    case "pickFriend":
      return "battle_pick_friend";
    case "choose":
      return "battle_choose_game";
    case "matchmaking":
      return "battle_matchmaking";
    case "found":
      return mode === "friend" ? "battle_challenge_ready" : "battle_opponent_found";
    case "history":
      return "battle_history";
    case "creating":
      return null;
  }
}

type Props = {
  active: boolean;
  signedIn: boolean;
  onNeedSignIn: () => void;
  onProfile?: () => void;
  onOpenLeaderboard?: () => void;
  /** Open the embedded Friends hub (e.g. after accepting an invite). */
  initialOpenFriends?: boolean;
  onConsumedOpenFriends?: () => void;
  /** Pre-select a friend (e.g. from Friends hub challenge button). */
  initialFriendId?: string | null;
  onConsumedInitialFriend?: () => void;
  onStartMatch: (
    game: FeedGame,
    match: {
      id: string;
      seed: string;
      opponent?: { displayName: string; avatarKey: string | null };
    },
  ) => void;
  onStartChallenge: (
    game: FeedGame,
    challenge: {
      id: string;
      seed: string;
      opponent?: { displayName: string; avatarKey: string | null };
    },
  ) => void;
};

function hintFromMatch(m: OnlineMatch) {
  return {
    title: m.gameTitle,
    blurb: m.gameBlurb,
    engine: m.engine,
    variation: m.variation,
    config: m.config,
  };
}

export function BattleFlow({
  active,
  signedIn,
  onNeedSignIn,
  onProfile,
  onOpenLeaderboard,
  initialOpenFriends,
  onConsumedOpenFriends,
  initialFriendId,
  onConsumedInitialFriend,
  onStartMatch,
  onStartChallenge,
}: Props) {
  const { items, friends, friendsLoading } = useApp();
  const { t } = useLanguage();
  const [step, setStep] = useState<Step>("home");
  const [mode, setMode] = useState<Mode>("random");
  const [category, setCategory] = useState<BattleCategory | null>(null);
  const [friend, setFriend] = useState<Friend | null>(null);
  const [match, setMatch] = useState<OnlineMatch | null>(null);
  const [launchGame, setLaunchGame] = useState<FeedGame | null>(null);
  const [launchError, setLaunchError] = useState("");
  const [challengeGame, setChallengeGame] = useState<FeedGame | null>(null);
  const [challengeRef, setChallengeRef] = useState<{ id: string; seed: string } | null>(null);
  const [createError, setCreateError] = useState("");
  const activeRef = useRef(active);
  activeRef.current = active;
  const matchLaunch = useRef<AbortController | null>(null);

  useEffect(() => () => matchLaunch.current?.abort(), [active]);

  useEffect(() => {
    if (!active && step === "matchmaking") setStep("choose");
  }, [active, step]);

  const openFriends = useCallback(() => {
    if (!signedIn) {
      onNeedSignIn();
      return;
    }
    setStep("friends");
  }, [signedIn, onNeedSignIn]);

  const reset = useCallback(() => {
    matchLaunch.current?.abort();
    setStep("home");
    setMode("random");
    setCategory(null);
    setFriend(null);
    setMatch(null);
    setLaunchGame(null);
    setLaunchError("");
    setChallengeGame(null);
    setChallengeRef(null);
    setCreateError("");
  }, []);

  useEffect(() => {
    if (!active) return;
    const name = battleScreenName(step, mode);
    if (name) trackScreen(name);
  }, [active, step, mode]);

  const feedGames = useCallback(
    () => items.filter((i): i is FeedGame => i.type === "mini_game"),
    [items],
  );

  const prepareMatchGame = useCallback(
    async (m: OnlineMatch): Promise<FeedGame | null> => {
      const game = await resolveFeedGame(m.gameKey, {
        title: m.gameTitle,
        feed: feedGames(),
        hint: hintFromMatch(m),
      });
      return canLaunchGame(game) ? game : null;
    },
    [feedGames],
  );

  // Deep-link: open Friends hub inside Compete (invite accepted, etc.).
  useEffect(() => {
    if (!initialOpenFriends) return;
    onConsumedOpenFriends?.();
    if (!signedIn) {
      onNeedSignIn();
      return;
    }
    setStep("friends");
  }, [initialOpenFriends, signedIn, onNeedSignIn, onConsumedOpenFriends]);

  // Deep-link from Friends hub: jump straight into friend challenge with that person.
  useEffect(() => {
    if (!initialFriendId) return;
    if (!signedIn) {
      onNeedSignIn();
      onConsumedInitialFriend?.();
      return;
    }
    if (friendsLoading) return;
    const target = friends.find((f) => f.userId === initialFriendId) ?? null;
    onConsumedInitialFriend?.();
    if (!target) {
      setMode("friend");
      setStep("pickFriend");
      return;
    }
    setMode("friend");
    setFriend(target);
    capture("battle_friend_selected", {
      entry_point: "friends_hub",
      selection_method: "preselected",
    });
    setStep("choose");
  }, [initialFriendId, friends, friendsLoading, signedIn, onNeedSignIn, onConsumedInitialFriend]);

  // Warm the game during the opponent-found countdown so GO never hits an empty card.
  useEffect(() => {
    if (!active || step !== "found" || !match || mode !== "random") return;
    let cancelled = false;
    setLaunchError("");
    void (async () => {
      try {
        let fresh = match;
        try {
          fresh = await getMatch(match.id);
          if (!cancelled) setMatch(fresh);
        } catch {
          /* cached match is fine */
        }
        const game = await prepareMatchGame(fresh);
        if (cancelled) return;
        if (!game) {
          setLaunchGame(null);
          setLaunchError(t("gameNeedsNewer"));
          capture("battle_launch_failed", {
            mode: "random",
            entry_point: "compete",
            match_id: fresh.id,
            game_id: fresh.gameKey,
            reason: "game_unavailable",
          });
          return;
        }
        setLaunchGame(game);
      } catch {
        if (!cancelled) {
          setLaunchGame(null);
          setLaunchError(t("couldntStartBody"));
          capture("battle_launch_failed", {
            mode: "random",
            entry_point: "compete",
            match_id: match.id,
            reason: "resolve_error",
          });
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [active, step, match?.id, mode, prepareMatchGame, t]);

  const handleMatched = useCallback((m: OnlineMatch) => {
    if (!activeRef.current) return;
    setMatch(m);
    setLaunchGame(null);
    setLaunchError("");
    setStep("found");
  }, []);

  const handleReadyMatch = useCallback(async () => {
    if (!activeRef.current || !match || (matchLaunch.current && !matchLaunch.current.signal.aborted)) return;
    const launch = new AbortController();
    matchLaunch.current = launch;
    let game = launchGame;
    if (!game || !canLaunchGame(game)) {
      try {
        let fresh = match;
        try {
          fresh = await getMatch(match.id);
        } catch {
          /* cached */
        }
        game = await prepareMatchGame(fresh);
      } catch {
        game = null;
      }
    }
    if (matchLaunch.current === launch) matchLaunch.current = null;
    if (launch.signal.aborted || !activeRef.current) return;
    if (!game) {
      setLaunchError(t("gameNeedsNewer"));
      capture("battle_launch_failed", {
        mode: "random",
        entry_point: "compete",
        match_id: match.id,
        game_id: match.gameKey,
        reason: "game_unavailable",
      });
      return;
    }
    onStartMatch(game, {
      id: match.id,
      seed: match.seed,
      opponent: match.opponent
        ? { displayName: match.opponent.displayName, avatarKey: match.opponent.avatarKey ?? null }
        : undefined,
    });
    reset();
  }, [launchGame, match, onStartMatch, prepareMatchGame, reset, t]);

  const handleReadyChallenge = useCallback(() => {
    if (!activeRef.current || !challengeGame || !challengeRef) return;
    onStartChallenge(challengeGame, {
      ...challengeRef,
      opponent: friend
        ? { displayName: friend.displayName, avatarKey: friend.avatarKey ?? null }
        : undefined,
    });
    reset();
  }, [challengeGame, challengeRef, friend, onStartChallenge, reset]);

  const startFriendChallenge = useCallback(
    async (cat: BattleCategory, opponent: Friend) => {
      setCategory(cat);
      setStep("creating");
      setCreateError("");
      capture("friend_challenge_send_started", {
        entry_point: "compete",
        category_id: cat.id,
      });
      try {
        const game = await pickCategoryGame(cat.gameKeys, { feed: feedGames() });
        if (!canLaunchGame(game)) {
          setCreateError(t("gameNeedsNewer"));
          capture("friend_challenge_send_failed", {
            entry_point: "compete",
            category_id: cat.id,
            reason: "game_unavailable",
          });
          setStep("choose");
          return;
        }
        const created = await createChallenge({
          opponentUserId: opponent.userId,
          gameKey: game.key,
          shareMethod: "compete_friend",
          entryPoint: "compete",
        });
        setChallengeGame(game);
        setChallengeRef({ id: created.id, seed: created.seed });
        setStep("found");
      } catch (e) {
        setCreateError(isApiError(e) ? e.userMessage : t("challengeSendFailed"));
        capture("friend_challenge_send_failed", {
          entry_point: "compete",
          category_id: cat.id,
          reason: isApiError(e) ? e.code : "unknown",
        });
        setStep("choose");
      }
    },
    [feedGames, t],
  );

  if (step === "history") {
    return (
      <BattleHistoryScreen
        onClose={() => setStep("home")}
        onProfile={onProfile}
        onPlayMatch={(game, m) => {
          capture("battle_resume_clicked", {
            entry_point: "battle_history",
            duel_type: "online",
            match_id: m.id,
            game_id: game.key,
          });
          onStartMatch(game, m);
          reset();
        }}
      />
    );
  }

  if (step === "friends") {
    return (
      <FriendsScreen
        onSignIn={onNeedSignIn}
        onOpenLeaderboard={onOpenLeaderboard}
        onBack={reset}
        onChallengeFriend={(friendId) => {
          capture("friend_challenge_clicked", {
            entry_point: "compete_friends",
            is_signed_in: signedIn,
          });
          const target = friends.find((f) => f.userId === friendId) ?? null;
          if (!target) {
            setMode("friend");
            setStep("pickFriend");
            return;
          }
          setMode("friend");
          setFriend(target);
          capture("battle_friend_selected", {
            entry_point: "compete_friends",
            selection_method: "picker",
          });
          setStep("choose");
        }}
        onPlayChallenge={(game, challenge) => {
          capture("battle_resume_clicked", {
            entry_point: "compete_friends",
            duel_type: "challenge",
            challenge_id: challenge.id,
            game_id: game.key,
          });
          onStartChallenge(game, challenge);
          reset();
        }}
        onPlayOnlineMatch={(game, match) => {
          capture("battle_resume_clicked", {
            entry_point: "compete_friends",
            duel_type: "online",
            match_id: match.id,
            game_id: game.key,
          });
          onStartMatch(game, match);
          reset();
        }}
      />
    );
  }

  if (step === "pickFriend") {
    return (
      <PickFriendScreen
        friends={friends}
        onClose={reset}
        onProfile={onProfile}
        onAddFriends={openFriends}
        onSelect={(f) => {
          setFriend(f);
          capture("battle_friend_selected", {
            entry_point: "compete",
            selection_method: "picker",
          });
          setStep("choose");
        }}
      />
    );
  }

  if (step === "choose") {
    return (
      <ChooseGameScreen
        onClose={() => {
          setCreateError("");
          if (mode === "friend") {
            setFriend(null);
            setStep("pickFriend");
            return;
          }
          setStep("home");
        }}
        onProfile={onProfile}
        subtitle={
          mode === "friend" && friend
            ? `Challenge ${friend.displayName} · random playable game`
            : undefined
        }
        error={createError || undefined}
        onContinue={(cat) => {
          setCreateError("");
          capture("battle_category_selected", {
            category_id: cat.id,
            mode,
            entry_point: "compete",
          });
          if (mode === "friend" && friend) {
            void startFriendChallenge(cat, friend);
            return;
          }
          setCategory(cat);
          setStep("matchmaking");
        }}
      />
    );
  }

  if (step === "creating") {
    return (
      <View style={styles.creating}>
        <ActivityIndicator size="large" color={colors.lime} />
        <Text style={[type.bodyLg, { color: colors.paper, fontFamily: fonts.bodyBold, marginTop: spacing.md }]}>
          {t("sendingChallenge")}
        </Text>
        {friend ? (
          <Text style={[type.bodySm, { color: colors.lilac, marginTop: spacing.xs }]}>
            vs {friend.displayName}
          </Text>
        ) : null}
      </View>
    );
  }

  if (!active && (step === "matchmaking" || step === "found")) return null;

  if (step === "matchmaking" && category) {
    return (
      <MatchmakingScreen
        category={category.id}
        gameLabel={category.label}
        signedIn={signedIn}
        onNeedSignIn={onNeedSignIn}
        onCancel={() => setStep("choose")}
        onMatched={handleMatched}
        onProfile={onProfile}
      />
    );
  }

  if (step === "found" && match && mode === "random") {
    return (
      <OpponentFoundScreen
        match={match}
        onClose={() => {
          capture("battle_launch_abandoned", {
            mode: "random",
            entry_point: "compete",
            match_id: match.id,
            game_id: match.gameKey,
          });
          reset();
        }}
        onReady={() => {
          if (launchError) {
            capture("battle_launch_retried", {
              mode: "random",
              entry_point: "compete",
              match_id: match.id,
              game_id: match.gameKey,
            });
          }
          void handleReadyMatch();
        }}
        onProfile={onProfile}
        launchError={launchError || undefined}
        gameReady={Boolean(launchGame && canLaunchGame(launchGame))}
      />
    );
  }

  if (step === "found" && friend && challengeGame && challengeRef && mode === "friend") {
    return (
      <OpponentFoundScreen
        duel={{
          opponent: {
            displayName: friend.displayName,
            avatarKey: friend.avatarKey,
          },
          gameTitle: challengeGame.title,
          countdownSeconds: 3,
          badgeLabel: "Challenge Ready",
        }}
        onClose={() => {
          capture("battle_launch_abandoned", {
            mode: "friend",
            entry_point: "compete",
            challenge_id: challengeRef.id,
            game_id: challengeGame.key,
          });
          reset();
        }}
        onReady={handleReadyChallenge}
        onProfile={onProfile}
      />
    );
  }

  return (
    <BattleHomeScreen
      onPlayRandom={() => {
        capture("battle_entry_clicked", {
          mode: "random",
          entry_point: "compete_home",
          is_signed_in: signedIn,
          requires_sign_in: !signedIn,
        });
        if (!signedIn) {
          onNeedSignIn();
          return;
        }
        setMode("random");
        setFriend(null);
        setStep("choose");
      }}
      onChallengeFriend={() => {
        capture("battle_entry_clicked", {
          mode: "friend",
          entry_point: "compete_home",
          is_signed_in: signedIn,
          requires_sign_in: !signedIn,
        });
        capture("friend_challenge_clicked", {
          entry_point: "compete_home",
          is_signed_in: signedIn,
        });
        if (!signedIn) {
          onNeedSignIn();
          return;
        }
        setMode("friend");
        setMatch(null);
        setStep("pickFriend");
      }}
      onFriends={openFriends}
      onHistory={() => {
        capture("battle_history_clicked", {
          entry_point: "compete_home",
          is_signed_in: signedIn,
        });
        if (!signedIn) {
          onNeedSignIn();
          return;
        }
        setStep("history");
      }}
      onProfile={onProfile}
    />
  );
}

const styles = StyleSheet.create({
  creating: {
    flex: 1,
    backgroundColor: feedSpec.screen,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: spacing.margin,
  },
});
