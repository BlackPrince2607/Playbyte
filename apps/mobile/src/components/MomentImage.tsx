import { memo, useEffect, useReducer } from "react";
import { Image, Linking, Pressable, StyleProp, StyleSheet, Text, View, ViewStyle } from "react-native";
import {
  IMAGE_LOAD_TIMEOUT_MS,
  IMAGE_RETRY_DELAYS_MS,
  imageLoadReducer,
  imageMemory,
  initialLoadState,
  type CreditLink,
  type ResolvedImage,
} from "../lib/momentImage";
import { feedSpec, radius } from "../theme/colors";

function startState(url: string) {
  return initialLoadState(url, imageMemory.isLoaded(url), imageMemory.hasFailed(url));
}

/** Deliberate stand-in when a card's picture is missing or cannot load. */
export function MomentImageFallback({ icon, label, style }: { icon: string; label?: string; style?: StyleProp<ViewStyle> }) {
  return (
    <View
      style={[styles.frame, styles.fallback, style]}
      accessible={Boolean(label)}
      accessibilityLabel={label}
      importantForAccessibility={label ? "yes" : "no-hide-descendants"}
      testID="moment-image-fallback"
    >
      <Text style={styles.icon}>{icon}</Text>
      {label ? (
        <Text style={styles.fallbackLabel} numberOfLines={1}>
          {label}
        </Text>
      ) : null}
    </View>
  );
}

type Props = {
  image: ResolvedImage;
  style?: StyleProp<ViewStyle>;
  fallbackIcon: string;
  fallbackLabel?: string;
  /** Show the attribution over the picture. */
  showCredit?: boolean;
};

function MomentImageView({ image, style, fallbackIcon, fallbackLabel, showCredit }: Props) {
  const { url } = image;
  const [stored, dispatch] = useReducer(imageLoadReducer, url, startState);
  // Never paint another URL's state, even for one frame.
  const state = stored.url === url ? stored : startState(url);

  useEffect(() => {
    if (stored.url !== url) {
      dispatch({ type: "reset", url, cached: imageMemory.isLoaded(url), failed: imageMemory.hasFailed(url) });
    }
  }, [stored.url, url]);

  useEffect(() => {
    if (state.status === "retrying") {
      const id = setTimeout(() => dispatch({ type: "retry", url }), IMAGE_RETRY_DELAYS_MS[state.attempt] ?? 1000);
      return () => clearTimeout(id);
    }
    if (state.status === "loading") {
      const id = setTimeout(() => {
        if (state.attempt >= IMAGE_RETRY_DELAYS_MS.length) imageMemory.markFailed(url);
        dispatch({ type: "error", url });
      }, IMAGE_LOAD_TIMEOUT_MS);
      return () => clearTimeout(id);
    }
    return undefined;
  }, [state.status, state.attempt, url]);

  if (state.status === "failed") return <MomentImageFallback icon={fallbackIcon} label={fallbackLabel} style={style} />;

  const credit = showCredit && state.status === "loaded" ? image.credit : undefined;
  return (
    <View style={[styles.frame, style]} testID="moment-image">
      {state.status !== "retrying" ? (
        <Image
          key={`${url}#${state.attempt}`}
          source={{ uri: url, cache: "force-cache" }}
          style={StyleSheet.absoluteFill}
          resizeMode={image.fit}
          resizeMethod="resize"
          fadeDuration={imageMemory.isLoaded(url) ? 0 : 150}
          accessible={Boolean(image.alt)}
          accessibilityRole="image"
          accessibilityLabel={image.alt}
          onLoad={() => {
            imageMemory.markLoaded(url);
            dispatch({ type: "load", url });
          }}
          onError={() => {
            if (state.attempt >= IMAGE_RETRY_DELAYS_MS.length) imageMemory.markFailed(url);
            dispatch({ type: "error", url });
          }}
        />
      ) : null}
      {credit ? (
        <Pressable
          style={styles.credit}
          disabled={!image.sourceUrl}
          hitSlop={6}
          accessibilityRole={image.sourceUrl ? "link" : "text"}
          accessibilityLabel={credit}
          onPress={() => {
            if (image.sourceUrl) void Linking.openURL(image.sourceUrl).catch(() => undefined);
          }}
        >
          <Text style={styles.creditText} numberOfLines={1}>
            {credit}
          </Text>
        </Pressable>
      ) : null}
    </View>
  );
}

export const MomentImage = memo(
  MomentImageView,
  (a, b) =>
    a.image.url === b.image.url &&
    a.image.fit === b.image.fit &&
    a.image.credit === b.image.credit &&
    a.showCredit === b.showCredit &&
    a.fallbackIcon === b.fallbackIcon &&
    a.fallbackLabel === b.fallbackLabel &&
    JSON.stringify(a.style) === JSON.stringify(b.style),
);

export function MomentImageCredit({ links }: { links: CreditLink[] }) {
  return (
    <Text style={styles.creditLine} numberOfLines={2}>
      {links.map(({ credit, sourceUrl }, i) => (
        <Text
          key={credit}
          accessibilityRole={sourceUrl ? "link" : "text"}
          onPress={sourceUrl ? () => void Linking.openURL(sourceUrl).catch(() => undefined) : undefined}
        >
          {i ? ` / ${credit}` : credit}
        </Text>
      ))}
    </Text>
  );
}

const styles = StyleSheet.create({
  frame: { overflow: "hidden", borderRadius: radius.md, backgroundColor: feedSpec.well },
  fallback: {
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
    borderWidth: 1,
    borderColor: feedSpec.wellBorder,
    paddingHorizontal: 8,
  },
  icon: { fontSize: 28, lineHeight: 36 },
  fallbackLabel: { color: feedSpec.muted, fontSize: 12, lineHeight: 16, textAlign: "center" },
  credit: {
    position: "absolute",
    right: 0,
    bottom: 0,
    maxWidth: "100%",
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderTopLeftRadius: radius.sm,
    backgroundColor: "rgba(26, 15, 46, 0.72)",
  },
  creditText: { color: feedSpec.lavender, fontSize: 9, lineHeight: 12 },
  creditLine: { color: feedSpec.muted, fontSize: 10, lineHeight: 14, textAlign: "center", marginTop: 6 },
});
