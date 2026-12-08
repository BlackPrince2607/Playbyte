import { PermissionsAndroid, Platform } from "react-native";
import { api, getUserAccessToken, isApiError } from "../api";
import { capture } from "./analytics";

/** Lazy RN Firebase messaging API (absent in Expo Go). */
type MessagingApi = {
  (): {
    requestPermission: () => Promise<number>;
    registerDeviceForRemoteMessages: () => Promise<void>;
    getToken: () => Promise<string>;
    deleteToken: () => Promise<void>;
    onTokenRefresh: (listener: (token: string) => void) => () => void;
    onMessage: (listener: (message: {
      notification?: { title?: string; body?: string } | null;
      data?: Record<string, string> | null;
    }) => void) => () => void;
    setBackgroundMessageHandler: (handler: (message: unknown) => Promise<void>) => void;
  };
  AuthorizationStatus: {
    AUTHORIZED: number;
    PROVISIONAL: number;
  };
};

let messagingFactory: MessagingApi | null | undefined;

function getMessaging(): MessagingApi | null {
  if (messagingFactory !== undefined) return messagingFactory;
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    messagingFactory = require("@react-native-firebase/messaging").default as MessagingApi;
  } catch {
    messagingFactory = null;
  }
  return messagingFactory;
}

async function ensureAndroidPostNotifications(): Promise<boolean> {
  if (Platform.OS !== "android") return true;
  const apiLevel = typeof Platform.Version === "number" ? Platform.Version : 0;
  if (apiLevel < 33) return true;
  try {
    const result = await PermissionsAndroid.request(
      PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS,
    );
    return result === PermissionsAndroid.RESULTS.GRANTED;
  } catch {
    return false;
  }
}

/** Register FCM background handler once at process start (see index.ts). */
export function installFcmBackgroundHandler(): void {
  const messaging = getMessaging();
  if (!messaging) return;
  try {
    messaging().setBackgroundMessageHandler(async () => {
      /* data-only / display handled by system notification tray */
    });
  } catch {
    /* Expo Go / missing native module */
  }
}

/**
 * Show remote pushes while the app is foregrounded (system tray only covers background).
 * Safe to call once from MainShell after sign-in.
 */
export function startFcmForegroundListener(): () => void {
  const messaging = getMessaging();
  if (!messaging) return () => {};
  return messaging().onMessage((remoteMessage) => {
    void (async () => {
      try {
        // eslint-disable-next-line @typescript-eslint/no-require-imports
        const Notifications = require("expo-notifications") as typeof import("expo-notifications");
        const title = remoteMessage.notification?.title ?? "MAJA";
        const body = remoteMessage.notification?.body ?? "";
        if (!body && !title) return;
        await Notifications.scheduleNotificationAsync({
          content: {
            title,
            body,
            data: remoteMessage.data ?? {},
            sound: true,
          },
          trigger: null,
        });
      } catch {
        /* expo-notifications unavailable */
      }
    })();
  });
}

export async function requestFcmPermission(): Promise<boolean> {
  const messaging = getMessaging();
  if (!messaging) return false;
  try {
    const androidOk = await ensureAndroidPostNotifications();
    if (!androidOk) {
      capture("fcm_permission_denied", { platform: Platform.OS, reason: "android_post_notifications" });
      return false;
    }
    const authStatus = await messaging().requestPermission();
    const enabled =
      authStatus === messaging.AuthorizationStatus.AUTHORIZED ||
      authStatus === messaging.AuthorizationStatus.PROVISIONAL;
    capture(enabled ? "fcm_permission_granted" : "fcm_permission_denied", {
      platform: Platform.OS,
      status: authStatus,
    });
    return enabled;
  } catch {
    capture("fcm_permission_denied", { platform: Platform.OS, reason: "error" });
    return false;
  }
}

async function postToken(token: string): Promise<boolean> {
  if (!getUserAccessToken()) return false;
  try {
    await api("/v1/me/push-tokens", {
      method: "POST",
      body: JSON.stringify({
        platform: Platform.OS === "ios" ? "ios" : "android",
        token,
      }),
    });
    return true;
  } catch (e) {
    capture("fcm_token_register_failed", {
      reason: isApiError(e) ? e.code : "unknown",
    });
    return false;
  }
}

/** Fetch the native FCM registration token and store it on the signed-in account. */
export async function registerFcmPushToken(): Promise<string | null> {
  const messaging = getMessaging();
  if (!messaging) return null;
  try {
    if (Platform.OS === "ios") {
      await messaging().registerDeviceForRemoteMessages();
    }
    const token = await messaging().getToken();
    if (!token) return null;
    const ok = await postToken(token);
    if (ok) capture("fcm_token_registered", { platform: Platform.OS });
    return ok ? token : null;
  } catch {
    capture("fcm_token_register_failed", { reason: "get_token" });
    return null;
  }
}

/**
 * Ensure notification permission, then register the FCM token with the API.
 * Safe to call repeatedly when signed in.
 */
export async function ensureFcmPushRegistration(): Promise<void> {
  const messaging = getMessaging();
  if (!messaging) return;
  if (!getUserAccessToken()) return;
  const granted = await requestFcmPermission();
  if (!granted) return;
  await registerFcmPushToken();
}

/** Remove this device token from the account and clear the native FCM registration. */
export async function unregisterFcmPushToken(): Promise<void> {
  const messaging = getMessaging();
  if (!messaging) return;
  let token: string | null = null;
  try {
    token = await messaging().getToken();
  } catch {
    token = null;
  }
  if (token && getUserAccessToken()) {
    try {
      await api("/v1/me/push-tokens", {
        method: "DELETE",
        body: JSON.stringify({
          platform: Platform.OS === "ios" ? "ios" : "android",
          token,
        }),
      });
    } catch {
      /* best-effort — still clear local token */
    }
  }
  try {
    await messaging().deleteToken();
  } catch {
    /* Expo Go / missing native module */
  }
}

/** Subscribe to FCM token refresh; returns unsubscribe. */
export function startFcmTokenRefreshListener(): () => void {
  const messaging = getMessaging();
  if (!messaging) return () => {};
  return messaging().onTokenRefresh((token: string) => {
    void postToken(token);
  });
}
