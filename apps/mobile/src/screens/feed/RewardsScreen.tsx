import { useState } from "react";
import Ionicons from "@expo/vector-icons/Ionicons";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { BottomSheetShell } from "../../components/BottomSheetShell";
import { CoinIcon } from "../../components/CoinIcon";
import { useApp } from "../../context/AppContext";
import { useAuth } from "../../context/AuthContext";
import { useLanguage } from "../../context/LanguageContext";
import { fill } from "../../i18n/strings";
import { colors, feedSpec, spacing } from "../../theme/colors";

/** Matches backend streak milestone bonuses: day 7, 30 and 100. */
const MILESTONES = [
  { day: 7, bonus: 10 },
  { day: 30, bonus: 25 },
  { day: 100, bonus: 50 },
] as const;

type Props = {
  onBack: () => void;
};

export function RewardsScreen({ onBack }: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();
  const { isSignedIn } = useAuth();
  const { streak, wallet } = useApp();
  const [tab, setTab] = useState<"streak" | "mine">("streak");
  const [helpOpen, setHelpOpen] = useState(false);

  const best = Math.max(streak, wallet?.bestStreak ?? 0);
  const current = Math.max(0, streak);
  const unlockedCount = MILESTONES.filter((item) => best >= item.day).length;

  return (
    <View style={[styles.wrap, { paddingBottom: insets.bottom }]}>
      <View style={[styles.header, { paddingTop: insets.top + 10 }]}>
        <Pressable onPress={onBack} hitSlop={12} accessibilityRole="button" accessibilityLabel={t("goBack")}>
          <Ionicons name="arrow-back" size={22} color={colors.lilac} />
        </Pressable>
        <Text style={[styles.headerTitle, { fontFamily: ui.display }]}>{t("rewards")}</Text>
        <Pressable
          onPress={() => setHelpOpen(true)}
          hitSlop={12}
          accessibilityRole="button"
          accessibilityLabel={t("howStreaksWork")}
        >
          <Ionicons name="help-circle-outline" size={22} color={colors.lilac} />
        </Pressable>
      </View>

      <ScrollView
        contentContainerStyle={[styles.inner, { paddingBottom: 24 }]}
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.segment}>
          <Pressable
            onPress={() => setTab("streak")}
            accessibilityRole="button"
            accessibilityState={{ selected: tab === "streak" }}
            style={[styles.segmentItem, tab === "streak" && styles.segmentOn]}
          >
            <Text style={[styles.segmentText, { color: tab === "streak" ? colors.paper : colors.lilac, fontFamily: ui.bodyBold }]}>
              {t("rewardsStreakTab")}
            </Text>
          </Pressable>
          <Pressable
            onPress={() => setTab("mine")}
            accessibilityRole="button"
            accessibilityState={{ selected: tab === "mine" }}
            style={[styles.segmentItem, tab === "mine" && styles.segmentOn]}
          >
            <Text style={[styles.segmentText, { color: tab === "mine" ? colors.paper : colors.lilac, fontFamily: ui.bodyBold }]}>
              {t("rewardsMineTab")}
            </Text>
          </Pressable>
        </View>

        {tab === "streak" ? (
          <>
            <View style={styles.sectionHead}>
              <Text style={[styles.sectionTitle, { fontFamily: ui.display }]}>{t("rewardsMilestones")}</Text>
              <Text style={[styles.sectionCount, { fontFamily: ui.body }]}>
                {fill(t("rewardsUnlockedCount"), { count: unlockedCount, total: MILESTONES.length })}
              </Text>
            </View>
            {MILESTONES.map((item) => {
              const unlocked = best >= item.day;
              const progress = Math.min(current, item.day);
              return (
                <View key={item.day} style={[styles.card, unlocked && styles.cardUnlocked]}>
                  <View style={[styles.iconWell, unlocked && styles.iconWellUnlocked]}>
                    <Ionicons
                      name={unlocked ? "medal-outline" : "lock-closed-outline"}
                      size={24}
                      color={unlocked ? "#bdf532" : colors.lilac}
                    />
                  </View>
                  <View style={styles.cardBody}>
                    <View style={styles.cardHead}>
                      <Text style={[styles.cardTitle, { fontFamily: ui.bodyBold }]}>
                        {fill(t("rewardsMilestoneTitle"), { day: item.day })}
                      </Text>
                      <View style={[styles.badge, unlocked ? styles.badgeUnlocked : styles.badgeLocked]}>
                        <Text
                          style={[
                            styles.badgeText,
                            { color: unlocked ? "#1a0f2e" : colors.lilac, fontFamily: ui.bodyBold },
                          ]}
                        >
                          {unlocked ? t("rewardsUnlocked") : t("rewardsLocked")}
                        </Text>
                      </View>
                    </View>
                    <Text style={[styles.cardDetail, { fontFamily: ui.body, color: unlocked ? "#bdf532" : colors.lilac }]}>
                      {fill(t("milestoneLine"), { day: item.day, count: item.bonus })}
                    </Text>
                    {!unlocked ? (
                      <View style={styles.progressBlock}>
                        <View style={styles.track}>
                          <View style={[styles.fill, { width: `${(progress / item.day) * 100}%` }]} />
                        </View>
                        <View style={styles.progressMeta}>
                          <Text style={[styles.progressLabel, { fontFamily: ui.body }]}>{t("rewardsProgress")}</Text>
                          <Text style={[styles.progressLabel, { fontFamily: ui.body }]}>
                            {fill(t("rewardsProgressCount"), { done: progress, day: item.day })}
                          </Text>
                        </View>
                      </View>
                    ) : null}
                  </View>
                </View>
              );
            })}
          </>
        ) : (
          <View style={styles.card}>
            <View style={styles.iconWell}>
              <CoinIcon size={28} />
            </View>
            <View style={styles.cardBody}>
              <Text style={[styles.cardDetail, { fontFamily: ui.body }]}>{t("yourBalance")}</Text>
              <Text style={[styles.balance, { fontFamily: ui.display }]}>
                {isSignedIn ? (wallet?.balance ?? 0) : 0}
              </Text>
              <Text style={[styles.cardDetail, { fontFamily: ui.body }]}>
                {isSignedIn ? t("earnStreak") : t("guestBody")}
              </Text>
            </View>
          </View>
        )}
      </ScrollView>

      <BottomSheetShell visible={helpOpen} onClose={() => setHelpOpen(false)} title={t("howStreaksWork")}>
        <View style={styles.helpBody}>
          {[t("streakHowPlay"), t("streakHowKeep"), t("streakHowBadges"), t("streakHowMissed"), t("streakHowRepair")].map(
            (line) => (
              <Text key={line} style={[styles.helpLine, { fontFamily: ui.body }]}>
                {line}
              </Text>
            ),
          )}
          <Pressable onPress={() => setHelpOpen(false)} accessibilityRole="button" style={styles.gotIt}>
            <Text style={[styles.gotItText, { fontFamily: ui.bodyBold }]}>{t("gotIt")}</Text>
          </Pressable>
        </View>
      </BottomSheetShell>
    </View>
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
  inner: { paddingHorizontal: spacing.margin, paddingTop: 24, gap: 14 },
  segment: {
    flexDirection: "row",
    backgroundColor: colors.card,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: colors.line,
    padding: 4,
    marginBottom: 10,
  },
  segmentItem: { flex: 1, alignItems: "center", paddingVertical: 12, borderRadius: 10 },
  segmentOn: { backgroundColor: colors.pink },
  segmentText: { fontSize: 14 },
  sectionHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  sectionTitle: { color: colors.paper, fontSize: 18 },
  sectionCount: { color: colors.lilac, fontSize: 13 },
  card: {
    flexDirection: "row",
    gap: 14,
    backgroundColor: colors.card,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: colors.line,
    padding: 14,
  },
  cardUnlocked: { borderColor: "rgba(189,245,50,0.65)" },
  iconWell: {
    width: 56,
    height: 56,
    borderRadius: 14,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "rgba(42,27,78,0.8)",
    borderWidth: 1,
    borderColor: colors.line,
  },
  iconWellUnlocked: { borderColor: "rgba(189,245,50,0.45)", backgroundColor: "rgba(189,245,50,0.1)" },
  cardBody: { flex: 1, gap: 4 },
  cardHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 },
  cardTitle: { flex: 1, color: colors.paper, fontSize: 16 },
  cardDetail: { color: colors.lilac, fontSize: 13, lineHeight: 18 },
  badge: { borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2 },
  badgeUnlocked: { backgroundColor: "#bdf532" },
  badgeLocked: { backgroundColor: "rgba(143,127,192,0.18)" },
  badgeText: { fontSize: 11 },
  progressBlock: { marginTop: 6, gap: 4 },
  track: { height: 8, borderRadius: 999, backgroundColor: "rgba(21,14,43,0.9)", overflow: "hidden" },
  fill: { height: "100%", borderRadius: 999, backgroundColor: colors.pink },
  progressMeta: { flexDirection: "row", justifyContent: "space-between" },
  progressLabel: { color: colors.lilac, fontSize: 12 },
  balance: { color: "#bdf532", fontSize: 32 },
  helpBody: { paddingHorizontal: spacing.margin, gap: 10 },
  helpLine: { color: colors.paper, fontSize: 15, lineHeight: 21 },
  gotIt: {
    backgroundColor: colors.pink,
    borderRadius: 14,
    paddingVertical: 16,
    alignItems: "center",
    marginTop: 12,
  },
  gotItText: { color: colors.paper, fontSize: 16 },
});
