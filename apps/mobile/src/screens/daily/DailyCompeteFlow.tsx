import { useEffect, useState } from "react";
import { api, type DailyLeaderboardSummary, type FeedGame } from "../../api";
import { capture, trackScreen } from "../../lib/analytics";
import {
  pickDailyGameKeyForCategory,
  resolveDailyCategoryGame,
} from "../../lib/dailyCategoryPick";
import { DAILY_CATEGORIES, BATTLE_CATEGORIES, type BattleCategory } from "../battle/categories";
import { DailyCategoriesScreen } from "./DailyCategoriesScreen";
import { DailyCompeteScreen } from "./DailyCompeteScreen";
import { DailyGameBoardScreen } from "./DailyGameBoardScreen";

type Step =
  | { name: "home" }
  | { name: "categories" }
  | {
      name: "board";
      category: BattleCategory;
      gameKey: string;
      gameTitle: string;
      from: "home" | "categories";
    };

export type DailyFocusRequest =
  | { kind: "home"; nonce: number }
  | {
      kind: "board";
      nonce: number;
      gameKey: string;
      gameTitle: string;
      categoryId?: string;
    };

type Props = {
  signedIn: boolean;
  onSignIn: () => void;
  onProfile?: () => void;
  onPlayDaily: (game: FeedGame) => void;
  refreshNonce?: number;
  focusRequest?: DailyFocusRequest | null;
};

function categoryForGame(gameKey: string, categoryId?: string): BattleCategory {
  if (categoryId) {
    const byId = DAILY_CATEGORIES.find((c) => c.id === categoryId) ??
      BATTLE_CATEGORIES.find((c) => c.id === categoryId);
    if (byId) return byId;
  }
  const hit =
    DAILY_CATEGORIES.find((c) => c.gameKeys.includes(gameKey)) ??
    BATTLE_CATEGORIES.find((c) => c.id !== "mixed" && c.gameKeys.includes(gameKey));
  return hit ?? DAILY_CATEGORIES[0]!;
}

function dailyScreenName(step: Step): string {
  switch (step.name) {
    case "home":
      return "daily_home";
    case "categories":
      return "daily_categories";
    case "board":
      return "daily_game_board";
  }
}

export function DailyCompeteFlow({
  signedIn,
  onSignIn,
  onProfile,
  onPlayDaily,
  refreshNonce = 0,
  focusRequest = null,
}: Props) {
  const [step, setStep] = useState<Step>({ name: "home" });
  const [homeLaunching, setHomeLaunching] = useState(false);

  useEffect(() => {
    trackScreen(dailyScreenName(step));
  }, [step]);

  useEffect(() => {
    if (!focusRequest) return;
    if (focusRequest.kind === "home") {
      setStep({ name: "home" });
      return;
    }
    const category = categoryForGame(focusRequest.gameKey, focusRequest.categoryId);
    setStep({
      name: "board",
      category,
      gameKey: focusRequest.gameKey,
      gameTitle: focusRequest.gameTitle,
      from: "home",
    });
  }, [focusRequest]);

  const openBoard = (
    category: BattleCategory,
    gameKey: string,
    gameTitle: string,
    from: "home" | "categories",
  ) => {
    setStep({ name: "board", category, gameKey, gameTitle, from });
  };

  const selectCategory = async (category: BattleCategory, from: "home" | "categories") => {
    if (homeLaunching) return;
    const entryPoint = from === "home" ? "daily_home" : "daily_categories";
    const gameKey = pickDailyGameKeyForCategory(category);
    capture("daily_category_selected", {
      category_id: category.id,
      game_id: gameKey ?? null,
      entry_point: entryPoint,
    });
    if (!gameKey) {
      capture("daily_category_resolved", {
        category_id: category.id,
        destination: "board",
        reason: "game_unavailable",
        entry_point: entryPoint,
      });
      return;
    }

    setHomeLaunching(true);
    try {
      let played = false;
      try {
        const summary = await api<DailyLeaderboardSummary>(
          `/v1/leaderboards/daily?games=${encodeURIComponent(gameKey)}`,
        );
        const st = summary.games?.[gameKey];
        played = Boolean(st?.played || st?.locked);
      } catch {
        /* treat as unplayed and try launch */
      }

      if (played) {
        capture("daily_category_resolved", {
          category_id: category.id,
          game_id: gameKey,
          destination: "board",
          reason: "already_played",
          entry_point: entryPoint,
        });
        openBoard(category, gameKey, category.label, from);
        return;
      }

      const game = await resolveDailyCategoryGame(category);
      if (!game) {
        capture("daily_category_resolved", {
          category_id: category.id,
          game_id: gameKey,
          destination: "board",
          reason: "game_unavailable",
          entry_point: entryPoint,
        });
        capture("daily_launch_failed", {
          category_id: category.id,
          game_id: gameKey,
          reason: "game_unavailable",
          entry_point: entryPoint,
        });
        openBoard(category, gameKey, category.label, from);
        return;
      }
      capture("daily_category_resolved", {
        category_id: category.id,
        game_id: game.key,
        destination: "play",
        reason: "unplayed",
        entry_point: entryPoint,
      });
      onPlayDaily(game);
    } finally {
      setHomeLaunching(false);
    }
  };

  if (step.name === "board") {
    return (
      <DailyGameBoardScreen
        gameKey={step.gameKey}
        gameTitle={step.gameTitle}
        category={step.category}
        signedIn={signedIn}
        onSignIn={onSignIn}
        onBack={() => {
          capture("result_action_clicked", {
            action: "back",
            source: "daily",
            destination: step.from === "home" ? "daily_home" : "daily_categories",
            game_id: step.gameKey,
            category_id: step.category.id,
          });
          setStep(step.from === "home" ? { name: "home" } : { name: "categories" });
        }}
        onBackHome={() => {
          capture("result_action_clicked", {
            action: "back_home",
            source: "daily",
            destination: "daily_home",
            game_id: step.gameKey,
            category_id: step.category.id,
          });
          setStep({ name: "home" });
        }}
        onProfile={onProfile}
        onPlay={(game) => {
          capture("daily_play_clicked", {
            category_id: step.category.id,
            game_id: game.key,
            entry_point: "daily_board",
          });
          onPlayDaily(game);
        }}
        nextChallengeTitle={
          DAILY_CATEGORIES[
            (Math.max(DAILY_CATEGORIES.findIndex((c) => c.id === step.category.id), 0) + 1) %
              DAILY_CATEGORIES.length
          ]!.label
        }
        onPlayNext={() => {
          const idx = DAILY_CATEGORIES.findIndex((c) => c.id === step.category.id);
          const next = DAILY_CATEGORIES[(Math.max(idx, 0) + 1) % DAILY_CATEGORIES.length]!;
          void selectCategory(next, step.from);
        }}
        refreshNonce={refreshNonce}
      />
    );
  }

  if (step.name === "categories") {
    return (
      <DailyCategoriesScreen
        onBack={() => setStep({ name: "home" })}
        onPlay={(game) => {
          capture("daily_play_clicked", {
            game_id: game.key,
            entry_point: "daily_categories",
          });
          onPlayDaily(game);
        }}
        onOpenLeaderboard={(category, gameKey, gameTitle) => {
          capture("daily_category_selected", {
            category_id: category.id,
            game_id: gameKey,
            entry_point: "daily_categories",
          });
          capture("daily_category_resolved", {
            category_id: category.id,
            game_id: gameKey,
            destination: "board",
            reason: "already_played",
            entry_point: "daily_categories",
          });
          openBoard(category, gameKey, gameTitle, "categories");
        }}
        refreshNonce={refreshNonce}
      />
    );
  }

  return (
    <DailyCompeteScreen
      signedIn={signedIn}
      onSignIn={onSignIn}
      onProfile={onProfile}
      onEnterArena={() => {
        capture("daily_arena_entered", {
          entry_point: "daily_home",
          is_signed_in: signedIn,
        });
        setStep({ name: "categories" });
      }}
      onOpenCategory={(category) => void selectCategory(category, "home")}
      refreshNonce={refreshNonce}
    />
  );
}
