import Ionicons from "@expo/vector-icons/Ionicons";
import { useState } from "react";
import { Modal, Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useLanguage } from "../context/LanguageContext";
import { colors } from "../theme/colors";

type Props = {
  visible: boolean;
  busy?: boolean;
  onClose: () => void;
  onPledge: (days: 7 | 21) => void;
};

/** First-time streak pledge from the Stitch pop-up. */
export function StreakPledgeModal({ visible, busy, onClose, onPledge }: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();
  const [days, setDays] = useState<7 | 21>(7);
  const [pledged, setPledged] = useState(true);

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={[styles.backdrop, { paddingBottom: insets.bottom + 16, paddingTop: insets.top + 16 }]}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} />
        <View style={styles.card} accessibilityViewIsModal>
          <View style={styles.head}>
            <Text style={[styles.title, { fontFamily: ui.display }]}>
              {t("streakPledgeTitleBefore")}
              {"\n"}
              <Text style={{ color: colors.pink }}>{t("streakPledgeTitleAccent")}</Text>
            </Text>
            <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel={t("keepPlaying")} hitSlop={8}>
              <Ionicons name="close" size={20} color={colors.lilac} />
            </Pressable>
          </View>
          <Text style={[styles.body, { fontFamily: ui.body }]}>{t("streakPledgeBody")}</Text>
          <ChallengeCard
            days={7}
            badge={t("streakPledgeStarter")}
            selected={days === 7}
            onPress={() => setDays(7)}
            font={ui.display}
          />
          <ChallengeCard days={21} selected={days === 21} onPress={() => setDays(21)} font={ui.display} />
          <Pressable
            onPress={() => setPledged((v) => !v)}
            accessibilityRole="checkbox"
            accessibilityState={{ checked: pledged }}
            style={styles.pledgeRow}
          >
            <View style={[styles.check, pledged && styles.checkOn]}>
              {pledged ? <Ionicons name="checkmark" size={14} color="#263500" /> : null}
            </View>
            <Text style={[styles.pledgeCopy, { fontFamily: ui.bodyMedium }]}>{t("streakPledgeLine")}</Text>
          </Pressable>
          <Pressable
            onPress={() => onPledge(days)}
            disabled={!pledged || busy}
            accessibilityRole="button"
            style={({ pressed }) => [styles.cta, (!pledged || busy || pressed) && { opacity: 0.85 }]}
          >
            <Text style={[styles.ctaLabel, { fontFamily: ui.display }]}>{t("streakPledgeCta")}</Text>
          </Pressable>
        </View>
      </View>
    </Modal>
  );
}

function ChallengeCard({
  days,
  badge,
  selected,
  onPress,
  font,
}: {
  days: 7 | 21;
  badge?: string;
  selected: boolean;
  onPress: () => void;
  font: string;
}) {
  const { t } = useLanguage();
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityState={{ selected }}
      style={[styles.challenge, selected && styles.challengeOn]}
    >
      <View style={styles.challengeLeft}>
        <Text style={[styles.challengeDays, { fontFamily: font }]}>{t("streakPledgeDays").replace("{count}", String(days))}</Text>
        {badge ? (
          <View style={styles.badge}>
            <Text style={styles.badgeText}>{badge}</Text>
          </View>
        ) : null}
      </View>
      <View style={[styles.radio, selected && styles.radioOn]}>
        {selected ? <Ionicons name="checkmark" size={14} color={colors.paper} /> : null}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: "rgba(26,15,46,0.72)",
    justifyContent: "flex-end",
    paddingHorizontal: 16,
  },
  card: {
    backgroundColor: "#24153d",
    borderRadius: 24,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.10)",
    padding: 24,
    gap: 14,
  },
  head: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between", gap: 12 },
  title: { flex: 1, color: colors.paper, fontSize: 30, lineHeight: 34, fontWeight: "700" },
  body: { color: "#e1bec5", fontSize: 14, lineHeight: 21 },
  challenge: {
    borderRadius: 16,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.10)",
    backgroundColor: "rgba(26,15,46,0.60)",
    paddingHorizontal: 16,
    paddingVertical: 14,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  challengeOn: {
    borderWidth: 2,
    borderColor: colors.pink,
    backgroundColor: "#2a1829",
  },
  challengeLeft: { flexDirection: "row", alignItems: "center", gap: 10 },
  challengeDays: { color: colors.paper, fontSize: 18, fontWeight: "700" },
  badge: { backgroundColor: "#bdf532", borderRadius: 999, paddingHorizontal: 10, paddingVertical: 2 },
  badgeText: { color: "#263500", fontSize: 11, fontWeight: "700" },
  radio: {
    width: 24,
    height: 24,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.20)",
    alignItems: "center",
    justifyContent: "center",
  },
  radioOn: { backgroundColor: colors.pink, borderColor: colors.pink },
  pledgeRow: { flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 4 },
  check: {
    width: 20,
    height: 20,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.25)",
    alignItems: "center",
    justifyContent: "center",
  },
  checkOn: { backgroundColor: "#bdf532", borderColor: "#bdf532" },
  pledgeCopy: { color: "rgba(245,240,255,0.9)", fontSize: 14, flex: 1 },
  cta: {
    backgroundColor: colors.pink,
    borderRadius: 16,
    paddingVertical: 16,
    alignItems: "center",
  },
  ctaLabel: { color: colors.paper, fontSize: 16, fontWeight: "700" },
});
