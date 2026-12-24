import { useEffect, useRef, useState } from "react";
import type { FeedGame } from "../../api";
import { capture, trackScreen } from "../../lib/analytics";
import {
  pickDailyGameKeyForCategory,
  resolveDailyEntry,
} from "../../lib/dailyCategoryPick";
import { visibleCategories } from "../../lib/categoryAvailability";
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
  active: boolean;
  signedIn: boolean;
  onSignIn: () => void;
  onProfile?: () => void;
  onPlayDaily: (game: FeedGame) => void;
  refreshNonce?: number;
  focusRequest?: DailyFocusRequest | null;
};

function categoryForGame(gameKey: string, categoryId?: string): BattleCategory {
  const daily = visibleCategories(DAILY_CATEGORIES);
  const battle = visibleCategories(BATTLE_CATEGORIES);
  if (categoryId) {
    const byId = daily.find((c) => c.id === categoryId) ??
      battle.find((c) => c.id === categoryId);
    if (byId) return byId;
  }
  const hit =
    daily.find((c) => c.gameKeys.includes(gameKey)) ??
    battle.find((c) => c.id !== "mixed" && c.gameKeys.includes(gameKey));
  return hit ?? daily[0] ?? DAILY_CATEGORIES[0]!;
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
  active,
  signedIn,
  onSignIn,
  onProfile,
  onPlayDaily,
  refreshNonce = 0,
  focusRequest = null,
}: Props) {
  const [step, setStep] = useState<Step>({ name: "home" });
  const categoryLaunch = useRef<AbortController | null>(null);

  useEffect(() => () => {
    categoryLaunch.current?.abort();
    categoryLaunch.current = null;
  }, [active, step]);

  useEffect(() => {
    if (active) trackScreen(dailyScreenName(step));
  }, [active, step]);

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

  const selectCategory = async (
    category: BattleCategory,
    from: "home" | "categories",
    parentSignal?: AbortSignal,
  ) => {
    if (!active || categoryLaunch.current) return;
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

    const launch = new AbortController();
    categoryLaunch.current = launch;
    try {
      const entry = await resolveDailyEntry(gameKey);
      if (launch.signal.aborted || parentSignal?.aborted) return;
      if (entry.kind === "board") {
        capture("daily_category_resolved", {
          category_id: category.id,
          game_id: gameKey,
          destination: "board",
          reason: entry.reason,
          entry_point: entryPoint,
        });
        openBoard(category, gameKey, category.label, from);
        return;
      }
      capture("daily_category_resolved", {
        category_id: category.id,
        game_id: entry.game.key,
        destination: "play",
        reason: "unplayed",
        entry_point: entryPoint,
      });
      onPlayDaily(entry.game);
    } finally {
      if (categoryLaunch.current === launch) categoryLaunch.current = null;
    }
  };

  if (step.name === "board") {
    return (
      <DailyGameBoardScreen
        key={step.gameKey}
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
        nextChallengeTitle={(() => {
          const daily = visibleCategories(DAILY_CATEGORIES);
          const idx = daily.findIndex((c) => c.id === step.category.id);
          return daily[(Math.max(idx, 0) + 1) % Math.max(daily.length, 1)]?.label ?? step.category.label;
        })()}
        onPlayNext={(signal) => {
          const daily = visibleCategories(DAILY_CATEGORIES);
          const idx = daily.findIndex((c) => c.id === step.category.id);
          const next = daily[(Math.max(idx, 0) + 1) % Math.max(daily.length, 1)] ?? step.category;
          return selectCategory(next, step.from, signal);
        }}
        refreshNonce={refreshNonce}
      />
    );
  }

  if (step.name === "categories") {
    return (
      <DailyCategoriesScreen
        active={active}
        onBack={() => setStep({ name: "home" })}
        onPlay={(game) => {
          capture("daily_play_clicked", {
            game_id: game.key,
            entry_point: "daily_categories",
          });
          onPlayDaily(game);
        }}
        onOpenLeaderboard={(category, gameKey, reason) => {
          capture("daily_category_selected", {
            category_id: category.id,
            game_id: gameKey,
            entry_point: "daily_categories",
          });
          capture("daily_category_resolved", {
            category_id: category.id,
            game_id: gameKey,
            destination: "board",
            reason,
            entry_point: "daily_categories",
          });
          openBoard(category, gameKey, category.label, "categories");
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
