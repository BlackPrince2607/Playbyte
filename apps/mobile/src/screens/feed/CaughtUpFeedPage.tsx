import { StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useLanguage } from "../../context/LanguageContext";
import { FEED_CHROME, feedContentTop } from "../../lib/feedLayout";
import { colors, feedSpec } from "../../theme/colors";
import { feedCard } from "../../theme/typography";

type Props = { height: number };

export function CaughtUpFeedPage({ height }: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts } = useLanguage();
  return (
    <View style={[styles.page, { height, paddingTop: feedContentTop(insets.top) }]}>
      <View style={styles.card}>
        <View style={styles.tick} accessibilityRole="image" accessibilityLabel={t("caughtUpTitle")}>
          <Text style={styles.tickMark}>✓</Text>
        </View>
        <Text style={[feedCard.prompt, styles.title, { fontFamily: fonts.display }]}>{t("caughtUpTitle")}</Text>
        <Text style={[feedCard.lede, styles.body, { fontFamily: fonts.body }]}>{t("caughtUpBody")}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  page: {
    flex: 1,
    backgroundColor: feedSpec.screen,
    paddingHorizontal: FEED_CHROME.pagePadH,
    paddingBottom: FEED_CHROME.pagePadBottom,
    justifyContent: "center",
  },
  card: {
    backgroundColor: feedSpec.card,
    borderRadius: FEED_CHROME.cardRadius,
    paddingVertical: 36,
    paddingHorizontal: FEED_CHROME.cardPadH,
    alignItems: "center",
    borderWidth: 1,
    borderColor: colors.line,
  },
  tick: {
    width: 64,
    height: 64,
    borderRadius: 32,
    backgroundColor: colors.lime,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: 18,
  },
  tickMark: {
    color: colors.ink,
    fontSize: 32,
    fontWeight: "800",
    lineHeight: 36,
  },
  title: { color: colors.paper, textAlign: "center", marginBottom: 10 },
  body: { color: colors.lilac, textAlign: "center" },
});
