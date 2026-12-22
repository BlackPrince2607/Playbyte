import { createSupabaseBrowserClient, isSupabaseConfigured } from "./supabase";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function isProductionEnv() {
  return process.env.NEXT_PUBLIC_APP_ENV === "production";
}

async function authHeaders(): Promise<Record<string, string>> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (isSupabaseConfigured()) {
    const { data } = await createSupabaseBrowserClient().auth.getSession();
    if (data.session?.access_token) {
      headers.Authorization = `Bearer ${data.session.access_token}`;
      return headers;
    }
  }
  if (!isProductionEnv() && typeof window !== "undefined") {
    const key = localStorage.getItem("maja_admin_key");
    if (key) headers["X-Admin-Key"] = key;
  }
  return headers;
}

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function api(path: string, init: RequestInit = {}) {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      ...(await authHeaders()),
      ...(init.headers ?? {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const body = data as { message?: string; code?: string; detail?: unknown };
    const message =
      body.message ??
      (Array.isArray(body.detail) ? "The request contains invalid fields." : undefined) ??
      res.statusText;
    throw new ApiError(message, res.status, body.code ?? "error");
  }
  return data;
}

export function cmsPath(path: string, params: Record<string, string | number | null | undefined> = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") query.set(key, String(value));
  }
  const suffix = query.toString();
  return `/v1/admin/cms${path}${suffix ? `?${suffix}` : ""}`;
}
