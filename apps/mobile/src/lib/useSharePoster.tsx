import { useCallback, useEffect, useRef, useState } from "react";
import { Dimensions, Modal, StyleSheet, Text, View } from "react-native";
import { SharePoster, type SharePosterSpec } from "../components/SharePoster";
import { useLanguage } from "../context/LanguageContext";
import { colors } from "../theme/colors";
import { captureSharePoster } from "./sharePoster";
import { posterImageCount } from "./sharePosterSpec";

type Job = {
  spec: SharePosterSpec;
  fileName: string;
  needed: number;
  resolve: (uri: string) => void;
  reject: (err: unknown) => void;
};

/** Renders a share poster, snapshots it, then hands back a local PNG uri. */
export function useSharePoster() {
  const { t, fonts: ui } = useLanguage();
  const viewRef = useRef<View>(null);
  const jobRef = useRef<Job | null>(null);
  const settled = useRef(0);
  const capturing = useRef(false);
  const [job, setJob] = useState<Job | null>(null);

  const finish = useCallback(async () => {
    const current = jobRef.current;
    if (!current || capturing.current) return;
    capturing.current = true;
    try {
      const uri = await captureSharePoster(viewRef, current.fileName);
      current.resolve(uri);
    } catch (err) {
      current.reject(err);
    } finally {
      jobRef.current = null;
      capturing.current = false;
      setJob(null);
    }
  }, []);

  const maybeCapture = useCallback(() => {
    const current = jobRef.current;
    if (!current) return;
    if (settled.current < current.needed) return;
    void finish();
  }, [finish]);

  useEffect(() => {
    if (!job) return;
    const timer = setTimeout(() => {
      if (jobRef.current === job) void finish();
    }, 2400);
    return () => clearTimeout(timer);
  }, [job, finish]);

  const captureShareCard = useCallback((spec: SharePosterSpec, fileName: string) => {
    return new Promise<string>((resolve, reject) => {
      if (jobRef.current) {
        reject(new Error("Share card is already being prepared."));
        return;
      }
      settled.current = 0;
      const next: Job = {
        spec,
        fileName,
        needed: posterImageCount(spec),
        resolve,
        reject,
      };
      jobRef.current = next;
      setJob(next);
    });
  }, []);

  const screen = Dimensions.get("window").width;
  const width =
    job?.spec.kind === "moment"
      ? Math.min(300, screen - 36)
      : Math.min(340, screen - 28);

  const sharePoster = job ? (
    <Modal transparent visible animationType="fade" onRequestClose={() => undefined}>
      <View style={styles.overlay}>
        <Text style={[styles.preparing, { fontFamily: ui.body }]}>{t("preparingShare")}</Text>
        <SharePoster
          ref={viewRef}
          spec={job.spec}
          width={width}
          onLaidOut={() => {
            if (job.needed === 0) maybeCapture();
          }}
          onImageSettled={() => {
            settled.current += 1;
            maybeCapture();
          }}
        />
      </View>
    </Modal>
  ) : null;

  return { captureShareCard, sharePoster };
}

const styles = StyleSheet.create({
  overlay: {
    flex: 1,
    backgroundColor: "rgba(10, 6, 14, 0.82)",
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 14,
    gap: 16,
  },
  preparing: { color: colors.paper, fontSize: 14 },
});
