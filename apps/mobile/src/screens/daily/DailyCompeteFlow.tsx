import { useState } from "react";
import type { FeedGame } from "../../api";
import type { BattleCategory } from "../battle/categories";
import { DailyCategoriesScreen } from "./DailyCategoriesScreen";
import { DailyCategoryScreen } from "./DailyCategoryScreen";
import { DailyCompeteScreen } from "./DailyCompeteScreen";
import { DailyGameBoardScreen } from "./DailyGameBoardScreen";

type Step =
  | { name: "home" }
  | { name: "categories" }
  | { name: "category"; category: BattleCategory; from: "home" | "categories" }
  | {
      name: "board";
      category: BattleCategory;
      gameKey: string;
      gameTitle: string;
      from: "home" | "categories";
    };

type Props = {
  signedIn: boolean;
  onSignIn: () => void;
  onProfile?: () => void;
  onPlayDaily: (game: FeedGame) => void;
  refreshNonce?: number;
};

export function DailyCompeteFlow({
  signedIn,
  onSignIn,
  onProfile,
  onPlayDaily,
  refreshNonce = 0,
}: Props) {
  const [step, setStep] = useState<Step>({ name: "home" });

  if (step.name === "board") {
    return (
      <DailyGameBoardScreen
        gameKey={step.gameKey}
        gameTitle={step.gameTitle}
        category={step.category}
        signedIn={signedIn}
        onSignIn={onSignIn}
        onBack={() =>
          setStep({ name: "category", category: step.category, from: step.from })
        }
        onBackHome={() => setStep({ name: "home" })}
        onProfile={onProfile}
        onPlay={onPlayDaily}
        refreshNonce={refreshNonce}
      />
    );
  }

  if (step.name === "category") {
    return (
      <DailyCategoryScreen
        category={step.category}
        signedIn={signedIn}
        onSignIn={onSignIn}
        onBack={() =>
          setStep(step.from === "home" ? { name: "home" } : { name: "categories" })
        }
        onProfile={onProfile}
        onOpenGame={(gameKey, gameTitle) =>
          setStep({
            name: "board",
            category: step.category,
            gameKey,
            gameTitle,
            from: step.from,
          })
        }
        refreshNonce={refreshNonce}
      />
    );
  }

  if (step.name === "categories") {
    return (
      <DailyCategoriesScreen
        onBack={() => setStep({ name: "home" })}
        onOpenCategory={(category) =>
          setStep({ name: "category", category, from: "categories" })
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
      onOpenCategory={(category) => setStep({ name: "category", category, from: "home" })}
      refreshNonce={refreshNonce}
    />
  );
}
