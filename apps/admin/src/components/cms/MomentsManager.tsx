"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { useAdmin } from "@/components/cms/AuthGate";
import { Empty, ErrorState, Loading } from "@/components/cms/ui";
import { StatusPill } from "@/components/StatusPill";
import { api } from "@/lib/api";

type MomentOptionRow = { label: string | null; imageUrl?: string | null; isCorrect?: boolean };

type MomentRow = {
  id: string;
  type: string;
  status: string;
  prompt: string;
  restrictedTopic: string;
  scoringMode?: string;
  tags?: { slug: string; name: string }[];
  options: MomentOptionRow[] | string[];
};

type Category = { id: string; slug: string; name: string };
type ContentTag = { id: string; slug: string; name: string };

type WindowRow = {
  id: string;
  slug: string;
  title: string;
  status: string;
  startsAt: string;
  endsAt: string;
};

type ReportRow = {
  id: string;
  targetType: string;
  targetId: string;
  reason: string;
  status: string;
};

export type MomentsView = "moments" | "windows" | "reports";

const MOMENT_PAGE = 25;

export function MomentsManager({ view }: { view: MomentsView }) {
  const { session } = useAdmin();
  const canEdit = Boolean(session?.permissions.edit);
  const tab = view;
  const [loaded, setLoaded] = useState(false);
  const [momentQuery, setMomentQuery] = useState("");
  const [momentTotal, setMomentTotal] = useState(0);
  const [moments, setMoments] = useState<MomentRow[]>([]);
  const [windows, setWindows] = useState<WindowRow[]>([]);
  const [reports, setReports] = useState<ReportRow[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [contentTags, setContentTags] = useState<ContentTag[]>([]);
  const [error, setError] = useState("");

  const [prompt, setPrompt] = useState("");
  const [promptImageKey, setPromptImageKey] = useState("");
  const [type, setType] = useState("pulse");
  const [options, setOptions] = useState("India,Australia");
  const [correctIndex, setCorrectIndex] = useState(0);
  const [contentTag, setContentTag] = useState<"poll" | "quiz">("poll");
  const [restricted, setRestricted] = useState("none");
  const [categoryId, setCategoryId] = useState("");

  const [winSlug, setWinSlug] = useState("");
  const [winTitle, setWinTitle] = useState("");
  const [winStart, setWinStart] = useState("");
  const [winEnd, setWinEnd] = useState("");

  const loadMoments = useCallback(async (query: string, offset: number, append: boolean) => {
    const params = new URLSearchParams({
      limit: String(MOMENT_PAGE),
      offset: String(offset),
    });
    if (query.trim()) params.set("q", query.trim());
    const page = await api(`/v1/admin/moments?${params.toString()}`);
    setMoments((current) => (append ? [...current, ...(page.moments ?? [])] : page.moments ?? []));
    setMomentTotal(typeof page.total === "number" ? page.total : (page.moments ?? []).length);
    return page;
  }, []);

  const refresh = useCallback(async (query = momentQuery) => {
    const [, w, r, cats, tags] = await Promise.all([
      loadMoments(query, 0, false),
      api("/v1/admin/windows"),
      api("/v1/admin/reports"),
      fetch(`${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/v1/categories`).then((res) =>
        res.json(),
      ),
      fetch(`${process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}/v1/content-tags`).then((res) =>
        res.json(),
      ),
    ]);
    setWindows(w.windows);
    setReports(r.reports);
    setCategories(cats.categories ?? []);
    setContentTags(tags.tags ?? []);
    if (!categoryId && cats.categories?.[0]) setCategoryId(cats.categories[0].id);
    setLoaded(true);
  }, [categoryId, loadMoments, momentQuery]);

  useEffect(() => {
    refresh().catch((err) => {
      setError(err instanceof Error ? err.message : "Could not load moments");
      setLoaded(true);
    });
  }, [refresh]);

  async function createMoment(e: FormEvent) {
    e.preventDefault();
    if (!canEdit) return;
    const optionLabels = options
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const optionPayload = optionLabels.map((label, i) => ({
      label,
      isCorrect: contentTag === "quiz" && i === correctIndex,
    }));
    await api("/v1/admin/moments", {
      method: "POST",
      body: JSON.stringify({
        type,
        categoryId,
        prompt,
        promptImageKey: promptImageKey || null,
        options: optionPayload,
        restrictedTopic: restricted,
        tags: [contentTag],
        scoringMode: contentTag === "quiz" ? "correct_option" : "none",
      }),
    });
    setPrompt("");
    setPromptImageKey("");
    await refresh();
  }

  async function createWindow(e: FormEvent) {
    e.preventDefault();
    if (!canEdit) return;
    await api("/v1/admin/windows", {
      method: "POST",
      body: JSON.stringify({
        slug: winSlug,
        title: winTitle,
        categoryId: categoryId || null,
        startsAt: new Date(winStart).toISOString(),
        endsAt: new Date(winEnd).toISOString(),
        status: "draft",
      }),
    });
    setWinSlug("");
    setWinTitle("");
    setWinStart("");
    setWinEnd("");
    await refresh();
  }

  async function go(id: string, status: string) {
    if (!canEdit) return;
    if (!window.confirm(`Change this moment to ${status}?`)) return;
    await api(`/v1/admin/moments/${id}/transition`, {
      method: "POST",
      body: JSON.stringify({ status }),
    });
    await refresh();
  }

  if (!loaded) return <Loading label="Loading content management…" />;

  const inputCls =
    "w-full rounded-xl border border-line bg-card-alt px-3 py-2.5 text-sm outline-none focus:border-pink";

  const filteredMoments = moments;

  return (
    <div className="space-y-6">
      {error ? <ErrorState message={error} onRetry={() => void refresh().catch(() => undefined)} /> : null}
      {!canEdit ? <p className="text-xs text-lilac">Your role is read-only.</p> : null}
        {tab === "moments" ? (
          <>
            <details className="rounded-2xl border border-line bg-card p-5">
              <summary className="cursor-pointer font-display text-lg font-bold">Create moment</summary>
              <p className="mt-1 text-sm text-lilac">Draft → ready → live. Restricted topics need approval.</p>
              <form onSubmit={createMoment} className="mt-4 grid gap-3 sm:grid-cols-2">
                <select className={inputCls} value={type} onChange={(e) => setType(e.target.value)}>
                  <option value="predict">Predict</option>
                  <option value="pulse">Pulse</option>
                  <option value="reaction">Reaction</option>
                </select>
                <select
                  className={inputCls}
                  value={categoryId}
                  onChange={(e) => setCategoryId(e.target.value)}
                  required
                >
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <div className="flex gap-2 sm:col-span-2">
                  {(["poll", "quiz"] as const).map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setContentTag(t)}
                      className={`rounded-full px-4 py-1.5 font-mono text-xs uppercase ${
                        contentTag === t ? "bg-pink text-ink" : "bg-card-alt text-lilac"
                      }`}
                    >
                      {t}
                    </button>
                  ))}
                  {contentTags.length ? (
                    <span className="self-center text-xs text-lilac">
                      tags: {contentTags.map((t) => t.name).join(", ")}
                    </span>
                  ) : null}
                </div>
                <input
                  className={`${inputCls} sm:col-span-2`}
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                  placeholder="Prompt"
                  required
                />
                <input
                  className={`${inputCls} sm:col-span-2`}
                  value={promptImageKey}
                  onChange={(e) => setPromptImageKey(e.target.value)}
                  placeholder="Optional prompt image key (moment-media bucket)"
                />
                <input
                  className={`${inputCls} sm:col-span-2`}
                  value={options}
                  onChange={(e) => setOptions(e.target.value)}
                  placeholder="Options, comma-separated (text; images via imageKey in API)"
                />
                {contentTag === "quiz" ? (
                  <select
                    className={inputCls}
                    value={correctIndex}
                    onChange={(e) => setCorrectIndex(Number(e.target.value))}
                  >
                    {options
                      .split(",")
                      .map((s) => s.trim())
                      .filter(Boolean)
                      .map((label, i) => (
                        <option key={label + i} value={i}>
                          Correct: {label}
                        </option>
                      ))}
                  </select>
                ) : null}
                <select className={inputCls} value={restricted} onChange={(e) => setRestricted(e.target.value)}>
                  <option value="none">No restricted topic</option>
                  <option value="health">Health</option>
                  <option value="tragedy">Tragedy</option>
                  <option value="election">Election</option>
                </select>
                <button
                  type="submit"
                  disabled={!canEdit}
                  className="btn-success rounded-xl bg-lime py-2.5 font-display font-bold text-ink disabled:opacity-50 sm:col-span-2"
                >
                  Save draft
                </button>
              </form>
            </details>

            <section className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="font-display text-lg font-bold">Moments ({momentTotal})</h2>
                <input
                  className={inputCls + " max-w-xs"}
                  placeholder="Search moments"
                  value={momentQuery}
                  onChange={(event) => {
                    const next = event.target.value;
                    setMomentQuery(next);
                    void refresh(next).catch((err) => {
                      setError(err instanceof Error ? err.message : "Could not load moments");
                    });
                  }}
                  aria-label="Search moments"
                />
              </div>
              {!filteredMoments.length ? <Empty title="No moments match" /> : null}
              {filteredMoments.map((m) => (
                <article key={m.id} className="rounded-2xl border border-line bg-card p-5">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusPill status={m.status} />
                    <span className="font-mono text-[10px] uppercase tracking-wider text-lilac">{m.type}</span>
                    {(m.tags ?? []).map((t) => (
                      <span key={t.slug} className="rounded-full bg-pink/20 px-2 py-0.5 font-mono text-[10px] uppercase text-pink">
                        {t.name}
                      </span>
                    ))}
                    {m.restrictedTopic !== "none" ? (
                      <span className="font-mono text-[10px] uppercase text-pink-soft">{m.restrictedTopic}</span>
                    ) : null}
                  </div>
                  <p className="mt-2 font-medium">
                    <Link href={`/library/moment/${m.id}`} className="hover:text-pink">
                      {m.prompt}
                    </Link>
                  </p>
                  <p className="mt-1 text-sm text-lilac">
                    {(Array.isArray(m.options) ? m.options : [])
                      .map((o) => (typeof o === "string" ? o : o.label ?? "image"))
                      .join(" · ")}
                  </p>
                  <div className="mt-4 flex flex-wrap gap-2">
                    {m.status === "draft" ? (
                      <button
                        type="button"
                        disabled={!canEdit}
                        className="rounded-lg bg-card-alt px-3 py-1.5 text-sm disabled:opacity-50"
                        onClick={() => void go(m.id, "ready")}
                      >
                        Mark ready
                      </button>
                    ) : null}
                    {m.status !== "live" ? (
                      <button
                        type="button"
                        disabled={!canEdit}
                        className="rounded-lg bg-live/20 px-3 py-1.5 text-sm text-live disabled:opacity-50"
                        onClick={() => void go(m.id, "live")}
                      >
                        Go live
                      </button>
                    ) : null}
                    {m.status !== "closed" ? (
                      <button
                        type="button"
                        disabled={!canEdit}
                        className="rounded-lg bg-card-alt px-3 py-1.5 text-sm disabled:opacity-50"
                        onClick={() => void go(m.id, "closed")}
                      >
                        Close
                      </button>
                    ) : null}
                    {m.restrictedTopic !== "none" ? (
                      <button
                        type="button"
                        disabled={!canEdit}
                        className="rounded-lg bg-pink px-3 py-1.5 text-sm font-medium text-ink disabled:opacity-50"
                        onClick={() => {
                          if (!canEdit || !window.confirm("Record approval for this restricted moment?")) return;
                          void api(`/v1/admin/moments/${m.id}/approvals`, {
                            method: "POST",
                            body: JSON.stringify({ decision: "approve" }),
                          }).then(refresh);
                        }}
                      >
                        Record approval
                      </button>
                    ) : null}
                  </div>
                </article>
              ))}
              {moments.length < momentTotal ? (
                <button
                  type="button"
                  className="rounded-lg border border-line px-3 py-1.5 text-sm text-lilac"
                  onClick={() => {
                    void loadMoments(momentQuery, moments.length, true).catch((err) => {
                      setError(err instanceof Error ? err.message : "Could not load moments");
                    });
                  }}
                >
                  Show more
                </button>
              ) : null}
            </section>
          </>
        ) : null}

        {tab === "windows" ? (
          <>
            <section className="rounded-2xl border border-line bg-card p-6">
              <h2 className="font-display text-xl font-bold">Seasonal window</h2>
              <form onSubmit={createWindow} className="mt-4 grid gap-3 sm:grid-cols-2">
                <input
                  className={inputCls}
                  value={winSlug}
                  onChange={(e) => setWinSlug(e.target.value)}
                  placeholder="slug (e.g. ipl-2026)"
                  required
                />
                <input
                  className={inputCls}
                  value={winTitle}
                  onChange={(e) => setWinTitle(e.target.value)}
                  placeholder="Title"
                  required
                />
                <input
                  className={inputCls}
                  type="datetime-local"
                  value={winStart}
                  onChange={(e) => setWinStart(e.target.value)}
                  required
                />
                <input
                  className={inputCls}
                  type="datetime-local"
                  value={winEnd}
                  onChange={(e) => setWinEnd(e.target.value)}
                  required
                />
                <button
                  type="submit"
                  disabled={!canEdit}
                  className="rounded-xl bg-lime py-2.5 font-display font-bold text-ink disabled:opacity-50 sm:col-span-2"
                >
                  Create window
                </button>
              </form>
            </section>
            <section className="space-y-3">
              {windows.map((w) => (
                <article key={w.id} className="rounded-2xl border border-line bg-card p-5">
                  <div className="flex items-center gap-2">
                    <StatusPill status={w.status} />
                    <span className="font-mono text-xs text-lilac">{w.slug}</span>
                  </div>
                  <p className="mt-2 font-medium">{w.title}</p>
                  <p className="mt-1 font-mono text-xs text-lilac">
                    {new Date(w.startsAt).toLocaleString()} → {new Date(w.endsAt).toLocaleString()}
                  </p>
                </article>
              ))}
              {!windows.length ? <p className="text-sm text-lilac">No seasonal windows yet.</p> : null}
            </section>
          </>
        ) : null}

        {tab === "reports" ? (
          <section className="space-y-3">
            <h2 className="font-display text-lg font-bold">Moderation queue</h2>
            {reports.map((r) => (
              <article key={r.id} className="rounded-2xl border border-line bg-card p-5">
                <div className="flex items-center gap-2">
                  <StatusPill status={r.status} />
                  <span className="font-mono text-xs text-lilac">{r.targetType}</span>
                </div>
                <p className="mt-2 text-sm">{r.reason}</p>
                <p className="mt-1 font-mono text-[10px] text-lilac">
                  {r.targetType === "moment" ? (
                    <Link href={`/library/moment/${r.targetId}`} className="text-pink underline">
                      {r.targetId}
                    </Link>
                  ) : (
                    r.targetId
                  )}
                </p>
              </article>
            ))}
            {!reports.length ? <Empty title="No reports in the moderation queue" /> : null}
          </section>
        ) : null}
    </div>
  );
}
