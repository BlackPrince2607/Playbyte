import { useCallback, useMemo, useState } from "react";
import { Linking, Modal, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useLanguage } from "../context/LanguageContext";
import { fill } from "../i18n/strings";
import type { ImageAttribution } from "../lib/momentImage";
import { colors, feedSpec, radius, spacing } from "../theme/colors";
import { type } from "../theme/typography";
import { CloseButton } from "./CloseButton";
import type { CreditCopy } from "./MomentImage";

/** Full attribution for a card's pictures: author, licence, source and any changes made. */
export function ImageCreditsSheet({ items, onClose }: { items: ImageAttribution[] | null; onClose: () => void }) {
  const { t, fonts: ui } = useLanguage();
  const insets = useSafeAreaInsets();
  const [failed, setFailed] = useState(false);
  const close = () => {
    setFailed(false);
    onClose();
  };
  const open = (url: string) => {
    setFailed(false);
    void Linking.openURL(url).catch(() => setFailed(true));
  };
  const link = (label: string, url: string | undefined, about: string) =>
    url ? (
      <Pressable
        testID="image-credit-link"
        accessibilityRole="link"
        accessibilityLabel={`${label}, ${about}`}
        onPress={() => open(url)}
        style={({ pressed }) => [styles.link, pressed && styles.pressed]}
      >
        <Text style={[type.bodySm, styles.linkText, { fontFamily: ui.bodyBold }]}>{label}</Text>
      </Pressable>
    ) : null;

  return (
    <Modal visible={Boolean(items?.length)} transparent animationType="fade" onRequestClose={close}>
      <View style={styles.wrap}>
        <Pressable style={styles.backdrop} onPress={close} accessible={false} importantForAccessibility="no" />
        <View
          style={[styles.sheet, { paddingBottom: insets.bottom + spacing.md }]}
          accessibilityViewIsModal
          testID="image-credits-sheet"
        >
          <View style={styles.handle} />
          <View style={styles.header}>
            <Text accessibilityRole="header" style={[styles.title, { fontFamily: ui.display }]}>
              {t("imageCreditsTitle")}
            </Text>
            <CloseButton onPress={close} color={feedSpec.muted} />
          </View>
          <ScrollView style={styles.scroll} contentContainerStyle={styles.list}>
            {(items ?? []).map((item, i) => (
              <View key={`${i}-${item.credit}`} style={styles.item}>
                <View accessible>
                  {item.title ? <Text style={[type.bodyLg, styles.name, { fontFamily: ui.displayMedium }]}>{item.title}</Text> : null}
                  {item.author && item.author !== item.provider ? (
                    <Text style={[type.bodySm, styles.body, { fontFamily: ui.body }]}>{fill(t("imageCreditBy"), { author: item.author })}</Text>
                  ) : null}
                  {item.license ? <Text style={[type.bodySm, styles.body, { fontFamily: ui.body }]}>{item.license}</Text> : null}
                  {item.provider ? (
                    <Text style={[type.metadata, styles.meta, { fontFamily: ui.body }]}>{fill(t("imageCreditVia"), { provider: item.provider })}</Text>
                  ) : null}
                  {item.modified ? (
                    <Text style={[type.metadata, styles.meta, { fontFamily: ui.body }]}>{t("imageCreditModified")}</Text>
                  ) : null}
                </View>
                {item.sourceUrl || item.licenseUrl ? (
                  <View style={styles.links}>
                    {link(t("imageCreditSource"), item.sourceUrl, item.title ?? item.credit)}
                    {link(t("imageCreditLicense"), item.licenseUrl, item.license ?? item.credit)}
                  </View>
                ) : null}
              </View>
            ))}
          </ScrollView>
          {failed ? (
            <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={[type.bodySm, styles.error, { fontFamily: ui.body }]}>
              {t("imageCreditLinkError")}
            </Text>
          ) : null}
          <Pressable
            testID="image-credits-done"
            accessibilityRole="button"
            onPress={close}
            style={({ pressed }) => [styles.done, pressed && styles.pressed]}
          >
            <Text style={[type.button, styles.doneText, { fontFamily: ui.bodyBold }]}>{t("done")}</Text>
          </Pressable>
        </View>
      </View>
    </Modal>
  );
}

/** Credit wording, an opener for credit controls, and the sheet they open. */
export function useImageCredits() {
  const { t, fonts: ui } = useLanguage();
  const [items, setItems] = useState<ImageAttribution[] | null>(null);
  const copy = useMemo<CreditCopy>(
    () => ({ label: t("imageCreditLabel"), hint: t("imageCreditsHint"), more: t("imageCreditsMore"), fontFamily: ui.body }),
    [t, ui.body],
  );
  const openOne = useCallback((item: ImageAttribution) => setItems([item]), []);
  const close = useCallback(() => setItems(null), []);
  return { copy, openOne, openAll: setItems, close, sheet: items ? <ImageCreditsSheet items={items} onClose={close} /> : null };
}

const styles = StyleSheet.create({
  wrap: { flex: 1, justifyContent: "flex-end" },
  backdrop: { ...StyleSheet.absoluteFill, backgroundColor: "rgba(0,0,0,0.6)" },
  sheet: {
    maxHeight: "88%",
    backgroundColor: colors.card,
    borderTopLeftRadius: radius.lg,
    borderTopRightRadius: radius.lg,
    paddingHorizontal: spacing.margin,
    paddingTop: spacing.sm,
    gap: 12,
  },
  handle: { alignSelf: "center", width: 40, height: 4, borderRadius: 2, backgroundColor: colors.line },
  header: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  title: { flex: 1, color: colors.paper, fontSize: 22, lineHeight: 32 },
  scroll: { flexGrow: 0, flexShrink: 1 },
  list: { gap: spacing.sm },
  item: {
    backgroundColor: colors.cardAlt,
    borderWidth: 1,
    borderColor: colors.line,
    borderRadius: radius.md,
    padding: 12,
    gap: spacing.sm,
  },
  name: { color: colors.paper },
  body: { color: feedSpec.lavender },
  meta: { color: feedSpec.muted, marginTop: 2 },
  links: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  link: {
    minHeight: 44,
    justifyContent: "center",
    paddingHorizontal: 14,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: feedSpec.helperBorder,
    backgroundColor: colors.card,
  },
  linkText: { color: colors.lime },
  error: { color: colors.pinkSoft },
  done: { minHeight: 48, alignItems: "center", justifyContent: "center", borderRadius: radius.md, backgroundColor: colors.pink },
  doneText: { color: colors.paper },
  pressed: { opacity: 0.8 },
});
