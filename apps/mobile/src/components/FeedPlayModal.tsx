import Ionicons from "@expo/vector-icons/Ionicons";
import type { ReactNode } from "react";
import { Modal, Pressable, StyleSheet, Text, View } from "react-native";
import { useLanguage } from "../context/LanguageContext";
import { colors } from "../theme/colors";

type Props = {
  visible: boolean;
  title: string;
  body?: string;
  icon: ReactNode;
  primaryLabel: string;
  secondaryLabel?: string;
  busy?: boolean;
  onPrimary: () => void;
  onSecondary?: () => void;
  onClose: () => void;
  children?: ReactNode;
};

/** Dark centered quiz popup used for Hint, 50/50, Rules, and coin errors. */
export function FeedPlayModal({
  visible,
  title,
  body,
  icon,
  primaryLabel,
  secondaryLabel,
  busy,
  onPrimary,
  onSecondary,
  onClose,
  children,
}: Props) {
  const { fonts: ui } = useLanguage();
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={styles.backdrop}>
        <Pressable style={StyleSheet.absoluteFill} onPress={onClose} accessibilityLabel={secondaryLabel ?? title} />
        <View style={styles.card} accessibilityViewIsModal>
          <Pressable
            onPress={onClose}
            accessibilityRole="button"
            accessibilityLabel="Close"
            hitSlop={8}
            style={({ pressed }) => [styles.close, pressed && { opacity: 0.8 }]}
          >
            <Ionicons name="close" size={16} color="rgba(245,240,255,0.7)" />
          </Pressable>
          <View style={styles.iconWell}>{icon}</View>
          <Text style={[styles.title, { fontFamily: ui.display }]}>{title}</Text>
          {body ? <Text style={[styles.body, { fontFamily: ui.body }]}>{body}</Text> : null}
          {children}
          <Pressable
            onPress={onPrimary}
            disabled={busy}
            accessibilityRole="button"
            style={({ pressed }) => [styles.primary, (pressed || busy) && { opacity: 0.88 }]}
          >
            <Text style={[styles.primaryLabel, { fontFamily: ui.bodyBold }]}>{primaryLabel}</Text>
          </Pressable>
          {secondaryLabel ? (
            <Pressable
              onPress={onSecondary ?? onClose}
              disabled={busy}
              accessibilityRole="button"
              style={({ pressed }) => [styles.secondary, pressed && { opacity: 0.88 }]}
            >
              <Text style={[styles.secondaryLabel, { fontFamily: ui.bodyBold }]}>{secondaryLabel}</Text>
            </Pressable>
          ) : null}
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    flex: 1,
    backgroundColor: "rgba(0,0,0,0.70)",
    justifyContent: "center",
    paddingHorizontal: 20,
  },
  card: {
    backgroundColor: "#271745",
    borderRadius: 16,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.10)",
    paddingHorizontal: 24,
    paddingTop: 28,
    paddingBottom: 20,
    alignItems: "center",
    gap: 12,
  },
  close: {
    position: "absolute",
    top: 14,
    right: 14,
    width: 32,
    height: 32,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.10)",
    backgroundColor: "#342059",
    alignItems: "center",
    justifyContent: "center",
    zIndex: 2,
  },
  iconWell: {
    width: 56,
    height: 56,
    borderRadius: 16,
    backgroundColor: "rgba(255,77,141,0.15)",
    borderWidth: 1,
    borderColor: "rgba(255,77,141,0.40)",
    alignItems: "center",
    justifyContent: "center",
    marginBottom: 4,
  },
  title: {
    color: colors.paper,
    fontSize: 20,
    lineHeight: 26,
    fontWeight: "700",
    textAlign: "center",
  },
  body: {
    color: "rgba(255,255,255,0.75)",
    fontSize: 14,
    lineHeight: 21,
    textAlign: "center",
  },
  primary: {
    width: "100%",
    marginTop: 6,
    backgroundColor: colors.lime,
    borderRadius: 12,
    paddingVertical: 14,
    alignItems: "center",
  },
  primaryLabel: { color: "#1d1013", fontSize: 14, fontWeight: "700" },
  secondary: {
    width: "100%",
    backgroundColor: "#342059",
    borderRadius: 12,
    borderWidth: 1,
    borderColor: "rgba(255,255,255,0.10)",
    paddingVertical: 12,
    alignItems: "center",
  },
  secondaryLabel: { color: "rgba(255,255,255,0.8)", fontSize: 14, fontWeight: "600" },
});
