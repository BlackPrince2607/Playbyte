import React, { useEffect, useState } from "react";
import { LayoutChangeEvent, ScrollView, Text, View } from "react-native";
import Animated from "react-native-reanimated";
import { useLanguage } from "../../../../context/LanguageContext";
import { localizeChrome } from "../../../../i18n/chrome";
import { lineHeightFor, promptMinFontScale, promptTextStyle } from "../../../../lib/promptSize";
import { FEED_CHROME } from "../../../../lib/feedLayout";
import { fitDimension, nextQuizFitScale, quizNeedsScroll } from "../../../../lib/quizFit";
import { colors, feedSpec, spacing } from "../../../../theme/colors";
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
  const [available, setAvailable] = useState({ width: 0, height: 0 });
  const [contentHeight, setContentHeight] = useState(0);
  const [fitScale, setFitScale] = useState(1);
  const questionId = q?.id;
  const fitKey = `${questionId ?? ""}:${Math.round(available.width)}:${Math.round(available.height)}`;

  useEffect(() => {
    setFitScale(1);
  }, [fitKey]);

  useEffect(() => {
    if (!compact) return;
    setFitScale((current) => nextQuizFitScale(current, available.height, contentHeight));
  }, [compact, available.height, contentHeight, fitScale, fitKey]);

  if (!q && state.exhausted) {
    return (
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", padding: spacing.md }}>
        <Text style={[feedCard.prompt, { color: feedSpec.text, textAlign: "center", fontFamily: ui.display }]}>
          {language === "hi" ? "आज के नए पोल पूरे" : "You're caught up"}
        </Text>
        <Text style={[feedCard.lede, { color: feedSpec.muted, textAlign: "center", marginTop: 8, fontFamily: ui.body }]}>
          {language === "hi"
            ? "इस गेम के सभी सवाल पूरे हो चुके हैं। नए सवाल आने पर यह गेम फिर दिखेगा।"
            : "You've answered every question in this game. It will return when new questions are available."}
        </Text>
      </View>
    );
  }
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
  const basePrompt = promptTextStyle(prompt, { compact: Boolean(compact) && crowded, crowded });
  const baseMax = Boolean(compact) && crowded ? feedCard.promptCompactMax : feedCard.promptMax;
  const designedQuizSize = Math.max(
    feedCard.quizPromptFloor,
    Math.round(feedCard.quizPrompt.fontSize * (basePrompt.fontSize / baseMax)),
  );
  const widthLimit =
    compact && available.width > 0 && available.width < 340
      ? Math.max(feedCard.quizPromptFloor, Math.round(designedQuizSize * (available.width / 340)))
      : designedQuizSize;
  const quizSize = compact
    ? Math.max(feedCard.quizPromptFloor, Math.round(Math.min(designedQuizSize, widthLimit) * (fitScale < 1 ? Math.max(0.72, fitScale + 0.08) : 1)))
    : designedQuizSize;
  const sectionGap = compact && fitScale < 1 ? fitDimension(FEED_CHROME.cardGap, 6, fitScale) : FEED_CHROME.cardGap;
  const needsScroll = compact && quizNeedsScroll(fitScale, available.height, contentHeight);

  const onAvailableLayout = (event: LayoutChangeEvent) => {
    const { width, height } = event.nativeEvent.layout;
    setAvailable((prev) =>
      Math.abs(prev.width - width) < 1 && Math.abs(prev.height - height) < 1 ? prev : { width, height },
    );
  };
  const onContentLayout = (event: LayoutChangeEvent) => {
    const height = event.nativeEvent.layout.height;
    setContentHeight((prev) => (Math.abs(prev - height) < 1 ? prev : height));
  };
  const quizPromptStyle = compact
    ? {
        ...feedCard.quizPrompt,
        fontSize: quizSize,
        lineHeight: lineHeightFor(prompt || "M", quizSize),
        letterSpacing: basePrompt.letterSpacing === 0 ? 0 : feedCard.quizPrompt.letterSpacing,
      }
    : null;
  const body = (
    <>
      <Text
        style={[
          feedCard.prompt,
          compact && crowded ? feedCard.promptCompact : null,
          basePrompt,
          quizPromptStyle,
          { color: compact ? feedSpec.text : colors.paper, textAlign: "center", fontFamily: ui.display },
        ]}
        accessibilityRole="header"
        numberOfLines={compact ? 3 : 4}
        adjustsFontSizeToFit
        minimumFontScale={compact ? feedCard.quizPromptFloor / quizSize : promptMinFontScale(Boolean(compact))}
      >
        {prompt || " "}
      </Text>
      <Animated.View style={shake}>
        <ClueCard
          clues={q.clues}
          revealed={state.revealed}
          resolveAsset={resolveAsset}
          compact={compact}
          fitScale={compact ? fitScale : 1}
        />
      </Animated.View>
      <View style={{ width: "100%", flexShrink: 0 }} collapsable={false}>
        {q.options.map((o, i) => (
          <OptionTile
            key={`${q.id}-${o.id}-${i}`}
            index={i}
            label={o.label}
            emoji={o.emoji}
            state={tileState(o.id)}
            disabled={!canAnswer}
            compact={compact}
            fitScale={compact ? fitScale : 1}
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
    return (
      <ScrollView
        style={{ flex: 1, minHeight: 0 }}
        onLayout={onAvailableLayout}
        scrollEnabled={needsScroll}
        nestedScrollEnabled={needsScroll}
        bounces={false}
        showsVerticalScrollIndicator={needsScroll}
        contentContainerStyle={{ flexGrow: 1, justifyContent: "center" }}
      >
        <View onLayout={onContentLayout} style={{ width: "100%", gap: sectionGap }}>
          {body}
        </View>
      </ScrollView>
    );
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
