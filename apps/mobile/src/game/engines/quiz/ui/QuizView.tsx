import React from "react";
import { ScrollView, Text, View } from "react-native";
import Animated from "react-native-reanimated";
import { useLanguage } from "../../../../context/LanguageContext";
import { localizeChrome } from "../../../../i18n/chrome";
import { promptMinFontScale, promptTextStyle } from "../../../../lib/promptSize";
import { colors, spacing } from "../../../../theme/colors";
import { feedCard, type } from "../../../../theme/typography";
import { ClueCard, HintBar, OptionTile, TileState } from "../../../ui/kit";
import { useShake } from "../../../ui/motion";
import type { EngineViewProps } from "../../../ui/types";
import type { QuizAction, QuizState } from "../logic/types";

/** Shared view for the multiple-choice engine family (Guess, Emoji Guess, Odd One Out, Fact/Fake). */
export function QuizView({
  state,
  dispatch,
  requestHint,
  snapshot,
  resolveAsset,
  allowReadyAnswer,
  hideHints,
  compact,
}: EngineViewProps<QuizState, QuizAction>) {
  const { language, fonts: ui } = useLanguage();
  const q = state.q;
  const wrongSeq = snapshot.lastOutcome && !snapshot.lastOutcome.correct ? snapshot.lastOutcome.seq : 0;
  const shake = useShake(wrongSeq);
  if (!q) return null;
  const answered = state.answer;
  const canAnswer =
    !answered && (snapshot.status === "playing" || (allowReadyAnswer && snapshot.status === "ready"));

  const tileState = (id: string): TileState => {
    if (state.eliminated.includes(id)) return "eliminated";
    if (!answered) return "idle";
    if (id === q.answerId) return "correct";
    if (id === answered.optionId) return "wrong";
    return "dim";
  };

  const prompt = localizeChrome(q.prompt, language);
  const crowded = q.options.length > 3 || q.clues.length > 1;
  const body = (
    <>
      <Text
        style={[
          feedCard.prompt,
          compact && feedCard.promptCompact,
          promptTextStyle(prompt, { compact: Boolean(compact), crowded }),
          { color: colors.paper, textAlign: "center", fontFamily: ui.display },
        ]}
        accessibilityRole="header"
        numberOfLines={compact ? 3 : 4}
        adjustsFontSizeToFit
        minimumFontScale={promptMinFontScale(Boolean(compact))}
      >
        {prompt || " "}
      </Text>
      <Animated.View style={shake}>
        <ClueCard clues={q.clues} revealed={state.revealed} resolveAsset={resolveAsset} compact={compact} />
      </Animated.View>
      <View>
        {q.options.map((o, i) => (
          <OptionTile
            key={`${q.id}-${o.id}`}
            index={i}
            label={o.label}
            emoji={o.emoji}
            state={tileState(o.id)}
            disabled={!canAnswer}
            compact={compact}
            onPress={() => dispatch({ type: "answer", optionId: o.id })}
          />
        ))}
      </View>
      {hideHints ? null : <HintBar hints={snapshot.hints} onHint={requestHint} />}
      {answered && answered.optionId === null ? (
        <Text style={[type.bodySm, { color: colors.pink, textAlign: "center" }]}>
          {localizeChrome("Time's up!", language)}
        </Text>
      ) : null}
      {answered && q.explanation ? (
        <Text style={[type.bodySm, { color: colors.paper, textAlign: "center" }]}>{q.explanation}</Text>
      ) : null}
    </>
  );

  if (compact) {
    return <View style={{ flex: 1, minHeight: 0, gap: spacing.sm, justifyContent: "center" }}>{body}</View>;
  }

  return (
    <ScrollView
      contentContainerStyle={{
        paddingHorizontal: spacing.margin,
        paddingBottom: spacing.lg,
        gap: spacing.md,
      }}
      bounces={false}
      nestedScrollEnabled
    >
      {body}
    </ScrollView>
  );
}
