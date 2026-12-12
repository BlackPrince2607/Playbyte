import Constants from "expo-constants";
import { LinearGradient } from "expo-linear-gradient";
import { useCallback, useEffect } from "react";
import { BackHandler, Linking, Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { MajaLogo } from "../components/MajaLogo";
import { useLanguage } from "../context/LanguageContext";
import { capture, trackScreen } from "../lib/analytics";
import { playStoreDeepLink, type ForceUpdateDecision } from "../lib/appConfig";
import { PLAY_STORE_URL } from "../lib/links";
import { colors, spacing, surface } from "../theme/colors";
import { fonts, type } from "../theme/typography";

type Props = {
  decision: ForceUpdateDecision;
};

export function ForceUpdateScreen({ decision }: Props) {
  const insets = useSafeAreaInsets();
  const { t, fonts: ui } = useLanguage();

  useEffect(() => {
    trackScreen("force_update");
    const sub = BackHandler.addEventListener("hardwareBackPress", () => true);
    return () => sub.remove();
  }, []);

  const openStore = useCallback(async () => {
    capture("force_update_clicked", {
      current_version: Constants.expoConfig?.version ?? null,
      minimum_version: decision.minVersionCode || null,
      platform: Platform.OS,
    });
    const deep = playStoreDeepLink(decision.storeUrl);
    try {
      const can = await Linking.canOpenURL(deep);
      if (can) {
        await Linking.openURL(deep);
        return;
      }
    } catch {
      /* fall through */
    }
    try {
      await Linking.openURL(decision.storeUrl || PLAY_STORE_URL);
    } catch {
      /* ignore */
    }
  }, [decision.storeUrl, decision.minVersionCode]);

  const body = decision.message?.trim() || t("forceUpdateBody");

  return (
    <View style={[styles.root, { paddingTop: insets.top + spacing.lg, paddingBottom: insets.bottom + spacing.lg }]}>
      <LinearGradient
        colors={[surface.deep, colors.background, surface.lowest]}
        start={{ x: 0.2, y: 0 }}
        end={{ x: 0.8, y: 1 }}
        style={StyleSheet.absoluteFill}
      />
      <View style={styles.hero}>
        <MajaLogo size="lg" />
        <Text style={[styles.eyebrow, { fontFamily: ui.bodyMedium }]}>{t("forceUpdateEyebrow")}</Text>
        <Text style={[styles.title, { fontFamily: ui.display }]}>{t("forceUpdateTitle")}</Text>
        <Text style={[styles.body, { fontFamily: ui.body }]}>{body}</Text>
      </View>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={t("forceUpdateCta")}
        onPress={() => void openStore()}
        style={({ pressed }) => [styles.cta, pressed && styles.ctaPressed]}
      >
        <Text style={styles.ctaLabel}>{t("forceUpdateCta")}</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: colors.background,
    paddingHorizontal: spacing.margin,
    justifyContent: "space-between",
  },
  hero: {
    flex: 1,
    justifyContent: "center",
    gap: spacing.md,
  },
  eyebrow: {
    marginTop: spacing.xl,
    color: colors.lime,
    fontSize: 12,
    letterSpacing: 1.2,
    textTransform: "uppercase",
  },
  title: {
    ...type.screenTitle,
    color: colors.paper,
  },
  body: {
    ...type.bodyLg,
    color: surface.onSurfaceVariant,
    maxWidth: 340,
  },
  cta: {
    backgroundColor: colors.lime,
    borderRadius: 16,
    minHeight: 56,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: spacing.lg,
  },
  ctaPressed: {
    opacity: 0.88,
  },
  ctaLabel: {
    fontFamily: fonts.bodyBold,
    fontSize: 16,
    lineHeight: 24,
    fontWeight: "700",
    color: surface.onLimeDeep,
  },
});
