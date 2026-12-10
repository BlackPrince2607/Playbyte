import { useEffect, useState } from "react";
import { api, type DailyLeaderboardSummary, type FeedGame } from "../../api";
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
    const gameKey = pickDailyGameKeyForCategory(category);
    if (!gameKey) return;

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
        openBoard(category, gameKey, category.label, from);
        return;
      }

      const game = await resolveDailyCategoryGame(category);
      if (!game) {
        openBoard(category, gameKey, category.label, from);
        return;
      }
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
        onBack={() =>
          setStep(step.from === "home" ? { name: "home" } : { name: "categories" })
        }
        onBackHome={() => setStep({ name: "home" })}
        onProfile={onProfile}
        onPlay={onPlayDaily}
        refreshNonce={refreshNonce}
      />
    );
  }

  if (step.name === "categories") {
    return (
      <DailyCategoriesScreen
        onBack={() => setStep({ name: "home" })}
        onPlay={(game) => onPlayDaily(game)}
        onOpenLeaderboard={(category, gameKey, gameTitle) =>
          openBoard(category, gameKey, gameTitle, "categories")
        }
        refreshNonce={refreshNonce}
      />
    );
  }

  return (
    <DailyCompeteScreen
      signedIn={signedIn}
      onSignIn={onSignIn}
      onProfile={onProfile}
      onEnterArena={() => setStep({ name: "categories" })}
      onOpenCategory={(category) => void selectCategory(category, "home")}
      refreshNonce={refreshNonce}
    />
  );
}
