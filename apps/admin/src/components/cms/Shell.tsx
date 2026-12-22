"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ReactNode, useState } from "react";
import { MajaLogo } from "@/components/MajaLogo";
import { useAdmin } from "@/components/cms/AuthGate";

const NAV = [
  { href: "/", label: "Overview", icon: "◫", match: ["/"] },
  { href: "/library", label: "Content", icon: "▤", match: ["/library", "/editorial"] },
  { href: "/review", label: "Review", icon: "✓", match: ["/review"] },
  { href: "/generation", label: "Generation", icon: "↻", match: ["/generation"] },
  { href: "/insights", label: "Insights & Audits", icon: "∿", match: ["/insights", "/quality", "/audits"] },
];

export function Shell({
  title,
  subtitle,
  actions,
  children,
}: {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const { session, email, signOut } = useAdmin();
  const [open, setOpen] = useState(false);

  const nav = (
    <nav className="flex flex-col gap-1" aria-label="CMS sections">
      {NAV.map((item) => {
        const active = item.match.some((prefix) =>
          prefix === "/" ? pathname === "/" : Boolean(pathname?.startsWith(prefix)),
        );
        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={() => setOpen(false)}
            aria-current={active ? "page" : undefined}
            className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition ${
              active ? "bg-pink font-semibold text-ink" : "text-lilac hover:bg-card-alt hover:text-paper"
            }`}
          >
            <span className="w-5 text-center font-mono" aria-hidden>
              {item.icon}
            </span>
            {item.label}
          </Link>
        );
      })}
    </nav>
  );

  return (
    <div className="min-h-screen lg:flex">
      <aside className="hidden w-56 shrink-0 flex-col border-r border-line bg-card/60 p-3 lg:sticky lg:top-0 lg:flex lg:h-screen">
        <div className="px-2 py-2">
          <MajaLogo />
          <p className="mt-1 text-[11px] uppercase tracking-wider text-lilac">Editorial Control Centre</p>
        </div>
        <div className="mt-3 flex-1">{nav}</div>
        <AccountBlock label={session?.label} email={email} role={session?.role} onSignOut={signOut} />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between border-b border-line px-4 py-3 lg:hidden">
          <MajaLogo size="sm" />
          <button
            type="button"
            className="rounded-lg border border-line px-3 py-1.5 text-sm"
            onClick={() => setOpen((value) => !value)}
            aria-expanded={open}
          >
            Menu
          </button>
        </header>
        {open ? (
          <div className="border-b border-line bg-card p-4 lg:hidden">
            {nav}
            <div className="mt-4">
              <AccountBlock label={session?.label} email={email} role={session?.role} onSignOut={signOut} />
            </div>
          </div>
        ) : null}
        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
            <div>
              <h1 className="font-display text-2xl font-bold">{title}</h1>
              {subtitle ? <p className="mt-1 max-w-3xl text-sm text-lilac">{subtitle}</p> : null}
            </div>
            {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
          </div>
          {children}
        </main>
      </div>
    </div>
  );
}

function AccountBlock({
  label,
  email,
  role,
  onSignOut,
}: {
  label?: string;
  email: string | null;
  role?: string;
  onSignOut: () => Promise<void>;
}) {
  return (
    <div className="rounded-xl border border-line bg-card p-3 text-sm">
      <p className="truncate font-medium">{email ?? label ?? "Admin"}</p>
      <p className="mt-0.5 font-mono text-[11px] uppercase tracking-wider text-lilac">Role: {role ?? "—"}</p>
      <button type="button" onClick={() => void onSignOut()} className="mt-2 text-xs text-lilac underline hover:text-paper">
        Sign out
      </button>
    </div>
  );
}
