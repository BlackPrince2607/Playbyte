"use client";

import { ReactNode, useEffect, useState } from "react";

export function Panel({
  title,
  description,
  actions,
  children,
  className = "",
}: {
  title?: string;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-2xl border border-line bg-card p-5 ${className}`}>
      {title || actions ? (
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            {title ? <h2 className="font-display text-lg font-bold">{title}</h2> : null}
            {description ? <p className="mt-0.5 text-xs text-lilac">{description}</p> : null}
          </div>
          {actions}
        </div>
      ) : null}
      {children}
    </section>
  );
}

export function Stat({
  label,
  value,
  hint,
  tone = "default",
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: "default" | "good" | "warn" | "bad" | "accent";
}) {
  const tones = {
    default: "text-paper",
    good: "text-lime",
    warn: "text-amber-300",
    bad: "text-pink-soft",
    accent: "text-pink",
  };
  return (
    <div className="rounded-2xl border border-line bg-card p-4">
      <p className="font-mono text-[11px] uppercase tracking-wider text-lilac">{label}</p>
      <p className={`mt-2 font-display text-3xl font-bold ${tones[tone]}`}>{value}</p>
      {hint ? <p className="mt-1 text-xs text-lilac">{hint}</p> : null}
    </div>
  );
}

const STATUS_STYLES: Record<string, string> = {
  published: "bg-lime/15 text-lime",
  live: "bg-lime/15 text-lime",
  approved: "bg-lime/15 text-lime",
  completed: "bg-lime/15 text-lime",
  pending: "bg-amber-300/15 text-amber-200",
  queued: "bg-amber-300/15 text-amber-200",
  processing: "bg-sky-300/15 text-sky-200",
  running: "bg-sky-300/15 text-sky-200",
  in_progress: "bg-sky-300/15 text-sky-200",
  open: "bg-amber-300/15 text-amber-200",
  partial: "bg-amber-300/15 text-amber-200",
  expiring: "bg-amber-300/15 text-amber-200",
  factual_investigation: "bg-orange-400/15 text-orange-200",
  regeneration_requested: "bg-violet-300/15 text-violet-200",
  failed: "bg-pink/20 text-pink-soft",
  rejected: "bg-pink/20 text-pink-soft",
  invalidated: "bg-pink/20 text-pink-soft",
  expired: "bg-card-alt text-lilac",
  archived: "bg-card-alt text-lilac",
  retired: "bg-card-alt text-lilac",
  healthy: "bg-lime/15 text-lime",
  low: "bg-amber-300/15 text-amber-200",
  critical: "bg-pink/20 text-pink-soft",
  generation_failed: "bg-pink/20 text-pink-soft",
  cancelled: "bg-card-alt text-lilac",
  draft: "bg-card-alt text-lilac",
};

export function Badge({ value, children }: { value: string; children?: ReactNode }) {
  const cls = STATUS_STYLES[value.toLowerCase()] ?? "bg-card-alt text-paper";
  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider ${cls}`}>
      {children ?? value.replaceAll("_", " ")}
    </span>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-line bg-card p-6 text-sm text-lilac" aria-busy="true">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-lilac border-t-transparent" />
      {label}
    </div>
  );
}

export function Empty({ title, description }: { title: string; description?: string }) {
  return (
    <div className="rounded-2xl border border-dashed border-line p-8 text-center">
      <p className="font-medium">{title}</p>
      {description ? <p className="mt-1 text-sm text-lilac">{description}</p> : null}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="rounded-2xl border border-pink/40 bg-pink/10 p-5" role="alert">
      <p className="font-medium text-pink-soft">Something went wrong</p>
      <p className="mt-1 text-sm text-paper">{message}</p>
      {onRetry ? (
        <button type="button" onClick={onRetry} className="mt-3 rounded-lg border border-line px-3 py-1.5 text-sm">
          Try again
        </button>
      ) : null}
    </div>
  );
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "success" | "error" }) {
  const cls =
    tone === "success"
      ? "border-lime/40 bg-lime/10 text-lime"
      : tone === "error"
        ? "border-pink/40 bg-pink/10 text-pink-soft"
        : "border-line bg-card-alt text-paper";
  return (
    <div className={`rounded-xl border px-4 py-3 text-sm ${cls}`} role={tone === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export const inputClass =
  "rounded-xl border border-line bg-card-alt px-3 py-2 text-sm text-paper outline-none focus:border-pink disabled:opacity-50";

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-xs text-lilac">
      <span className="font-mono uppercase tracking-wider">{label}</span>
      {children}
    </label>
  );
}

export function Button({
  children,
  onClick,
  variant = "secondary",
  disabled,
  type = "button",
  title,
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "primary" | "secondary" | "success" | "danger" | "ghost";
  disabled?: boolean;
  type?: "button" | "submit";
  title?: string;
}) {
  const styles = {
    primary: "bg-pink text-ink hover:brightness-110",
    success: "bg-lime text-ink hover:brightness-110",
    danger: "bg-pink/20 text-pink-soft hover:bg-pink/30",
    secondary: "border border-line bg-card-alt text-paper hover:border-pink/60",
    ghost: "text-lilac hover:text-paper",
  };
  return (
    <button
      type={type}
      title={title}
      onClick={onClick}
      disabled={disabled}
      className={`rounded-xl px-3.5 py-2 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-40 ${styles[variant]}`}
    >
      {children}
    </button>
  );
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  destructive,
  requireReason,
  reasonLabel = "Reason",
  busy,
  error,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  title: string;
  description?: ReactNode;
  confirmLabel: string;
  destructive?: boolean;
  requireReason?: boolean;
  reasonLabel?: string;
  busy?: boolean;
  error?: string | null;
  onCancel: () => void;
  onConfirm: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (open) setReason("");
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [open, onCancel]);
  if (!open) return null;
  const blocked = requireReason && reason.trim().length < 3;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" role="presentation" onClick={onCancel}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        className="w-full max-w-md rounded-2xl border border-line bg-card p-6 shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <h2 id="confirm-title" className="font-display text-xl font-bold">
          {title}
        </h2>
        {description ? <div className="mt-2 text-sm text-lilac">{description}</div> : null}
        {requireReason ? (
          <label className="mt-4 flex flex-col gap-1 text-xs text-lilac">
            <span className="font-mono uppercase tracking-wider">{reasonLabel}</span>
            <textarea
              className={`${inputClass} min-h-24`}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              autoFocus
            />
          </label>
        ) : null}
        {error ? (
          <p className="mt-3 text-sm text-pink-soft" role="alert">
            {error}
          </p>
        ) : null}
        <div className="mt-5 flex justify-end gap-2">
          <Button onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant={destructive ? "danger" : "primary"}
            disabled={busy || blocked}
            onClick={() => onConfirm(reason.trim())}
          >
            {busy ? "Working…" : confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}

export function BarChart({
  data,
  format = (value: number) => String(value),
  max,
  color = "#FF4D8D",
}: {
  data: { label: string; value: number | null; hint?: string }[];
  format?: (value: number) => string;
  max?: number;
  color?: string;
}) {
  const peak = max ?? Math.max(1, ...data.map((item) => item.value ?? 0));
  if (!data.length) return <Empty title="No data for this selection" />;
  return (
    <div className="space-y-2">
      {data.map((item) => (
        <div key={item.label} className="grid grid-cols-[minmax(90px,150px)_1fr_64px] items-center gap-3 text-sm">
          <span className="truncate text-lilac" title={item.hint ?? item.label}>
            {item.label}
          </span>
          <div className="h-2.5 overflow-hidden rounded-full bg-card-alt">
            <div
              className="h-full rounded-full"
              style={{ width: `${Math.min(100, ((item.value ?? 0) / peak) * 100)}%`, background: color }}
            />
          </div>
          <span className="text-right font-mono text-xs">{item.value === null ? "—" : format(item.value)}</span>
        </div>
      ))}
    </div>
  );
}

export function LineChart({
  series,
  labels,
  height = 180,
}: {
  series: { name: string; color: string; values: (number | null)[] }[];
  labels: string[];
  height?: number;
}) {
  const values = series.flatMap((item) => item.values).filter((value): value is number => value !== null);
  if (!values.length || labels.length === 0) return <Empty title="No trend data for this period" />;
  const width = 640;
  const pad = 32;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const low = Math.max(0, Math.floor(min - 5));
  const high = Math.min(100, Math.ceil(max + 5)) || 1;
  const span = high - low || 1;
  const x = (index: number) => pad + (index * (width - pad * 2)) / Math.max(1, labels.length - 1);
  const y = (value: number) => height - pad - ((value - low) / span) * (height - pad * 2);
  return (
    <div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full" role="img" aria-label="Trend chart">
        {[0, 0.5, 1].map((fraction) => {
          const value = low + span * fraction;
          return (
            <g key={fraction}>
              <line x1={pad} x2={width - pad} y1={y(value)} y2={y(value)} stroke="rgba(245,240,255,0.1)" />
              <text x={4} y={y(value) + 4} fill="#8f7fc0" fontSize="10">
                {value.toFixed(0)}
              </text>
            </g>
          );
        })}
        {series.map((item) => {
          const points = item.values
            .map((value, index) => (value === null ? null : `${x(index)},${y(value)}`))
            .filter(Boolean)
            .join(" ");
          return (
            <g key={item.name}>
              <polyline fill="none" stroke={item.color} strokeWidth="2.5" points={points} />
              {item.values.map((value, index) =>
                value === null ? null : (
                  <circle key={index} cx={x(index)} cy={y(value)} r="3" fill={item.color}>
                    <title>{`${labels[index]} · ${item.name}: ${value.toFixed(1)}`}</title>
                  </circle>
                ),
              )}
            </g>
          );
        })}
        <text x={pad} y={height - 8} fill="#8f7fc0" fontSize="10">
          {labels[0]}
        </text>
        <text x={width - pad} y={height - 8} fill="#8f7fc0" fontSize="10" textAnchor="end">
          {labels[labels.length - 1]}
        </text>
      </svg>
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-lilac">
        {series.map((item) => (
          <span key={item.name} className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full" style={{ background: item.color }} />
            {item.name}
          </span>
        ))}
      </div>
    </div>
  );
}

export function Table({ head, children }: { head: ReactNode[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[720px] text-left text-sm">
        <thead>
          <tr className="border-b border-line font-mono text-[11px] uppercase tracking-wider text-lilac">
            {head.map((cell, index) => (
              <th key={index} className="px-3 py-2 font-medium">
                {cell}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  );
}

export function Pagination({
  offset,
  limit,
  total,
  onChange,
}: {
  offset: number;
  limit: number;
  total: number;
  onChange: (offset: number) => void;
}) {
  if (total <= limit) return null;
  const from = offset + 1;
  const to = Math.min(total, offset + limit);
  return (
    <div className="mt-4 flex items-center justify-between text-sm text-lilac">
      <span>
        {from}–{to} of {total}
      </span>
      <div className="flex gap-2">
        <Button disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Previous
        </Button>
        <Button disabled={to >= total} onClick={() => onChange(offset + limit)}>
          Next
        </Button>
      </div>
    </div>
  );
}

export function JsonBlock({ value }: { value: unknown }) {
  return (
    <pre className="max-h-96 overflow-auto rounded-xl bg-ink p-3 font-mono text-xs leading-relaxed text-paper/90">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}
