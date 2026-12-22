import { useEffect, useRef, useState } from "react";
import Ionicons from "@expo/vector-icons/Ionicons";
import { LinearGradient } from "expo-linear-gradient";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { isApiError } from "../../api";
import { BottomSheetShell } from "../../components/BottomSheetShell";
import { CoinIcon } from "../../components/CoinIcon";
import { Image } from "react-native";
import { useAuth } from "../../context/AuthContext";
import { useApp } from "../../context/AppContext";
import { useLanguage } from "../../context/LanguageContext";
import { fill } from "../../i18n/strings";
import { capture } from "../../lib/analytics";
import { localDateString } from "../../lib/dailyStreak";
import {
  countWeekDone,
  getRepairedDays,
  getStreakDays,
  markStreakRepaired,
  readStreakLaunchState,
  streakMonthCells,
  type MonthCell,
} from "../../lib/streakCalendar";
import { repairStreak } from "../../lib/walletApi";
import { colors, feedSpec, spacing } from "../../theme/colors";

type Props = {
  onBack: () => void;
  onOpenRewards?: () => void;
};

const WEEKDAYS = ["M", "T", "W", "T", "F", "S", "S"];

export function StreakScreen({ onBack, onOpenRewards }: Props) {
  const insets = useSafeAreaInsets();
  const { t, language, fonts: ui } = useLanguage();
  const { isSignedIn } = useAuth();
  const { streak, wallet, applyWallet } = useApp();
  const today = localDateString();
  const now = new Date();
  const [claimedDays, setClaimedDays] = useState<string[]>([]);
  const [repairedDays, setRepairedDays] = useState<string[]>([]);
  const [missed, setMissed] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [repairOpen, setRepairOpen] = useState(false);
  const [repairedTick, setRepairedTick] = useState(0);
  const [freezeError, setFreezeError] = useState("");
  const [buyingFreeze, setBuyingFreeze] = useState(false);
  const freezeKey = useRef(`freeze-${Date.now()}`);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const [days, repaired, launch] = await Promise.all([
        getStreakDays(),
        getRepairedDays(),
        readStreakLaunchState(today),
      ]);
      if (cancelled) return;
      setClaimedDays(days.includes(today) ? days : [...days, today]);
      setRepairedDays(repaired);
      setMissed(wallet?.repairAvailable ?? (launch?.kind === "missed" || streak <= 0));
    })();
    return () => {
      cancelled = true;
    };
  }, [streak, today, wallet?.freezeUsed, wallet?.repairAvailable, repairedTick]);
  const shownStreak = missed ? 0 : streak;
  const weekDone = missed ? 0 : countWeekDone({ today, streak, claimedDays, missed });
  const weekRatio = Math.min(1, weekDone / 7);
  const month = streakMonthCells({
    today,
    year: now.getFullYear(),
    month: now.getMonth(),
    streak,
    claimedDays,
    repairedDays,
    missed,
  });
  const monthTitle = now.toLocaleDateString(language === "hi" ? "hi-IN" : "en-US", {
    month: "long",
    year: "numeric",
  });
  const freezeCost = wallet?.repairCost ?? 50;
  async function onBuyFreeze() {
    if (buyingFreeze) return;
    if (!isSignedIn || !wallet) {
      setFreezeError(t("streakRepairSignIn"));
      return;
    }
    if (wallet.balance < freezeCost) {
      setFreezeError(t("streakRepairFailed"));
      return;
    }
    setBuyingFreeze(true);
    setFreezeError("");
    try {
      const next = await repairStreak(freezeKey.current);
      applyWallet(next);
      await markStreakRepaired();
      capture("coin_spent", {
        amount: freezeCost,
        reason: "streak_repair",
        item_id: "streak_repair",
      });
      freezeKey.current = `repair-${Date.now()}`;
      setMissed(false);
      setRepairedTick((n) => n + 1);
      setRepairOpen(false);
    } catch (e) {
      setFreezeError(isApiError(e) ? e.userMessage : t("streakRepairFailed"));
    } finally {
      setBuyingFreeze(false);
    }
  }

  if (repairOpen) {
    return (
      <View style={[styles.repairPage, { paddingTop: insets.top, paddingBottom: insets.bottom + 16 }]}>
        <View style={styles.header}>
          <Pressable onPress={() => setRepairOpen(false)} hitSlop={12} accessibilityRole="button" accessibilityLabel={t("goBack")}>
            <Ionicons name="arrow-back" size={22} color={colors.lilac} />
          </Pressable>
          <Text style={[styles.headerTitle, { fontFamily: ui.display }]}>Maja</Text>
          <Pressable onPress={() => setHelpOpen(true)} hitSlop={12} accessibilityRole="button" accessibilityLabel={t("howStreaksWork")}>
            <Ionicons name="help-circle-outline" size={22} color={colors.lilac} />
          </Pressable>
        </View>
        <View style={styles.repairBody}>
          <View style={styles.art}>
            <Image
              source={require("../../../assets/streak-lost-flame.jpg")}
              style={styles.artImage}
              resizeMode="cover"
            />
          </View>
          <Text style={[styles.lostTitle, { fontFamily: ui.display }]}>{t("streakLostTitle")}</Text>
          <Text style={[styles.lostBody, { fontFamily: ui.body }]}>{t("streakLostBody")}</Text>
        </View>
        <View style={styles.repairActions}>
          <Pressable
              style={styles.coinOption}
              onPress={() => void onBuyFreeze()}
              disabled={buyingFreeze}
              accessibilityRole="button"
            >
              <CoinIcon size={22} />
              <View style={{ flex: 1 }}>
                <Text style={[styles.coinTitle, { fontFamily: ui.bodyBold }]}>{fill(t("useCoins"), { count: freezeCost })}</Text>
                <Text style={[styles.coinBalance, { fontFamily: ui.body }]}>
                  {fill(t("balanceCoins"), { count: wallet?.balance ?? 0 })}
                </Text>
              </View>
              <View style={styles.radioOn}>
                <Ionicons name="checkmark" size={14} color={colors.paper} />
              </View>
            </Pressable>
          {freezeError ? <Text style={[styles.error, { fontFamily: ui.body }]}>{freezeError}</Text> : null}
          <Pressable
            onPress={() => void onBuyFreeze()}
            disabled={buyingFreeze}
            accessibilityRole="button"
            style={({ pressed }) => [styles.repairCta, (pressed || buyingFreeze) && { opacity: 0.88 }]}
          >
            <Text style={[styles.repairCtaText, { fontFamily: ui.display }]}>{t("repairStreak")}</Text>
          </Pressable>
          <Pressable onPress={() => setRepairOpen(false)} accessibilityRole="button" style={styles.later}>
            <Text style={[styles.laterText, { fontFamily: ui.bodyMedium }]}>{t("maybeLater")}</Text>
          </Pressable>
        </View>
        <HelpSheet visible={helpOpen} onClose={() => setHelpOpen(false)} />
      </View>
    );
  }

  return (
    <View style={styles.wrap}>
      <View style={[styles.header, { paddingTop: insets.top + 10 }]}>
        <Pressable onPress={onBack} hitSlop={12} accessibilityRole="button" accessibilityLabel={t("goBack")}>
          <Ionicons name="arrow-back" size={22} color={colors.lilac} />
        </Pressable>
        <Text style={[styles.headerTitle, { fontFamily: ui.display }]}>{t("myStreak")}</Text>
        <Pressable onPress={() => setHelpOpen(true)} hitSlop={12} accessibilityRole="button" accessibilityLabel={t("howStreaksWork")}>
          <Ionicons name="help-circle-outline" size={22} color={colors.lilac} />
        </Pressable>
      </View>

      <ScrollView
        contentContainerStyle={[styles.inner, { paddingBottom: insets.bottom + 24 }]}
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.hero}>
          <View style={[styles.heroFlame, missed && styles.heroFlameLost]}>
            <Ionicons name="flame" size={52} color={missed ? "rgba(143,127,192,0.4)" : colors.pink} />
          </View>
          <Text
            style={[styles.heroCount, missed && styles.heroCountLost, { fontFamily: ui.display }]}
            accessibilityLabel={fill(t("streakA11y"), { count: shownStreak })}
          >
            {fill(shownStreak === 1 ? t("streakDayLabel") : t("streakDaysLabel"), { count: shownStreak })}
          </Text>
          <View style={styles.goal}>
            <View style={styles.goalHead}>
              <Text style={[styles.goalLabel, { fontFamily: ui.body }]}>{t("weeklyGoal")}</Text>
              <Text style={[styles.goalCount, { fontFamily: ui.bodyBold }]}>{fill(t("weeklyGoalCount"), { count: weekDone })}</Text>
            </View>
            <View style={styles.track}>
              <LinearGradient
                colors={[colors.pink, "#ffb1c4", "#bdf532"]}
                start={{ x: 0, y: 0 }}
                end={{ x: 1, y: 0 }}
                style={[styles.fill, { width: `${Math.max(weekRatio * 100, weekDone > 0 ? 8 : 0)}%` }]}
              />
            </View>
          </View>
          {missed ? (
            <Pressable
              onPress={() => {
                setFreezeError("");
                setRepairOpen(true);
              }}
              accessibilityRole="button"
              style={({ pressed }) => [styles.repairPill, pressed && { opacity: 0.88 }]}
            >
              <Text style={[styles.repairPillText, { fontFamily: ui.bodyBold }]}>{t("repairStreak")}</Text>
            </Pressable>
          ) : null}
        </View>

        <View style={styles.calendar}>
          <Text style={[styles.month, { fontFamily: ui.display }]}>{monthTitle}</Text>
          <View style={styles.weekHeader}>
            {WEEKDAYS.map((label, i) => (
              <Text key={`${label}-${i}`} style={[styles.weekday, { fontFamily: ui.bodyMedium }]}>
                {label}
              </Text>
            ))}
          </View>
          <View style={styles.grid}>
            {month.map((cell) => (
              <MonthDay key={cell.key} cell={cell} />
            ))}
          </View>
          <View style={styles.legend}>
            <Legend color="#bdf532" label={t("streakLegendDone")} />
            <Legend color={colors.pink} label={t("streakLegendRepaired")} />
            <Legend color={colors.lilac} label={t("streakLegendMissed")} />
            <View style={styles.legendItem}>
              <View style={styles.legendToday} />
              <Text style={[styles.legendText, { fontFamily: ui.body }]}>{t("streakLegendToday")}</Text>
            </View>
          </View>
        </View>

        <Pressable
          onPress={onOpenRewards}
          accessibilityRole="button"
          style={({ pressed }) => [styles.rewards, pressed && { opacity: 0.88 }]}
        >
          <View style={styles.rewardIcon}>
            <Ionicons name="gift-outline" size={20} color="#bdf532" />
          </View>
          <Text style={[styles.rewardText, { fontFamily: ui.bodyBold }]}>{t("rewards")}</Text>
          <Ionicons name="chevron-forward" size={18} color={colors.lilac} />
        </Pressable>
      </ScrollView>

      <HelpSheet visible={helpOpen} onClose={() => setHelpOpen(false)} />
    </View>
  );
}

function MonthDay({ cell }: { cell: MonthCell }) {
  const showNumber = cell.state === "today" || cell.state === "future" || cell.state === "idle" || cell.state === "outside";
  return (
    <View style={styles.cellWrap}>
      <View
        style={[
          styles.cell,
          cell.state === "done" && styles.cellDone,
          cell.state === "missed" && styles.cellMissed,
          cell.state === "repaired" && styles.cellRepaired,
          cell.state === "today" && styles.cellToday,
          cell.state === "outside" && styles.cellOutside,
        ]}
      >
        {cell.state === "done" ? <Ionicons name="checkmark" size={18} color="#bdf532" /> : null}
        {cell.state === "missed" ? <Ionicons name="close" size={16} color={colors.lilac} /> : null}
        {cell.state === "repaired" ? <Ionicons name="shield-outline" size={16} color={colors.pink} /> : null}
        {showNumber ? (
          <Text
            style={[
              styles.cellNum,
              cell.state === "today" && styles.cellNumToday,
              cell.state === "outside" && styles.cellNumOutside,
            ]}
          >
            {cell.day}
          </Text>
        ) : null}
      </View>
    </View>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  const { fonts: ui } = useLanguage();
  return (
    <View style={styles.legendItem}>
      <View style={[styles.legendDot, { backgroundColor: color }]} />
      <Text style={[styles.legendText, { fontFamily: ui.body }]}>{label}</Text>
    </View>
  );
}

function HelpSheet({ visible, onClose }: { visible: boolean; onClose: () => void }) {
  const { t, fonts: ui } = useLanguage();
  const steps: { icon: keyof typeof Ionicons.glyphMap; text: string; color: string; bg: string }[] = [
    { icon: "game-controller-outline", text: t("streakHowPlay"), color: colors.pink, bg: "rgba(255,77,141,0.15)" },
    { icon: "flame", text: t("streakHowKeep"), color: "#bdf532", bg: "rgba(189,245,50,0.15)" },
    { icon: "medal-outline", text: t("streakHowBadges"), color: colors.pink, bg: "rgba(255,77,141,0.15)" },
    { icon: "calendar-clear-outline", text: t("streakHowMissed"), color: "#ffb4ab", bg: "rgba(255,180,171,0.15)" },
    { icon: "construct-outline", text: t("streakHowRepair"), color: "#bdf532", bg: "rgba(189,245,50,0.15)" },
  ];
  return (
    <BottomSheetShell visible={visible} onClose={onClose} title={t("howStreaksWork")}>
      <View style={styles.helpBody}>
        {steps.map((step) => (
          <View key={step.text} style={styles.step}>
            <View style={[styles.stepIcon, { backgroundColor: step.bg }]}>
              <Ionicons name={step.icon} size={18} color={step.color} />
            </View>
            <Text style={[styles.stepTitle, { fontFamily: ui.body, flex: 1 }]}>{step.text}</Text>
          </View>
        ))}
        <Pressable onPress={onClose} accessibilityRole="button" style={styles.gotIt}>
          <Text style={[styles.gotItText, { fontFamily: ui.bodyBold }]}>{t("gotIt")}</Text>
        </Pressable>
      </View>
    </BottomSheetShell>
  );
}

const styles = StyleSheet.create({
  wrap: { flex: 1, backgroundColor: feedSpec.screen },
  header: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: spacing.margin,
    paddingBottom: 12,
    backgroundColor: "rgba(26,15,46,0.9)",
    borderBottomWidth: 1,
    borderBottomColor: colors.line,
  },
  headerTitle: { color: colors.paper, fontSize: 20, fontWeight: "700" },
  inner: { paddingHorizontal: spacing.margin, paddingTop: 24, paddingBottom: 24, gap: 24 },
  hero: {
    backgroundColor: colors.card,
    borderRadius: 24,
    borderWidth: 1,
    borderColor: colors.line,
    padding: 20,
    alignItems: "center",
    overflow: "hidden",
  },
  heroFlame: {
    width: 96,
    height: 96,
    borderRadius: 48,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "rgba(21,14,43,0.72)",
    borderWidth: 1,
    borderColor: "rgba(255,77,141,0.55)",
    marginBottom: 8,
    shadowColor: colors.pink,
    shadowOpacity: 0.45,
    shadowRadius: 14,
  },
  heroFlameLost: { borderColor: colors.line, shadowOpacity: 0 },
  heroCount: { color: colors.paper, fontSize: 64, lineHeight: 68, fontWeight: "700", marginBottom: 24 },
  heroCountLost: { color: "#a89bd6" },
  goal: {
    alignSelf: "stretch",
    backgroundColor: "rgba(42,27,78,0.72)",
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 14,
    padding: 12,
  },
  goalHead: { flexDirection: "row", justifyContent: "space-between", marginBottom: 8 },
  goalLabel: { color: colors.lilac, fontSize: 12 },
  goalCount: { color: "#bdf532", fontSize: 13 },
  track: { height: 12, borderRadius: 999, backgroundColor: "rgba(21,14,43,0.9)", overflow: "hidden", borderWidth: 1, borderColor: colors.line },
  fill: { height: "100%", borderRadius: 999 },
  repairPill: {
    marginTop: 16,
    backgroundColor: colors.pink,
    borderRadius: 999,
    paddingHorizontal: 28,
    paddingVertical: 10,
    shadowColor: colors.pink,
    shadowOpacity: 0.4,
    shadowRadius: 12,
  },
  repairPillText: { color: colors.paper, fontSize: 14 },
  calendar: {
    backgroundColor: colors.card,
    borderRadius: 24,
    borderWidth: 1,
    borderColor: colors.line,
    padding: 16,
  },
  month: { color: colors.paper, fontSize: 18, fontWeight: "700", marginBottom: 14 },
  weekHeader: { flexDirection: "row", marginBottom: 8 },
  weekday: { flex: 1, textAlign: "center", color: colors.lilac, fontSize: 12 },
  grid: { flexDirection: "row", flexWrap: "wrap" },
  cellWrap: { width: `${100 / 7}%`, alignItems: "center", paddingVertical: 4 },
  cell: {
    width: "90%",
    height: 40,
    borderRadius: 12,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "rgba(42,27,78,0.55)",
    borderWidth: 1,
    borderColor: colors.line,
  },
  cellDone: { backgroundColor: "rgba(189,245,50,0.12)", borderColor: "rgba(189,245,50,0.45)" },
  cellMissed: { backgroundColor: "rgba(21,14,43,0.55)" },
  cellRepaired: { backgroundColor: "rgba(255,77,141,0.14)", borderColor: "rgba(255,77,141,0.55)" },
  cellToday: {
    backgroundColor: colors.pink,
    borderColor: colors.paper,
    borderWidth: 2,
    shadowColor: colors.pink,
    shadowOpacity: 0.6,
    shadowRadius: 8,
  },
  cellOutside: { backgroundColor: "transparent", borderColor: "rgba(245,240,255,0.06)" },
  cellNum: { color: colors.lilac, fontSize: 13 },
  cellNumToday: { color: colors.paper, fontWeight: "700" },
  cellNumOutside: { color: "rgba(143,127,192,0.45)" },
  legend: {
    flexDirection: "row",
    justifyContent: "space-between",
    marginTop: 14,
    paddingTop: 12,
    borderTopWidth: 1,
    borderTopColor: colors.line,
  },
  legendItem: { flexDirection: "row", alignItems: "center", gap: 5 },
  legendDot: { width: 8, height: 8, borderRadius: 4 },
  legendToday: { width: 8, height: 8, borderRadius: 4, borderWidth: 2, borderColor: colors.paper, backgroundColor: colors.pink },
  legendText: { color: colors.lilac, fontSize: 11 },
  rewards: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    backgroundColor: colors.card,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: colors.line,
    padding: 14,
  },
  rewardIcon: {
    width: 40,
    height: 40,
    borderRadius: 12,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "rgba(189,245,50,0.12)",
    borderWidth: 1,
    borderColor: "rgba(189,245,50,0.35)",
  },
  rewardText: { flex: 1, color: colors.paper, fontSize: 16 },
  repairPage: { flex: 1, backgroundColor: feedSpec.screen },
  repairBody: { flex: 1, alignItems: "center", paddingTop: 48, paddingHorizontal: 24 },
  artImage: { width: "100%", height: "100%" },
  art: {
    width: 176,
    height: 176,
    borderRadius: 28,
    backgroundColor: "#1a1028",
    borderWidth: 1,
    borderColor: "rgba(255,77,141,0.25)",
    alignItems: "center",
    justifyContent: "center",
    overflow: "hidden",
    marginBottom: 28,
  },
  artGlow: {
    position: "absolute",
    width: 120,
    height: 120,
    borderRadius: 60,
    backgroundColor: "rgba(255,77,141,0.18)",
  },
  crack: {
    position: "absolute",
    width: 3,
    height: 110,
    backgroundColor: "rgba(21,14,43,0.85)",
    transform: [{ rotate: "18deg" }],
  },
  lostTitle: { color: colors.paper, fontSize: 34, fontWeight: "700", marginBottom: 8 },
  lostBody: { color: "#e1bec5", fontSize: 15, textAlign: "center" },
  repairActions: { paddingHorizontal: 20, gap: 12 },
  coinOption: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    borderWidth: 1.5,
    borderColor: colors.pink,
    borderRadius: 16,
    padding: 14,
    backgroundColor: colors.card,
  },
  coinTitle: { color: colors.paper, fontSize: 15 },
  coinBalance: { color: colors.lilac, fontSize: 12, marginTop: 2 },
  radioOn: {
    width: 22,
    height: 22,
    borderRadius: 11,
    backgroundColor: colors.pink,
    alignItems: "center",
    justifyContent: "center",
  },
  repairCta: {
    backgroundColor: colors.pink,
    borderRadius: 16,
    paddingVertical: 16,
    alignItems: "center",
    marginTop: 8,
  },
  repairCtaText: { color: colors.paper, fontSize: 17, fontWeight: "700" },
  later: { alignItems: "center", paddingVertical: 8 },
  laterText: { color: colors.lilac, fontSize: 15 },
  error: { color: colors.pinkSoft, fontSize: 13, textAlign: "center" },
  helpBody: { paddingHorizontal: spacing.margin, gap: 8 },
  step: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingVertical: 10,
    paddingHorizontal: 12,
    backgroundColor: colors.cardAlt,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: 12,
  },
  gotIt: {
    backgroundColor: colors.pink,
    borderRadius: 14,
    paddingVertical: 16,
    alignItems: "center",
    marginTop: 20,
  },
  gotItText: { color: colors.paper, fontSize: 16 },
  stepIcon: {
    width: 32,
    height: 32,
    borderRadius: 8,
    alignItems: "center",
    justifyContent: "center",
  },
  stepTitle: { color: colors.paper, fontSize: 15 },
  stepBody: { color: colors.lilac, fontSize: 13, lineHeight: 18 },
  saved: { color: colors.lilac, fontSize: 12, marginTop: 8 },
});
