"use client";

import { usePathname } from "next/navigation";
import { createContext, FormEvent, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { MajaLogo } from "@/components/MajaLogo";
import { api, isProductionEnv } from "@/lib/api";
import { CmsSession } from "@/lib/cms";
import { createSupabaseBrowserClient, isSupabaseConfigured } from "@/lib/supabase";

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

export function AuthGate({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const isPublic = PUBLIC_PATHS.some((path) => pathname?.startsWith(path));
  const [session, setSession] = useState<CmsSession | null>(null);
  const [email, setUserEmail] = useState<string | null>(null);
  const [checking, setChecking] = useState(true);
  const [formEmail, setFormEmail] = useState("");
  const [password, setPassword] = useState("");
  const [devKey, setDevKey] = useState("");
  const [showDevLogin, setShowDevLogin] = useState(false);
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
        if (isSupabaseConfigured()) {
          const sb = createSupabaseBrowserClient();
          const { data } = await sb.auth.getSession();
          if (data.session) {
            setUserEmail(data.session.user.email ?? null);
            await verify();
            return;
          }
        }
        if (!isProductionEnv() && localStorage.getItem("maja_admin_key")) {
          await verify();
        }
      } catch (err) {
        localStorage.removeItem("maja_admin_key");
        setError(err instanceof Error && err.message !== "Admin access required." ? err.message : "");
      } finally {
        setChecking(false);
      }
    })();
  }, [isPublic, verify]);

  useEffect(() => {
    if (session) setChecking(false);
  }, [session]);

  async function supabaseLogin(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      const sb = createSupabaseBrowserClient();
      const { data, error: authErr } = await sb.auth.signInWithPassword({ email: formEmail, password });
      if (authErr) throw authErr;
      await verify();
      setUserEmail(data.user?.email ?? null);
    } catch (err) {
      if (isSupabaseConfigured()) {
        await createSupabaseBrowserClient().auth.signOut();
      }
      setError(err instanceof Error ? err.message : "Sign in failed");
    }
  }

  async function devLogin(event: FormEvent) {
    event.preventDefault();
    localStorage.setItem("maja_admin_key", devKey);
    try {
      await verify();
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid API key");
      localStorage.removeItem("maja_admin_key");
    }
  }

  async function signOut() {
    if (isSupabaseConfigured()) {
      await createSupabaseBrowserClient().auth.signOut();
    }
    localStorage.removeItem("maja_admin_key");
    setSession(null);
    setUserEmail(null);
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
          <p className="mt-2 text-sm text-lilac">
            Internal content review and monitoring. Sign in with a Supabase account listed in{" "}
            <code className="font-mono text-paper">admin_users</code>.
          </p>
        </div>
        {isSupabaseConfigured() ? (
          <form onSubmit={supabaseLogin} className="flex flex-col gap-3">
            <label className="flex flex-col gap-1 text-sm text-lilac">
              Email
              <input
                className="rounded-xl border border-line bg-card px-4 py-3 text-paper outline-none focus:border-pink"
                type="email"
                autoComplete="username"
                value={formEmail}
                onChange={(e) => setFormEmail(e.target.value)}
                required
              />
            </label>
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
        ) : (
          <p className="rounded-xl bg-card-alt p-4 text-sm text-lilac">
            Set <code className="font-mono text-paper">NEXT_PUBLIC_SUPABASE_URL</code> and{" "}
            <code className="font-mono text-paper">NEXT_PUBLIC_SUPABASE_ANON_KEY</code> in your env.
          </p>
        )}
        {!isProductionEnv() ? (
          <button
            type="button"
            className="text-left text-xs text-lilac underline"
            onClick={() => setShowDevLogin((value) => !value)}
          >
            {showDevLogin ? "Hide" : "Show"} developer API key login
          </button>
        ) : null}
        {!isProductionEnv() && showDevLogin ? (
          <form onSubmit={devLogin} className="flex flex-col gap-3 rounded-2xl border border-line bg-card p-4">
            <input
              className="rounded-xl bg-card-alt px-4 py-3 font-mono text-sm outline-none"
              placeholder="ADMIN_API_KEY"
              type="password"
              value={devKey}
              onChange={(e) => setDevKey(e.target.value)}
            />
            <button className="rounded-xl border border-line py-2 text-sm text-lilac">Use API key</button>
          </form>
        ) : null}
        {error ? (
          <p className="text-sm text-pink-soft" role="alert">
            {error}
          </p>
        ) : null}
      </main>
    );
  }

  return <AuthContext.Provider value={{ session, email, signOut }}>{children}</AuthContext.Provider>;
}
