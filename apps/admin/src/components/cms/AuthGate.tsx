"use client";

import { usePathname } from "next/navigation";
import { createContext, FormEvent, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { MajaLogo } from "@/components/MajaLogo";
import { api } from "@/lib/api";
import { CmsSession } from "@/lib/cms";

type AuthState = {
  session: CmsSession | null;
  email: string | null;
  signOut: () => Promise<void>;
};

const AuthContext = createContext<AuthState>({ session: null, email: null, signOut: async () => {} });

export function useAdmin() {
  return useContext(AuthContext);
}

const PUBLIC_PATHS = ["/privacy", "/data-deletion"];
const ADMIN_KEY_STORAGE = "maja_admin_key";

export function AuthGate({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const isPublic = PUBLIC_PATHS.some((path) => pathname?.startsWith(path));
  const [session, setSession] = useState<CmsSession | null>(null);
  const [checking, setChecking] = useState(true);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");

  const verify = useCallback(async () => {
    const data = (await api("/v1/admin/cms/session")) as CmsSession;
    setSession(data);
  }, []);

  useEffect(() => {
    if (isPublic) {
      setChecking(false);
      return;
    }
    (async () => {
      try {
        if (localStorage.getItem(ADMIN_KEY_STORAGE)) {
          await verify();
        }
      } catch (err) {
        localStorage.removeItem(ADMIN_KEY_STORAGE);
        setError(err instanceof Error && err.message !== "Admin access required." ? err.message : "");
      } finally {
        setChecking(false);
      }
    })();
  }, [isPublic, verify]);

  useEffect(() => {
    if (session) setChecking(false);
  }, [session]);

  async function keyLogin(event: FormEvent) {
    event.preventDefault();
    setError("");
    localStorage.setItem(ADMIN_KEY_STORAGE, password);
    try {
      await verify();
      setPassword("");
    } catch (err) {
      localStorage.removeItem(ADMIN_KEY_STORAGE);
      setError(err instanceof Error ? err.message : "Invalid password");
    }
  }

  async function signOut() {
    localStorage.removeItem(ADMIN_KEY_STORAGE);
    setSession(null);
  }

  if (isPublic) return <>{children}</>;

  if (checking) {
    return (
      <main className="flex min-h-screen items-center justify-center" aria-busy="true">
        <div className="flex flex-col items-center gap-4">
          <MajaLogo />
          <p className="text-sm text-lilac">Checking your session…</p>
        </div>
      </main>
    );
  }

  if (!session) {
    return (
      <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-6 p-8">
        <MajaLogo />
        <div>
          <h1 className="font-display text-2xl font-bold">Editorial CMS</h1>
          <p className="mt-2 text-sm text-lilac">Internal content review and monitoring. Enter the CMS password.</p>
        </div>
        <form onSubmit={keyLogin} className="flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-sm text-lilac">
            Password
            <input
              className="rounded-xl border border-line bg-card px-4 py-3 text-paper outline-none focus:border-pink"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          <button className="rounded-xl bg-pink py-3 font-display font-bold text-ink">Sign in</button>
        </form>
        {error ? (
          <p className="text-sm text-pink-soft" role="alert">
            {error}
          </p>
        ) : null}
      </main>
    );
  }

  return <AuthContext.Provider value={{ session, email: null, signOut }}>{children}</AuthContext.Provider>;
}
