import { applicationId } from "expo-application";
import { useState } from "react";
import { Image, Pressable, StyleSheet, Text, View } from "react-native";
import { WebView } from "react-native-webview";
import { colors, radius } from "../../theme/colors";

type Props = {
  videoId: string;
  active: boolean;
  inputEnabled: boolean;
};

export function TrailerPlayer(props: Props) {
  // Swiping away unmounts the player; returning requires a new tap, as does a new video.
  return <Trailer key={`${props.videoId}:${props.active}`} {...props} />;
}

function Trailer({ videoId, active, inputEnabled }: Props) {
  const [playing, setPlaying] = useState(false);
  const thumb = `https://img.youtube.com/vi/${videoId}/hqdefault.jpg`;

  if (playing && active && applicationId) {
    const embed = `https://www.youtube.com/embed/${videoId}?playsinline=1&rel=0&autoplay=1`;
    return (
      <View style={styles.frame}>
        <WebView
          source={{ uri: embed, headers: { Referer: `https://${applicationId.toLowerCase()}` } }}
          style={styles.video}
          allowsInlineMediaPlayback
          mediaPlaybackRequiresUserAction={false}
          javaScriptEnabled
          onError={() => setPlaying(false)}
        />
      </View>
    );
  }

  return (
    <Pressable
      style={styles.frame}
      disabled={!active || !inputEnabled || !applicationId}
      onPress={() => setPlaying(true)}
      accessibilityRole="button"
      accessibilityLabel="Play trailer"
    >
      <Image source={{ uri: thumb }} style={styles.video} resizeMode="cover" />
      <View style={styles.play}>
        <Text style={styles.playMark}>▶</Text>
      </View>
      <View style={styles.badge}>
        <Text style={styles.badgeText}>TRAILER</Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  frame: {
    width: "100%",
    height: 168,
    borderRadius: radius.md,
    overflow: "hidden",
    backgroundColor: colors.ink,
    marginTop: 4,
    marginBottom: 10,
  },
  video: { width: "100%", height: "100%" },
  play: {
    position: "absolute",
    alignSelf: "center",
    top: 62,
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: "rgba(21,14,43,0.72)",
    alignItems: "center",
    justifyContent: "center",
  },
  playMark: { color: colors.paper, fontSize: 16, marginLeft: 2 },
  badge: {
    position: "absolute",
    top: 8,
    left: 8,
    backgroundColor: colors.lime,
    borderRadius: 6,
    paddingHorizontal: 6,
    paddingVertical: 2,
  },
  badgeText: { color: colors.ink, fontSize: 10, fontWeight: "800" },
});
