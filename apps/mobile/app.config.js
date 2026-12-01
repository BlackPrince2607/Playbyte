const { withAndroidManifest } = require("@expo/config-plugins");

const FCM_CHANNEL_META = "com.google.firebase.messaging.default_notification_channel_id";
const FCM_DEFAULT_CHANNEL = "streak-reminders";

/**
 * expo-notifications and @react-native-firebase/messaging both declare
 * default_notification_channel_id; without tools:replace the manifest merger fails.
 */
function withFcmDefaultChannel(config) {
  return withAndroidManifest(config, (cfg) => {
    const manifest = cfg.modResults.manifest;
    manifest.$ = manifest.$ ?? {};
    if (!manifest.$["xmlns:tools"]) {
      manifest.$["xmlns:tools"] = "http://schemas.android.com/tools";
    }
    const app = manifest.application?.[0];
    if (!app) return cfg;
    app["meta-data"] = app["meta-data"] ?? [];
    const existing = app["meta-data"].find((m) => m.$?.["android:name"] === FCM_CHANNEL_META);
    if (existing) {
      existing.$["android:value"] = FCM_DEFAULT_CHANNEL;
      existing.$["tools:replace"] = "android:value";
    } else {
      app["meta-data"].push({
        $: {
          "android:name": FCM_CHANNEL_META,
          "android:value": FCM_DEFAULT_CHANNEL,
          "tools:replace": "android:value",
        },
      });
    }
    return cfg;
  });
}

/**
 * Extends app.json. Internal preview APKs are sideloaded onto real phones, so they ship arm64-v8a
 * only instead of a universal 4-ABI APK. Production uses an AAB, where Play splits per ABI itself.
 *
 * The Meta (Facebook) SDK plugin is only applied when EXPO_PUBLIC_FACEBOOK_APP_ID and
 * FACEBOOK_CLIENT_TOKEN are set, because its prebuild step fails without an app ID.
 *
 * Friend invite links (https://<api host>/add/<code>) open the app directly. The backend serves the
 * matching /.well-known/assetlinks.json, which must list the signing key's SHA-256 fingerprint.
 */
module.exports = ({ config }) => {
  let plugins = [...(config.plugins ?? [])];
  let android = config.android ?? {};

  if (!plugins.includes("expo-localization")) {
    plugins.push("expo-localization");
  }
  plugins.push(withFcmDefaultChannel);
  // Image + caption shares (result / moment cards) need EXTRA_TEXT alongside the PNG.
  // Plugin requires props — bare "react-native-share" crashes on props.android.
  const hasSharePlugin = plugins.some((p) => (Array.isArray(p) ? p[0] : p) === "react-native-share");
  if (!hasSharePlugin) {
    plugins.push(["react-native-share", { ios: [], android: [] }]);
  }

  const inviteHost = hostOf(process.env.EXPO_PUBLIC_API_URL);
  if (inviteHost) {
    android = {
      ...android,
      intentFilters: [
        ...(android.intentFilters ?? []),
        {
          action: "VIEW",
          autoVerify: true,
          data: [{ scheme: "https", host: inviteHost, pathPrefix: "/add/" }],
          category: ["BROWSABLE", "DEFAULT"],
        },
      ],
    };
  }

  const facebookAppId = process.env.EXPO_PUBLIC_FACEBOOK_APP_ID?.trim();
  // Prefer the EAS secret; fall back to the Expo-public copy so local/dev prebuild works too.
  const facebookClientToken =
    process.env.FACEBOOK_CLIENT_TOKEN?.trim() || process.env.EXPO_PUBLIC_FACEBOOK_CLIENT_TOKEN?.trim();
  if (facebookAppId && facebookClientToken) {
    plugins = [
      ...plugins,
      [
        "react-native-fbsdk-next",
        {
          appID: facebookAppId,
          clientToken: facebookClientToken,
          displayName: config.name,
          scheme: `fb${facebookAppId}`,
          advertiserIDCollectionEnabled: true,
          autoLogAppEventsEnabled: true,
          isAutoInitEnabled: true,
          iosUserTrackingPermission: false,
        },
      ],
    ];
  }

  if (process.env.EAS_BUILD_PROFILE === "preview") {
    plugins = plugins.map((plugin) => {
      const name = Array.isArray(plugin) ? plugin[0] : plugin;
      if (name !== "expo-build-properties") return plugin;
      const options = (Array.isArray(plugin) && plugin[1]) || {};
      return ["expo-build-properties", { ...options, android: { ...options.android, buildArchs: ["arm64-v8a"] } }];
    });
  }

  return { ...config, android, plugins };
};

function hostOf(url) {
  try {
    const { protocol, hostname } = new URL(url ?? "");
    return protocol === "https:" && hostname !== "localhost" ? hostname : null;
  } catch {
    return null;
  }
}
