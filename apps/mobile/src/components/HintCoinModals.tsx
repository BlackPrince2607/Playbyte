import Ionicons from "@expo/vector-icons/Ionicons";
import { StyleSheet, Text, View } from "react-native";
import { FeedPlayModal } from "./FeedPlayModal";
import { useLanguage } from "../context/LanguageContext";
import { localizeChrome } from "../i18n/chrome";
import { fill } from "../i18n/strings";
import type { Hint } from "../game/core/types";
import { hintCoinCost } from "../lib/economy";
import { feedHintChipLabel } from "../lib/feedHelp";
import { colors } from "../theme/colors";

export function HintConfirmModal({
  hint,
  engine,
  busy,
  onCancel,
  onConfirm,
}: {
  hint: Hint | null;
  engine: string;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const { t } = useLanguage();
  if (!hint) return null;
  const fifty = hint.id === "fifty";
  const cost = hintCoinCost(engine, hint.id);
  return (
    <FeedPlayModal
      visible
      title={fifty ? t("useFiftyTitle") : t("useHintTitle")}
      body={fill(fifty ? t("useFiftyBody") : t("useHintBody"), { cost: cost ?? 0 })}
      icon={<Text style={{ fontSize: 26 }}>{fifty ? "✂️" : "💡"}</Text>}
      primaryLabel={fill(fifty ? t("useFiftyCta") : t("useHintCta"), { cost: cost ?? 0 })}
      secondaryLabel={t("cancel")}
      busy={busy}
      onPrimary={onConfirm}
      onSecondary={onCancel}
      onClose={onCancel}
    />
  );
}

export function HintCoinsModal({
  error,
  balance,
  onCancel,
  onEarn,
}: {
  error: { hint: Hint; cost: number } | null;
  balance: number;
  onCancel: () => void;
  onEarn: () => void;
}) {
  const { t, language, fonts: ui } = useLanguage();
  if (!error) return null;
  const name =
    error.hint.id === "fifty" ? "50/50" : localizeChrome(feedHintChipLabel(error.hint.id, error.hint.label), language);
  return (
    <FeedPlayModal
      visible
      title={t("hintNeedCoinsTitle")}
      body={fill(t("hintNeedCoinsBody"), { cost: error.cost, hint: name })}
      icon={<Ionicons name="warning-outline" size={28} color={colors.pink} />}
      primaryLabel={t("earnMoreCoins")}
      secondaryLabel={t("cancel")}
      onPrimary={onEarn}
      onSecondary={onCancel}
      onClose={onCancel}
    >
      <View style={styles.coinRow}>
        <Text style={[styles.coinMeta, { fontFamily: ui.bodyBold }]}>{fill(t("hintBalance"), { count: balance })}</Text>
        <View style={styles.coinDivider} />
        <Text style={[styles.coinMeta, { fontFamily: ui.bodyBold }]}>{fill(t("hintRequired"), { count: error.cost })}</Text>
      </View>
    </FeedPlayModal>
  );
}

const styles = StyleSheet.create({
  coinRow: {
    width: "100%",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    backgroundColor: "#342059",
    borderRadius: 12,
    borderWidth: 1,
    borderColor: "rgba(255,77,141,0.30)",
    paddingHorizontal: 14,
    paddingVertical: 10,
  },
  coinMeta: { color: "rgba(255,255,255,0.80)", fontSize: 12 },
  coinDivider: { width: 1, height: 14, backgroundColor: "rgba(255,255,255,0.15)" },
});
