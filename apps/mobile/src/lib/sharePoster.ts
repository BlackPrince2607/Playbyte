import { Directory, File, Paths } from "expo-file-system";
import { Platform, type View } from "react-native";
import type { RefObject } from "react";

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Snapshot a laid-out share poster to a local PNG.
 * Skia is already in the native build, so this does not need a new capture module.
 */
export async function captureSharePoster(
  viewRef: RefObject<View | null>,
  fileName: string,
): Promise<string> {
  if (Platform.OS === "web") {
    throw new Error("Share image capture is unavailable.");
  }
  // One frame so fonts, percent bars, and just-settled images are painted.
  await wait(80);
  const { makeImageFromView } = await import("@shopify/react-native-skia");
  const image = await makeImageFromView(viewRef);
  if (!image) throw new Error("Could not prepare the share image.");
  const bytes = image.encodeToBytes();
  if (!bytes?.byteLength) throw new Error("Could not prepare the share image.");

  const dir = new Directory(Paths.cache, "share-cards");
  dir.create({ intermediates: true, idempotent: true });
  const safeName = fileName.replace(/[^a-zA-Z0-9._-]/g, "_");
  const file = new File(dir, safeName);
  file.write(bytes);
  return file.uri;
}
