// Per-weight subpath imports: the package root requires every weight's .ttf and bundles ~8 MB of unused fonts.
import { Inter_400Regular } from "@expo-google-fonts/inter/400Regular";
import { Inter_500Medium } from "@expo-google-fonts/inter/500Medium";
import { Inter_700Bold } from "@expo-google-fonts/inter/700Bold";
import { JetBrainsMono_500Medium } from "@expo-google-fonts/jetbrains-mono/500Medium";
import { NotoSansDevanagari_400Regular } from "@expo-google-fonts/noto-sans-devanagari/400Regular";
import { NotoSansDevanagari_500Medium } from "@expo-google-fonts/noto-sans-devanagari/500Medium";
import { NotoSansDevanagari_700Bold } from "@expo-google-fonts/noto-sans-devanagari/700Bold";
import { SpaceGrotesk_500Medium } from "@expo-google-fonts/space-grotesk/500Medium";
import { SpaceGrotesk_600SemiBold } from "@expo-google-fonts/space-grotesk/600SemiBold";
import { SpaceGrotesk_700Bold } from "@expo-google-fonts/space-grotesk/700Bold";
import { NotoSansDevanagari_600SemiBold } from "@expo-google-fonts/noto-sans-devanagari/600SemiBold";
import { useFonts } from "expo-font";
import { StatusBar } from "expo-status-bar";
import { PostHogProvider } from "posthog-react-native";
import { useEffect, useState, type ReactNode } from "react";
import { ActivityIndicator, View } from "react-native";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { setMusicScene, startSound } from "./src/audio/sound";
import { ErrorBoundary } from "./src/components/ErrorBoundary";
import { ForceUpdateGate } from "./src/components/ForceUpdateGate";
import { AppProvider } from "./src/context/AppContext";
import { AuthProvider } from "./src/context/AuthContext";
import { LanguageProvider } from "./src/context/LanguageContext";
import { getPostHog } from "./src/lib/analytics";
import { runUpgradeMigration } from "./src/lib/appUpgrade";
import { initMetaSdk } from "./src/lib/metaSdk";
import MainShell from "./src/MainShell";
import { colors } from "./src/theme/colors";

function AnalyticsRoot({ children }: { children: ReactNode }) {
  const client = getPostHog();
  if (!client) return <>{children}</>;
  return (
    <PostHogProvider client={client} autocapture={false}>
      {children}
    </PostHogProvider>
  );
}

export default function App() {
  const [migrated, setMigrated] = useState(false);

  useEffect(() => {
    // Defer Meta until after first paint so Android FacebookInitProvider can finish
    // sdkInitialize before react-native-fbsdk-next is required (see metaSdk.ts).
    const t = setTimeout(() => {
      void initMetaSdk();
    }, 0);
    setMusicScene("home");
    void startSound();
    return () => clearTimeout(t);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void runUpgradeMigration()
      .catch(() => ({ upgraded: false }))
      .finally(() => {
        if (!cancelled) setMigrated(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const [loaded, error] = useFonts({
    SpaceGrotesk_500Medium,
    SpaceGrotesk_600SemiBold,
    SpaceGrotesk_700Bold,
    NotoSansDevanagari_600SemiBold,
    Inter_400Regular,
    Inter_500Medium,
    Inter_700Bold,
    JetBrainsMono_500Medium,
    NotoSansDevanagari_400Regular,
    NotoSansDevanagari_500Medium,
    NotoSansDevanagari_700Bold,
  });

  // Don't block forever if font download fails on a flaky network.
  // Wait for upgrade cache migration before AppProvider reads disk snapshots.
  if ((!loaded && !error) || !migrated) {
    return (
      <View style={{ flex: 1, backgroundColor: colors.ink, alignItems: "center", justifyContent: "center" }}>
        <ActivityIndicator color={colors.lime} />
      </View>
    );
  }

  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <ErrorBoundary>
        <AnalyticsRoot>
          <LanguageProvider>
            <ForceUpdateGate>
              <AuthProvider>
                <AppProvider>
                  <StatusBar style="light" />
                  <MainShell />
                </AppProvider>
              </AuthProvider>
            </ForceUpdateGate>
          </LanguageProvider>
        </AnalyticsRoot>
      </ErrorBoundary>
    </GestureHandlerRootView>
  );
}
