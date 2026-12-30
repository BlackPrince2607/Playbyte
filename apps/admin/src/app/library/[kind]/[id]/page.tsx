"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { useAdmin } from "@/components/cms/AuthGate";
import { ContentPreview } from "@/components/cms/ContentPreview";
import { useApi } from "@/components/cms/hooks";
import { Shell } from "@/components/cms/Shell";
import {
  Badge,
  Button,
  ConfirmDialog,
  ErrorState,
  Field,
  inputClass,
  JsonBlock,
  Loading,
  Notice,
  Panel,
} from "@/components/cms/ui";
import { api, cmsPath } from "@/lib/api";
import {
  categoryLabel,
  DIMENSION_LABELS,
  DIMENSION_ORDER,
  Dimension,
  formatDate,
  languageLabel,
  number,
  Option,
  percent,
  type CardMedia,
} from "@/lib/cms";

type Detail = {
  kind: "moment" | "item";
  id: string;
  status: string;
  libraryStatus: string;
  category: string | null;
  language: string;
  format: string | null;
  prompt: string;
  promptHi?: string | null;
  options?: Option[];
  tags: string[];
  scoringMode?: string;
  promptImageUrl?: string | null;
  media?: CardMedia | null;
  promptVideoUrl?: string | null;
  topicName?: string | null;
  topicStatus?: string | null;
  topicId?: string | null;
  generationBatchId?: string | null;
  conceptId?: string | null;
  sourceReference?: string | null;
  qualityScore100: number | null;
  dimensions?: Record<string, Dimension>;
  verificationStatus?: string | null;
  contentClass?: string | null;
  createdAt: string | null;
  updatedAt: string | null;
  endsAt: string | null;
  attributes?: Record<string, unknown>;
  answer?: string | null;
  engagement?: {
    viewers: number;
    impressions: number;
    skips: number;
    answered: number;
    responses: number;
    likes: number;
    shares: number;
    skipRate: number | null;
  };
  history: {
    id: string;
    actor: string;
    action: string;
    previousValue?: unknown;
    newValue?: unknown;
    reason?: string | null;
    createdAt: string | null;
    source: string;
  }[];
  auditAvailable: boolean;
  lastVerifiedAt?: string | null;
  lifecycle?: {
    originalCreationDate: string | null;
    conceptFirstSeenAt: string | null;
    lastVerifiedAt: string | null;
    contentAgeDays: number | null;
    contentClass: string;
    globalValidity: string;
    reuseEligible: boolean;
    reuseRejectionReason: string | null;
    concept: "new" | "reused";
    conceptCopies: number;
    distinctUsersExposed: number;
    usersSkipped: number;
    usersAnswered: number;
    recommendation: string;
    earlierRecordId: string | null;
    missingTopicMetadata: boolean;
  };
};

export default function LibraryDetailPage() {
  const params = useParams<{ kind: string; id: string }>();
  const kind = params.kind;
  const id = decodeURIComponent(params.id);
  const { session } = useAdmin();
  const { data, error, loading, reload } = useApi<Detail>(cmsPath(`/library/${kind}/${encodeURIComponent(id)}`));
  const [editing, setEditing] = useState(false);
  const [dialog, setDialog] = useState<"archive" | "invalidate" | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [options, setOptions] = useState<{ label: string; isCorrect: boolean; imageKey?: string | null; labelHi?: string | null }[]>([]);
  const [source, setSource] = useState("");
  const [reason, setReason] = useState("");

  function startEdit() {
    if (!data) return;
    setPrompt(data.prompt);
    setOptions((data.options ?? []).map((option) => ({ ...option, label: option.label ?? "", isCorrect: Boolean(option.isCorrect) })));
    setSource(data.sourceReference ?? "");
    setReason("");
    setEditing(true);
  }

  async function saveEdit() {
    if (!data) return;
    setBusy(true);
    setActionError(null);
    try {
      const body: Record<string, unknown> = { prompt, reason };
      if (data.kind === "moment") {
        body.options = options.map((option) => ({
          label: option.label,
          labelHi: option.labelHi ?? null,
          imageKey: option.imageKey ?? null,
          isCorrect: option.isCorrect,
        }));
        body.sourceReference = source || null;
      }
      await api(`/v1/admin/cms/library/${kind}/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(body) });
      setEditing(false);
      setMessage("Changes saved after quality checks and recorded in the audit history.");
      await reload();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  async function destructive(action: "archive" | "invalidate", why: string) {
    setBusy(true);
    setActionError(null);
    try {
      await api(`/v1/admin/cms/library/${kind}/${encodeURIComponent(id)}/${action}`, {
        method: "POST",
        body: JSON.stringify({ reason: why, confirm: true }),
      });
      setDialog(null);
      setMessage(action === "archive" ? "Content archived." : "Content invalidated and removed from the feed.");
      await reload();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setBusy(false);
    }
  }

  const canEdit = Boolean(session?.permissions.edit);
  const canAdmin = Boolean(session?.permissions.administer);

  return (
    <Shell
      title="Content detail"
      subtitle={data ? `${data.kind === "moment" ? "Feed card" : "Game item"} · ${data.id}` : undefined}
      actions={
        <Link href="/library" className="text-sm text-lilac underline">
          Back to library
        </Link>
      }
    >
      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {loading && !data ? <Loading /> : null}
      {data ? (
        <div className="space-y-6">
          <Panel>
            <div className="flex flex-wrap items-center gap-2">
              <Badge value={data.libraryStatus} />
              <Badge value={data.status}>{`stored: ${data.status}`}</Badge>
              <Badge value="format">{categoryLabel(data.category)}</Badge>
              <Badge value="format">{languageLabel(data.language)}</Badge>
              <Badge value="format">{data.format || "content"}</Badge>
              {data.topicStatus ? <Badge value={data.topicStatus.toLowerCase()}>{`topic ${data.topicStatus}`}</Badge> : null}
            </div>
            <p className="mt-3 text-xl font-medium">{data.prompt}</p>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button disabled={!canEdit || editing} onClick={startEdit}>
                Edit
              </Button>
              <Button
                variant="danger"
                disabled={!canEdit || data.libraryStatus === "archived"}
                onClick={() => {
                  setActionError(null);
                  setDialog("archive");
                }}
              >
                Archive
              </Button>
              <Button
                variant="danger"
                disabled={!canAdmin || data.libraryStatus === "invalidated"}
                onClick={() => {
                  setActionError(null);
                  setDialog("invalidate");
                }}
                title={canAdmin ? undefined : "Requires the admin role"}
              >
                Invalidate
              </Button>
            </div>
            {message ? (
              <div className="mt-3">
                <Notice tone="success">{message}</Notice>
              </div>
            ) : null}
            {actionError && !dialog ? (
              <div className="mt-3">
                <Notice tone="error">{actionError}</Notice>
              </div>
            ) : null}
          </Panel>

          {editing ? (
            <Panel title="Edit content" description="Saved changes must pass the same quality, factual and duplicate checks used for publication.">
              <div className="space-y-3">
                <Field label="Prompt">
                  <textarea className={`${inputClass} min-h-20`} value={prompt} onChange={(event) => setPrompt(event.target.value)} />
                </Field>
                {data.kind === "moment" ? (
                  <>
                    <div className="space-y-2">
                      <p className="font-mono text-xs uppercase tracking-wider text-lilac">Options</p>
                      {options.map((option, index) => (
                        <div key={index} className="flex items-center gap-2">
                          <input
                            className={`${inputClass} flex-1`}
                            value={option.label}
                            onChange={(event) =>
                              setOptions(options.map((entry, i) => (i === index ? { ...entry, label: event.target.value } : entry)))
                            }
                          />
                          <label className="flex items-center gap-1 text-xs text-lilac">
                            <input
                              type="checkbox"
                              checked={option.isCorrect}
                              onChange={(event) =>
                                setOptions(
                                  options.map((entry, i) => ({
                                    ...entry,
                                    isCorrect:
                                      i === index
                                        ? event.target.checked
                                        : data.scoringMode === "correct_option"
                                          ? false
                                          : entry.isCorrect,
                                  })),
                                )
                              }
                            />
                            Correct
                          </label>
                        </div>
                      ))}
                    </div>
                    <Field label="Source reference">
                      <input className={inputClass} value={source} onChange={(event) => setSource(event.target.value)} />
                    </Field>
                  </>
                ) : null}
                <Field label="Reason for edit (required)">
                  <input className={inputClass} value={reason} onChange={(event) => setReason(event.target.value)} />
                </Field>
                <div className="flex gap-2">
                  <Button variant="primary" disabled={busy || reason.trim().length < 3} onClick={() => void saveEdit()}>
                    {busy ? "Saving…" : "Save changes"}
                  </Button>
                  <Button onClick={() => setEditing(false)} disabled={busy}>
                    Cancel
                  </Button>
                </div>
              </div>
            </Panel>
          ) : null}

          <div className="grid gap-6 xl:grid-cols-[1fr_400px]">
            <div className="space-y-6">
              <Panel title="Metadata">
                <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
                  <Meta label="Quality score" value={data.qualityScore100 === null ? "—" : `${number(data.qualityScore100)} / 100`} />
                  <Meta label="Verification" value={data.verificationStatus || "—"} />
                  <Meta label="Content class" value={data.contentClass || "—"} />
                  <Meta label="Topic" value={data.topicName || "—"} />
                  <Meta label="Generation batch" value={data.generationBatchId || "—"} mono />
                  <Meta label="Concept" value={data.conceptId || "—"} mono />
                  <Meta
                    label="Source"
                    value={
                      data.sourceReference && /^https?:\/\//.test(data.sourceReference) ? (
                        <a className="break-all text-pink underline" href={data.sourceReference} target="_blank" rel="noreferrer">
                          {data.sourceReference}
                        </a>
                      ) : (
                        data.sourceReference || "—"
                      )
                    }
                  />
                  <Meta label="Created" value={formatDate(data.createdAt)} />
                  <Meta label="Updated" value={formatDate(data.updatedAt)} />
                  <Meta label="Expires" value={formatDate(data.endsAt)} />
                  <Meta label="Tags" value={data.tags.join(", ") || "—"} />
                  {data.answer ? <Meta label="Answer" value={data.answer} /> : null}
                </dl>
              </Panel>

              {data.lifecycle ? (
                <Panel title="Lifecycle and reuse">
                  <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
                    <Meta label="Original creation date" value={formatDate(data.lifecycle.originalCreationDate)} />
                    <Meta label="Concept first seen" value={formatDate(data.lifecycle.conceptFirstSeenAt)} />
                    <Meta label="Last verification" value={formatDate(data.lifecycle.lastVerifiedAt)} />
                    <Meta label="Content age" value={data.lifecycle.contentAgeDays === null ? "—" : `${data.lifecycle.contentAgeDays} days`} />
                    <Meta label="Content class" value={data.lifecycle.contentClass} />
                    <Meta label="Global validity" value={data.lifecycle.globalValidity} />
                    <Meta label="Concept" value={`${data.lifecycle.concept === "reused" ? "Reused" : "New"} · ${data.lifecycle.conceptCopies} records`} />
                    <Meta label="Reuse eligibility" value={data.lifecycle.reuseEligible ? "Eligible" : "Not eligible"} />
                    <Meta label="Reuse rejection reason" value={data.lifecycle.reuseRejectionReason || "—"} />
                    <Meta label="Distinct users exposed" value={String(data.lifecycle.distinctUsersExposed)} />
                    <Meta label="Users who skipped" value={String(data.lifecycle.usersSkipped)} />
                    <Meta label="Users who answered" value={String(data.lifecycle.usersAnswered)} />
                    <Meta label="Audit recommendation" value={data.lifecycle.recommendation} />
                    <Meta label="Topic metadata" value={data.lifecycle.missingTopicMetadata ? "Missing" : "Present"} />
                  </dl>
                </Panel>
              ) : null}

              {data.dimensions ? (
                <Panel title="Quality dimensions">
                  <div className="grid gap-3 md:grid-cols-2">
                    {DIMENSION_ORDER.map((key) => {
                      const dimension = data.dimensions?.[key];
                      return (
                        <div key={key} className="rounded-xl bg-card-alt p-3 text-sm">
                          <div className="flex justify-between">
                            <span className="font-medium">{DIMENSION_LABELS[key]}</span>
                            <span className="font-mono">{dimension?.score == null ? "—" : number(dimension.score)}</span>
                          </div>
                          <p className="mt-1 text-xs text-lilac">{dimension?.explanation || "No explanation recorded."}</p>
                        </div>
                      );
                    })}
                  </div>
                </Panel>
              ) : null}

              {data.engagement ? (
                <Panel title="Recorded engagement" description="Recorded interactions only. Seeded display counts are excluded.">
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    {[
                      ["Viewers", number(data.engagement.viewers)],
                      ["Impressions", number(data.engagement.impressions)],
                      ["Answered", number(data.engagement.answered)],
                      ["Responses", number(data.engagement.responses)],
                      ["Likes", number(data.engagement.likes)],
                      ["Shares", number(data.engagement.shares)],
                      ["Skips", number(data.engagement.skips)],
                      ["Skip rate", percent(data.engagement.skipRate)],
                    ].map(([label, value]) => (
                      <div key={label} className="rounded-xl bg-card-alt p-3">
                        <p className="text-xs text-lilac">{label}</p>
                        <p className="font-display text-lg font-bold">{value}</p>
                      </div>
                    ))}
                  </div>
                </Panel>
              ) : null}

              {data.kind === "item" && data.attributes ? (
                <Panel title="Game item payload">
                  <JsonBlock value={data.attributes} />
                </Panel>
              ) : null}

              <Panel
                title="Audit history"
                description={data.auditAvailable ? undefined : "Editorial audit storage is unavailable until migration 0022 is applied."}
              >
                {data.history.length ? (
                  <ol className="space-y-3">
                    {data.history.map((entry) => (
                      <li key={`${entry.source}-${entry.id}`} className="rounded-xl border border-line p-3 text-sm">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium">{entry.action}</span>
                          <span className="text-lilac">by {entry.actor}</span>
                          <span className="ml-auto text-xs text-lilac">{formatDate(entry.createdAt)}</span>
                        </div>
                        {entry.reason ? <p className="mt-1 text-lilac">Reason: {entry.reason}</p> : null}
                        {entry.previousValue !== undefined || entry.newValue !== undefined ? (
                          <details className="mt-2">
                            <summary className="cursor-pointer text-xs text-pink">Previous and new values</summary>
                            <div className="mt-2 grid gap-2 md:grid-cols-2">
                              <JsonBlock value={entry.previousValue ?? null} />
                              <JsonBlock value={entry.newValue ?? null} />
                            </div>
                          </details>
                        ) : null}
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="text-sm text-lilac">No audit entries for this content yet.</p>
                )}
              </Panel>
            </div>
            <div className="xl:sticky xl:top-6 xl:self-start">
              <Panel title="Mobile card preview">
                <ContentPreview
                  prompt={data.prompt}
                  options={data.options ?? []}
                  category={data.category}
                  language={data.language}
                  format={data.format}
                  imageUrl={data.promptImageUrl}
                  media={data.media}
                  videoUrl={data.promptVideoUrl}
                  isQuiz={data.scoringMode === "correct_option"}
                  attributes={data.attributes}
                />
              </Panel>
            </div>
          </div>
        </div>
      ) : null}

      <ConfirmDialog
        open={dialog === "archive"}
        title="Archive this content?"
        description="Archived content is removed from the feed and stays in the library as archived. This is recorded in the audit history."
        confirmLabel="Archive"
        destructive
        requireReason
        busy={busy}
        error={actionError}
        onCancel={() => setDialog(null)}
        onConfirm={(why) => void destructive("archive", why)}
      />
      <ConfirmDialog
        open={dialog === "invalidate"}
        title="Invalidate this content?"
        description={
          data?.topicId
            ? "Invalidation marks the linked topic as invalidated, which removes every card that depends on that topic from the feed. This card is also retired."
            : "Invalidated content is removed from circulation and marked invalidated in the library."
        }
        confirmLabel="Invalidate"
        destructive
        requireReason
        busy={busy}
        error={actionError}
        onCancel={() => setDialog(null)}
        onConfirm={(why) => void destructive("invalidate", why)}
      />
    </Shell>
  );
}

function Meta({ label, value, mono }: { label: string; value: React.ReactNode; mono?: boolean }) {
  return (
    <div>
      <dt className="text-xs text-lilac">{label}</dt>
      <dd className={`mt-0.5 ${mono ? "break-all font-mono text-xs" : ""}`}>{value}</dd>
    </div>
  );
}
