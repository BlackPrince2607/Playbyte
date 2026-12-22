import { StyleSheet, Text, View } from "react-native";
import { FeedPlayModal } from "../../components/FeedPlayModal";
import { useLanguage } from "../../context/LanguageContext";
import { feedRulesBullets } from "../../lib/feedHelp";
import { colors } from "../../theme/colors";

type Props = {
  title: string;
  blurb: string;
  extra?: string;
  visible?: boolean;
  onDone: () => void;
};

/** How to Play popup matching the redesigned quiz Rules sheet. */
export function GameBlurbHowTo({ title, blurb, extra, visible = true, onDone }: Props) {
  const { t, fonts: ui } = useLanguage();
  const bullets = feedRulesBullets(blurb, t("playInstructionsTip"), extra);
  return (
    <FeedPlayModal
      visible={visible}
      title={t("howToPlay")}
      icon={<Text style={styles.q}>?</Text>}
      primaryLabel={t("gotIt")}
      onPrimary={onDone}
      onClose={onDone}
    >
      <View style={styles.list}>
        {title ? (
          <Text style={[styles.kicker, { fontFamily: ui.bodyBold }]} numberOfLines={1}>
            {title}
          </Text>
        ) : null}
        {bullets.map((line) => (
          <View key={line} style={styles.row}>
            <View style={styles.dot} />
            <Text style={[styles.line, { fontFamily: ui.body }]}>{line}</Text>
          </View>
        ))}
      </View>
    </FeedPlayModal>
  );
}

const styles = StyleSheet.create({
  q: { color: colors.pink, fontSize: 24, fontWeight: "700", lineHeight: 28 },
  list: {
    width: "100%",
    backgroundColor: "#342059",
    borderRadius: 12,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.08)",
    padding: 16,
    gap: 12,
  },
  kicker: { color: colors.lilac, fontSize: 11, letterSpacing: 0.6, textTransform: "uppercase" },
  row: { flexDirection: "row", alignItems: "flex-start", gap: 10 },
  dot: { width: 6, height: 6, borderRadius: 3, backgroundColor: colors.pink, marginTop: 7 },
  line: { flex: 1, color: "rgba(255,255,255,0.80)", fontSize: 14, lineHeight: 20 },
});
