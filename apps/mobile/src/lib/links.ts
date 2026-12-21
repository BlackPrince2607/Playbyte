export const SUPPORT_EMAIL = process.env.EXPO_PUBLIC_SUPPORT_EMAIL?.trim() || "support@maja.app";

/** Support phone shown in Settings. Override with EXPO_PUBLIC_SUPPORT_PHONE if needed. */
export const SUPPORT_PHONE = process.env.EXPO_PUBLIC_SUPPORT_PHONE?.trim() || "9131119711";

/** Android package / Play Store listing id (matches app.json android.package). */
export const ANDROID_PACKAGE = "app.maja.mobile";

export const PLAY_STORE_URL = `https://play.google.com/store/apps/details?id=${ANDROID_PACKAGE}`;

/** Community WhatsApp group invite. Override with EXPO_PUBLIC_WHATSAPP_GROUP_URL if needed. */
export const WHATSAPP_GROUP_URL =
  process.env.EXPO_PUBLIC_WHATSAPP_GROUP_URL?.trim() ||
  "https://chat.whatsapp.com/JWG7SVjTIUtAUOxwrUa8F3?mode=gi_t";

/** Link included in invite / score shares. Override with EXPO_PUBLIC_APP_SHARE_URL if needed. */
export const APP_SHARE_URL = process.env.EXPO_PUBLIC_APP_SHARE_URL?.trim() || PLAY_STORE_URL;

export type LegalLinks = { privacy: string; dataDeletion: string } | null;

/** Public legal pages are served by the production API. admin.maja.app does not host them. */
export const DEFAULT_LEGAL_BASE_URL = "https://majaa-production.up.railway.app";

/** The privacy and account-deletion pages. An invalid override hides the links. */
export function legalLinks(base: string | undefined = process.env.EXPO_PUBLIC_LEGAL_BASE_URL): LegalLinks {
  const configured = base?.trim().replace(/\/+$/, "");
  if (configured && !/^https?:\/\//.test(configured)) return null;
  const root = configured || DEFAULT_LEGAL_BASE_URL;
  return { privacy: `${root}/privacy`, dataDeletion: `${root}/data-deletion` };
}

export function supportMailto(subject: string, body = "", email = SUPPORT_EMAIL): string {
  return `mailto:${email}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}

export function supportTel(phone = SUPPORT_PHONE): string {
  const digits = phone.replace(/\D/g, "");
  const e164 = digits.length === 10 ? `+91${digits}` : `+${digits}`;
  return `tel:${e164}`;
}
