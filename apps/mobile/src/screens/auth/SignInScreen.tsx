import { useRef, useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { CloseButton } from "../../components/CloseButton";
import { PrimaryButton } from "../../components/PrimaryButton";
import { capture } from "../../lib/analytics";
import { isSupabaseConfigured } from "../../lib/supabase";
import { useAuth } from "../../context/AuthContext";
import { useLanguage } from "../../context/LanguageContext";
import { colors, spacing } from "../../theme/colors";
import { type } from "../../theme/typography";

type Props = {
  onClose: () => void;
  onSuccess?: () => void;
  initialError?: string;
  entryPoint?: string;
};

export function SignInScreen({ onClose, onSuccess, initialError, entryPoint = "unknown" }: Props) {
  const { signInWithGoogle, googleAvailable } = useAuth();
  const { t } = useLanguage();
  const [error, setError] = useState(initialError ?? "");
  const [busy, setBusy] = useState(false);
  const startedAt = useRef<number | null>(null);
  const attemptId = useRef(`si_${Date.now().toString(36)}`);

  async function onGoogle() {
    if (busy) return;
    setError("");
    setBusy(true);
    startedAt.current = Date.now();
    attemptId.current = `si_${Date.now().toString(36)}`;
    capture("sign_in_started", {
      provider: "google",
      entry_point: entryPoint,
      attempt_id: attemptId.current,
    });
    try {
      await signInWithGoogle();
      capture("sign_in_completed", {
        provider: "google",
        entry_point: entryPoint,
        attempt_id: attemptId.current,
        elapsed_ms: startedAt.current ? Date.now() - startedAt.current : null,
      });
      onSuccess?.();
      onClose();
    } catch (e) {
      const message = e instanceof Error ? e.message : t("googleFailed");
      const cancelled = message.toLowerCase().includes("cancelled");
      if (cancelled) {
        capture("sign_in_cancelled", {
          provider: "google",
          entry_point: entryPoint,
          attempt_id: attemptId.current,
          elapsed_ms: startedAt.current ? Date.now() - startedAt.current : null,
        });
      } else {
        capture("sign_in_failed", {
          provider: "google",
          entry_point: entryPoint,
          attempt_id: attemptId.current,
          elapsed_ms: startedAt.current ? Date.now() - startedAt.current : null,
          error_code: "google_failed",
        });
        setError(message);
      }
    } finally {
      setBusy(false);
    }
  }

  function handleClose() {
    capture("sign_in_dismissed", { entry_point: entryPoint });
    onClose();
  }

  if (!isSupabaseConfigured() || !googleAvailable) {
    return (
      <View style={styles.wrap}>
        <CloseButton onPress={handleClose} style={styles.close} />
        <Text style={[type.screenTitle, { color: colors.paper }]}>{t("signInUnavailable")}</Text>
        <Text style={[type.bodySm, { color: colors.lilac, marginTop: spacing.sm }]}>
          This build is missing sign-in configuration. Sign-in is required to play.
        </Text>
      </View>
    );
  }

  return (
    <View style={styles.wrap}>
      <CloseButton onPress={handleClose} style={styles.close} />

      <Text style={[type.screenTitle, { color: colors.paper }]}>Sign in to play</Text>
      <Text style={[type.bodySm, { color: colors.lilac, marginTop: spacing.sm }]}>
        Keep streaks, friends, and recap on your account.
      </Text>

      <PrimaryButton
        label={t("continueGoogle")}
        variant="secondary"
        onPress={() => void onGoogle()}
        busy={busy}
        icon="logo-google"
        style={{ marginTop: spacing.lg }}
      />

      {error ? (
        <Text style={[type.bodySm, { color: colors.pink, marginTop: spacing.sm }]} accessibilityRole="alert">
          {error}
        </Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    flex: 1,
    backgroundColor: colors.ink,
    padding: spacing.margin,
    paddingTop: 56,
  },
  close: { alignSelf: "flex-end", padding: spacing.sm },
});
