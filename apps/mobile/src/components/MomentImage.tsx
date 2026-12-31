import { memo, useEffect, useReducer } from "react";
import { Image, Linking, Pressable, StyleProp, StyleSheet, Text, View, ViewStyle } from "react-native";
import {
  CREDIT_GAP,
  CREDIT_LINE_HEIGHT,
  creditSummary,
  IMAGE_LOAD_TIMEOUT_MS,
  IMAGE_RETRY_DELAYS_MS,
  imageLoadReducer,
  imageMemory,
  initialLoadState,
  TILE,
  type CreditLink,
  type ImageAttribution,
  type ResolvedImage,
} from "../lib/momentImage";
import { feedSpec, radius } from "../theme/colors";

/** Localized wording for credit controls. */
export type CreditCopy = {
  /** Spoken before the credit, e.g. "Image credit". */
  label: string;
  hint: string;
  /** "{n} more" for credits that did not fit. */
  more: string;
  fontFamily?: string;
};

const DEFAULT_COPY: CreditCopy = { label: "Image credit", hint: "Shows the full credit and links", more: "+{n} more" };
/** Narrower frames stack the licence under the author. */
const STACK_BELOW = 200;

function startState(url: string) {
  return initialLoadState(url, imageMemory.isLoaded(url), imageMemory.hasFailed(url));
}

function openCredit(attribution: ImageAttribution, onPress?: (a: ImageAttribution) => void) {
  if (onPress) onPress(attribution);
  else {
    const url = attribution.sourceUrl ?? attribution.licenseUrl;
    if (url) void Linking.openURL(url).catch(() => undefined);
  }
}

export function spokenCredit(copy: CreditCopy, items: ImageAttribution[]): string {
  return `${copy.label}: ${items.map((a) => [a.author, a.license].filter(Boolean).join(", ")).join("; ")}`;
}

/** Author and licence on one line. Only the author is shortened, so the licence stays readable. */
function CreditLine({ author, license, color, fontFamily, stacked, keepAuthor }: {
  author?: string;
  license?: string;
  color: string;
  fontFamily?: string;
  stacked?: boolean;
  keepAuthor?: boolean;
}) {
  const style = [styles.creditText, { color }, fontFamily ? { fontFamily } : null];
  return (
    <View style={stacked ? styles.creditStack : styles.creditRow}>
      {author ? (
        <Text style={[style, keepAuthor ? styles.creditLicense : styles.creditAuthor]} numberOfLines={1} maxFontSizeMultiplier={TILE.maxFontScale}>
          {author}
        </Text>
      ) : null}
      {license ? (
        <Text
          style={[style, author && !keepAuthor ? styles.creditLicense : styles.creditAuthor, author && !stacked ? styles.creditGap : null]}
          numberOfLines={1}
          maxFontSizeMultiplier={TILE.maxFontScale}
        >
          {author && !stacked ? `· ${license}` : license}
        </Text>
      ) : null}
    </View>
  );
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
  /** Opens the full credit. Without it the source page opens directly. */
  onCreditPress?: (attribution: ImageAttribution) => void;
  creditCopy?: CreditCopy;
  /** Frame width, so a narrow picture can stack its credit. */
  frameWidth?: number;
  onFailed?: (url: string) => void;
};

function MomentImageView({ image, style, fallbackIcon, fallbackLabel, showCredit, onCreditPress, creditCopy = DEFAULT_COPY, frameWidth, onFailed }: Props) {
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
    if (state.status === "failed") onFailed?.(url);
  }, [state.status, url, onFailed]);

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

  const attribution = showCredit && state.status === "loaded" ? image.attribution : undefined;
  const actionable = Boolean(attribution && (onCreditPress || attribution.sourceUrl || attribution.licenseUrl));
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
      {attribution ? (
        <Pressable
          style={styles.credit}
          testID="moment-image-credit"
          disabled={!actionable}
          hitSlop={{ top: 14, left: 12, right: 0, bottom: 0 }}
          accessible
          accessibilityRole={onCreditPress ? "button" : actionable ? "link" : "text"}
          accessibilityState={{ disabled: false }}
          accessibilityLabel={spokenCredit(creditCopy, [attribution])}
          accessibilityHint={onCreditPress ? creditCopy.hint : undefined}
          onPress={() => openCredit(attribution, onCreditPress)}
        >
          <CreditLine
            author={attribution.author}
            license={attribution.license}
            color={feedSpec.lavender}
            fontFamily={creditCopy.fontFamily}
            stacked={frameWidth != null && frameWidth < STACK_BELOW}
          />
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
    a.image.alt === b.image.alt &&
    a.image.credit === b.image.credit &&
    a.image.sourceUrl === b.image.sourceUrl &&
    a.image.attribution?.licenseUrl === b.image.attribution?.licenseUrl &&
    a.image.attribution?.title === b.image.attribution?.title &&
    a.showCredit === b.showCredit &&
    a.onCreditPress === b.onCreditPress &&
    a.onFailed === b.onFailed &&
    a.frameWidth === b.frameWidth &&
    a.creditCopy?.label === b.creditCopy?.label &&
    a.creditCopy?.fontFamily === b.creditCopy?.fontFamily &&
    a.fallbackIcon === b.fallbackIcon &&
    a.fallbackLabel === b.fallbackLabel &&
    JSON.stringify(a.style) === JSON.stringify(b.style),
);

/**
 * Credits under a set of image tiles. `reserved` keeps the block's height when a
 * picture fails, so the card does not jump.
 */
export function MomentImageCredit({ links, reserved = links.length, onPress, copy = DEFAULT_COPY }: {
  links: CreditLink[];
  reserved?: number;
  onPress?: () => void;
  copy?: CreditCopy;
}) {
  const { shown, more, moreLicenses } = creditSummary(links);
  const minHeight = Math.min(reserved, 2) * CREDIT_LINE_HEIGHT;
  if (!links.length) return <View style={[styles.creditBlock, { minHeight }]} />;
  return (
    <Pressable
      style={[styles.creditBlock, { minHeight }]}
      testID="moment-image-credit"
      hitSlop={{ top: 6, bottom: 12, left: 8, right: 8 }}
      accessible
      accessibilityRole={onPress ? "button" : "link"}
      accessibilityLabel={spokenCredit(copy, links)}
      accessibilityHint={onPress ? copy.hint : undefined}
      onPress={() => (onPress ? onPress() : openCredit(links[0]))}
    >
      {shown.map((link) => (
        <CreditLine key={link.urls[0]} author={link.author} license={link.license} color={feedSpec.muted} fontFamily={copy.fontFamily} />
      ))}
      {more ? (
        <CreditLine
          author={copy.more.replace("{n}", String(more))}
          license={moreLicenses || undefined}
          keepAuthor
          color={feedSpec.muted}
          fontFamily={copy.fontFamily}
        />
      ) : null}
    </Pressable>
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
    backgroundColor: "rgba(26, 15, 46, 0.82)",
  },
  creditRow: { flexDirection: "row", justifyContent: "center", maxWidth: "100%" },
  creditStack: { alignItems: "flex-end", maxWidth: "100%" },
  creditText: { fontSize: 11, lineHeight: CREDIT_LINE_HEIGHT },
  creditAuthor: { flexShrink: 1, minWidth: 0 },
  creditLicense: { flexShrink: 0, maxWidth: "70%" },
  creditGap: { marginLeft: 4 },
  creditBlock: { marginTop: CREDIT_GAP, alignItems: "center", justifyContent: "center", alignSelf: "stretch" },
});
