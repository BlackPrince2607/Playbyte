"use client";

import Link from "next/link";

export function SectionTabs({
  label,
  tabs,
  active,
}: {
  label: string;
  tabs: { href: string; id: string; label: string }[];
  active: string;
}) {
  return (
    <nav className="mb-5 flex flex-wrap gap-1 border-b border-line" aria-label={label}>
      {tabs.map((tab) => (
        <Link
          key={tab.id}
          href={tab.href}
          aria-current={active === tab.id ? "page" : undefined}
          className={`-mb-px border-b-2 px-3 py-2 text-sm ${
            active === tab.id
              ? "border-pink font-semibold text-paper"
              : "border-transparent text-lilac hover:text-paper"
          }`}
        >
          {tab.label}
        </Link>
      ))}
    </nav>
  );
}
