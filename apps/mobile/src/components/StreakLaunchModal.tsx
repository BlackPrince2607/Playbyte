import Ionicons from "@expo/vector-icons/Ionicons";
import { Modal, Pressable, StyleSheet, Text, View } from "react-native";
import { useLanguage } from "../context/LanguageContext";
import { fill } from "../i18n/strings";
import type { WeekCell } from "../lib/streakCalendar";
import { colors } from "../theme/colors";

type Props = {
  visible: boolean;
  kind: "continued" | "missed";
  streak: number;
  previous: number;
  week: WeekCell[];
  freezeCost: number;
  canBuyFreeze: boolean;
  busy?: boolean;
  error?: string;
  onPlay: () => void;
  onProtect?: () => void;
  onClose: () => void;
};

/** Daily launch popup: streak continued, or missed with a freeze for the next miss. */
export function StreakLaunchModal({
  visible,
  kind,
  streak,
  previous,
  week,
  freezeCost,
  canBuyFreeze,
  busy,
  error,
  onPlay,
  onProtect,
  onClose,
}: Props) {
  const { t, fonts: ui } = useLanguage();
  const missed = kind === "missed";
  const offerFreeze = missed && Boolean(onProtect);
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={styles.backdrop}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} />
        <View style={[styles.card, !missed && styles.cardLive]} accessibilityViewIsModal>
          <View style={styles.flameWrap}>
            {!missed ? <View style={styles.glow} /> : null}
            <View style={[styles.flame, missed ? styles.flameMuted : styles.flameLive]}>
              <Ionicons
                name={missed ? "flame-outline" : "flame"}
                size={missed ? 28 : 42}
                color={missed ? colors.lilac : colors.pink}
              />
            </View>
          </View>
          <Text style={[styles.title, { fontFamily: ui.display }]}>
            {missed ? t("streakMissedTitle") : t("streakContinuedTitle")}
          </Text>
          <Text style={[styles.body, { fontFamily: ui.body }]}>
            {missed ? (
              fill(t("streakMissedRepairBody"), { count: Math.max(previous, 1) })
            ) : (
              <>
                <Text style={[styles.accent, { fontFamily: ui.bodyBold }]}>
                  {fill(t("streakDayCount"), { count: Math.max(streak, 1) })}
                </Text>
                {` ${t("streakContinuedTail")}`}
              </>
            )}
          </Text>
          <View style={[styles.week, missed && styles.weekMissed]}>
            {week.map((cell) => (
              <View key={cell.key} style={styles.day}>
                <Text
                  style={[
                    styles.dayLabel,
                    { fontFamily: ui.bodyMedium },
                    cell.state === "today" && { color: missed ? colors.paper : colors.pink, fontFamily: ui.bodyBold },
                  ]}
                >
                  {cell.label}
                </Text>
                <View
                  style={[
                    styles.pip,
                    cell.state === "done" && (missed ? styles.pipDoneLime : styles.pipDone),
                    cell.state === "today" && (missed ? styles.pipTodayMissed : styles.pipToday),
                    cell.state === "missed" && styles.pipMissed,
                  ]}
                >
                  {cell.state === "done" ? (
                    <Ionicons name="checkmark" size={16} color={missed ? colors.ink : colors.paper} />
                  ) : cell.state === "missed" ? (
                    <Text style={styles.missMark}>×</Text>
                  ) : cell.state === "today" && !missed ? (
                    <Ionicons name="flame" size={15} color={colors.pink} />
                  ) : cell.state === "today" ? (
                    <View style={styles.todayDot} />
                  ) : null}
                </View>
              </View>
            ))}
          </View>
          {offerFreeze ? (
            <Pressable
              onPress={onProtect}
              disabled={busy}
              accessibilityRole="button"
              style={({ pressed }) => [styles.primaryPink, (pressed || busy) && { opacity: 0.88 }]}
            >
              <Text style={[styles.primaryLabel, { fontFamily: ui.bodyBold }]}>
                {fill(t("streakRepairCoins"), { count: freezeCost })}
              </Text>
            </Pressable>
          ) : (
            <Pressable
              onPress={onPlay}
              accessibilityRole="button"
              style={({ pressed }) => [styles.primaryPink, pressed && { opacity: 0.88 }]}
            >
              <Text style={[styles.primaryLabel, { fontFamily: ui.bodyBold }]}>{t("streakPlayToday")}</Text>
            </Pressable>
          )}
          {error ? <Text style={[styles.error, { fontFamily: ui.body }]}>{error}</Text> : null}
          <Pressable onPress={missed ? onPlay : onClose} accessibilityRole="button" style={styles.dismiss}>
            <Text style={[styles.dismissLabel, { fontFamily: ui.body }]}>
              {missed ? t("streakStartFreshZero") : t("streakDismiss")}
            </Text>
          </Pressable>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: "rgba(21,14,43,0.78)",
    justifyContent: "center",
    paddingHorizontal: 20,
  },
  card: {
    backgroundColor: colors.cardAlt,
    borderRadius: 24,
    borderWidth: 1,
    borderColor: colors.line,
    padding: 24,
    alignItems: "center",
  },
  cardLive: { backgroundColor: colors.card, borderColor: "rgba(198,255,61,0.30)" },
  flameWrap: { alignItems: "center", justifyContent: "center", marginBottom: 18 },
  glow: {
    position: "absolute",
    width: 104,
    height: 104,
    borderRadius: 52,
    backgroundColor: "rgba(255,77,141,0.28)",
  },
  flame: {
    width: 80,
    height: 80,
    borderRadius: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  flameLive: {
    backgroundColor: colors.cardAlt,
    borderWidth: 2,
    borderColor: colors.pink,
    shadowColor: colors.pink,
    shadowOpacity: 0.45,
    shadowRadius: 16,
    elevation: 8,
  },
  flameMuted: {
    width: 64,
    height: 64,
    borderRadius: 32,
    backgroundColor: colors.ink,
    borderWidth: 1,
    borderColor: colors.line,
  },
  title: { color: colors.paper, fontSize: 30, lineHeight: 34, fontWeight: "700", textAlign: "center", marginBottom: 8 },
  body: { color: "#e1bec5", fontSize: 14, lineHeight: 21, textAlign: "center", marginBottom: 20, maxWidth: 280 },
  accent: { color: colors.pink, fontWeight: "700" },
  week: {
    width: "100%",
    backgroundColor: colors.cardAlt,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 16,
    paddingVertical: 10,
    paddingHorizontal: 8,
    flexDirection: "row",
    justifyContent: "space-between",
    marginBottom: 24,
  },
  weekMissed: { backgroundColor: "rgba(21,14,43,0.6)" },
  day: { flex: 1, alignItems: "center", gap: 6 },
  dayLabel: { color: "#e1bec5", fontSize: 10, lineHeight: 12 },
  pip: {
    width: 30,
    height: 30,
    borderRadius: 15,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "transparent",
  },
  pipDone: { backgroundColor: colors.pink },
  pipDoneLime: { backgroundColor: "#bdf532" },
  pipToday: { backgroundColor: "rgba(255,77,141,0.20)", borderWidth: 2, borderColor: colors.pink },
  pipTodayMissed: { backgroundColor: colors.cardAlt, borderWidth: 2, borderColor: colors.pink },
  pipMissed: { backgroundColor: colors.card, borderWidth: 1, borderColor: colors.line },
  missMark: { color: colors.lilac, fontSize: 16, fontWeight: "700" },
  todayDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: colors.pink },
  primaryPink: {
    width: "100%",
    backgroundColor: colors.pink,
    borderRadius: 999,
    paddingVertical: 14,
    alignItems: "center",
    marginBottom: 12,
  },
  primaryLabel: { color: colors.paper, fontSize: 16, fontWeight: "700" },
  dismiss: { paddingVertical: 6, paddingHorizontal: 12 },
  dismissLabel: { color: colors.lilac, fontSize: 14 },
  error: { color: colors.pinkSoft, fontSize: 13, textAlign: "center", marginBottom: 8 },
});
