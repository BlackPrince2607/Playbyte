"use client";

import { Suspense, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useAdmin } from "@/components/cms/AuthGate";
import { MomentsManager } from "@/components/cms/MomentsManager";
import { SectionTabs } from "@/components/cms/SectionTabs";
import { ContentPreview } from "@/components/cms/ContentPreview";
import { defaultFilters, FilterState, Filters } from "@/components/cms/Filters";
import { useApi } from "@/components/cms/hooks";
import { Shell } from "@/components/cms/Shell";
import {
  Badge,
  Button,
  ConfirmDialog,
  Empty,
  ErrorState,
  Field,
  inputClass,
  JsonBlock,
  Loading,
  Notice,
  Pagination,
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
  reviewMedia,
} from "@/lib/cms";

type ReviewItem = {
  id: string;
  reviewStatus: string;
  category: string | null;
  language: string;
  format: string | null;
  contentType: string | null;
  momentType: string | null;
  prompt: string | null;
  options: Option[];
  tags: string[];
  scoringMode: string | null;
  promptVideoUrl: string | null;
  promptImageUrl?: string | null;
  topicId: string | null;
  topicName: string | null;
  topicStatus: string | null;
  generationBatchId: string | null;
  overallQualityScore: number | null;
  dimensions: Record<string, Dimension>;
  verificationStatus: string | null;
  sourceReferences: string[];
  explanation: string | null;
  duplicateDetection: { duplicateDetected: boolean; reasons: string[]; originalityExplanation: string | null };
  rejectionReasons: string[];
  suggestedImprovements: string[];
  outcome: string | null;
  reason: string | null;
  duplicateCount?: number;
  payload: Record<string, unknown>;
  details?: Record<string, unknown>;
  createdAt: string | null;
  history?: {
    id: string;
    actor_label: string;
    action: string;
    reason: string | null;
    created_at: string;
  }[];
  regenerationRequests?: { id: string; status: string; reason: string | null; created_at: string }[];
};

type Queue = { items: ReviewItem[]; total: number; countsByStatus: Record<string, number> };

type ActionName = "approve" | "reject" | "edit_resubmit" | "request_regeneration" | "flag_factual";

const LIMIT = 25;

const STATUS_TABS = [
  { value: "open", label: "Open" },
  { value: "pending", label: "Pending" },
  { value: "factual_investigation", label: "Factual investigation" },
  { value: "regeneration_requested", label: "Regeneration requested" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "all", label: "All" },
];

function ReviewQueue() {
  const { session } = useAdmin();
  const canEdit = Boolean(session?.permissions.edit);
  const [filters, setFilters] = useState<FilterState>(() => defaultFilters(30));
  const [status, setStatus] = useState("open");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [format, setFormat] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);

  const path = useMemo(
    () =>
      cmsPath("/review", {
        status,
        q: query,
        category: filters.category,
        language: filters.language,
        format,
        limit: LIMIT,
        offset,
      }),
    [status, query, filters.category, filters.language, format, offset],
  );
  const queue = useApi<Queue>(path);
  const detail = useApi<ReviewItem>(selected ? cmsPath(`/review/${selected}`) : null);

  function resetOffset<T>(setter: (value: T) => void) {
    return (value: T) => {
      setter(value);
      setOffset(0);
    };
  }

  return (
    <div>
      <Filters
        value={filters}
        onChange={resetOffset(setFilters)}
        showDates={false}
      >
        <Field label="Format">
          <select className={inputClass} value={format} onChange={(event) => resetOffset(setFormat)(event.target.value)}>
            <option value="">All formats</option>
            <option value="poll">Poll</option>
            <option value="trivia">Trivia</option>
            <option value="quiz">Quiz</option>
            <option value="this_or_that">This or that</option>
            <option value="find_the_difference">Find the difference</option>
          </select>
        </Field>
        <form
          className="flex items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            resetOffset(setQuery)(search);
          }}
        >
          <Field label="Search">
            <input
              className={`${inputClass} w-64`}
              placeholder="Prompt, topic, option or ID"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </Field>
          <Button type="submit">Search</Button>
        </form>
      </Filters>

      <div className="mb-4 flex flex-wrap gap-2">
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.value}
            type="button"
            onClick={() => resetOffset(setStatus)(tab.value)}
            className={`rounded-full px-3 py-1.5 text-xs font-medium ${
              status === tab.value ? "bg-pink text-ink" : "bg-card text-lilac hover:text-paper"
            }`}
          >
            {tab.label}
            {queue.data?.countsByStatus[tab.value] !== undefined ? ` · ${queue.data.countsByStatus[tab.value]}` : ""}
          </button>
        ))}
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(320px,420px)_1fr]">
        <div>
          {queue.error ? <ErrorState message={queue.error} onRetry={queue.reload} /> : null}
          {queue.loading && !queue.data ? <Loading label="Loading review queue…" /> : null}
          {queue.data && !queue.data.items.length ? (
            <Empty title="No candidates match these filters" description="The review queue is clear for this selection." />
          ) : null}
          {queue.data ? (
            <p className="mb-2 text-sm text-lilac">
              Pending review: <span className="font-mono text-paper">{queue.data.countsByStatus.pending ?? 0}</span>
              {" · "}Open: <span className="font-mono text-paper">{queue.data.countsByStatus.open ?? queue.data.total}</span>
            </p>
          ) : null}
          <ul className="space-y-2">
            {queue.data?.items.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => setSelected(item.id)}
                  className={`w-full rounded-2xl border p-4 text-left transition ${
                    selected === item.id ? "border-pink bg-card-alt" : "border-line bg-card hover:border-pink/50"
                  }`}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge value={item.reviewStatus} />
                    <span className="text-xs text-lilac">{categoryLabel(item.category)}</span>
                    <span className="text-xs text-lilac">{languageLabel(item.language)}</span>
                    <span className="ml-auto font-mono text-xs">
                      {item.overallQualityScore === null ? "—" : `${number(item.overallQualityScore)}/100`}
                    </span>
                  </div>
                  <p className="mt-2 line-clamp-2 text-sm font-medium">{item.prompt}</p>
                  <p className="mt-1 text-xs text-lilac">
                    Rejection: {item.rejectionReasons.filter(Boolean).join(", ") || item.reason || "None recorded"}
                  </p>
                  <p className="mt-1 text-xs text-lilac">
                    Verification: {item.verificationStatus || "Not recorded"} · {formatDate(item.createdAt)}
                    {(item.duplicateCount || 1) > 1 ? ` · ${item.duplicateCount} duplicate holds` : ""}
                  </p>
                </button>
              </li>
            ))}
          </ul>
          {queue.data ? (
            <Pagination offset={offset} limit={LIMIT} total={queue.data.total} onChange={setOffset} />
          ) : null}
        </div>

        <div>
          {!selected ? (
            <Empty title="Select a candidate" description="Choose an item from the queue to see its full payload and quality evaluation." />
          ) : detail.error ? (
            <ErrorState message={detail.error} onRetry={detail.reload} />
          ) : !detail.data ? (
            <Loading label="Loading candidate…" />
          ) : (
            <ReviewDetail
              key={detail.data.id + detail.data.reviewStatus}
              item={detail.data}
              canEdit={canEdit}
              onChanged={() => {
                void detail.reload();
                void queue.reload();
              }}
            />
          )}
        </div>
      </div>
    </div>
  );
}

const REVIEW_TABS = [
  { id: "queue", label: "Review queue", href: "/review" },
  { id: "moderation", label: "Moderation", href: "/review?tab=moderation" },
];

function ReviewWorkspace() {
  const params = useSearchParams();
  const tab = params.get("tab") === "moderation" ? "moderation" : "queue";
  return (
    <Shell
      title="Review"
      subtitle="Quality review queue and moderation reports. Approval runs the existing publication validation."
    >
      <SectionTabs label="Review sections" tabs={REVIEW_TABS} active={tab} />
      {tab === "queue" ? <ReviewQueue /> : <MomentsManager view="reports" />}
    </Shell>
  );
}

export default function ReviewPage() {
  return (
    <Suspense fallback={<Loading label="Loading review…" />}>
      <ReviewWorkspace />
    </Suspense>
  );
}

function ReviewDetail({
  item,
  canEdit,
  onChanged,
}: {
  item: ReviewItem;
  canEdit: boolean;
  onChanged: () => void;
}) {
  const [dialog, setDialog] = useState<ActionName | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [draftPrompt, setDraftPrompt] = useState(item.prompt ?? "");
  const [draftOptions, setDraftOptions] = useState(
    item.options.map((option) => ({ label: option.label ?? "", isCorrect: Boolean(option.isCorrect) })),
  );
  const [draftSource, setDraftSource] = useState(String(item.payload.sourceReference ?? ""));
  const [editReason, setEditReason] = useState("");
  const open = ["pending", "factual_investigation", "regeneration_requested"].includes(item.reviewStatus);

  async function run(action: ActionName, reason: string, payload?: Record<string, unknown>) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const result = await api(`/v1/admin/cms/review/${item.id}/actions`, {
        method: "POST",
        body: JSON.stringify({ action, reason: reason || null, payload: payload ?? null }),
      });
      setDialog(null);
      setEditing(false);
      if (action === "approve") {
        setMessage(`Approved. Draft content ${result.momentId} was created through publication validation with status ${result.momentStatus}.`);
      } else if (result.message) {
        setMessage(result.message);
      } else {
        setMessage(`Saved. Review status is now ${String(result.reviewStatus).replaceAll("_", " ")}.`);
      }
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setBusy(false);
    }
  }

  async function resubmit() {
    const payload: Record<string, unknown> = {
      prompt: draftPrompt,
      options: draftOptions.map((option, index) => ({
        ...(typeof item.payload.options === "object" && Array.isArray(item.payload.options) && typeof item.payload.options[index] === "object"
          ? (item.payload.options[index] as object)
          : {}),
        label: option.label,
        isCorrect: option.isCorrect,
      })),
    };
    if (draftSource !== String(item.payload.sourceReference ?? "")) payload.sourceReference = draftSource || null;
    await run("edit_resubmit", editReason, payload);
  }

  const score = item.overallQualityScore;
  const dialogCopy: Record<
    ActionName,
    { title: string; label: string; reason: boolean; destructive?: boolean; description: string; reasonLabel?: string }
  > = {
    approve: {
      title: "Approve this candidate?",
      label: "Approve",
      reason: false,
      description:
        "The candidate is submitted to the existing publication validation. If it fails a mandatory quality, factual, topic or duplicate check, it stays unpublished.",
    },
    reject: {
      title: "Reject this candidate",
      label: "Reject",
      reason: true,
      destructive: true,
      description: "The candidate will not be published. The reason is stored in the audit log.",
    },
    request_regeneration: {
      title: "Request regeneration",
      label: "Request regeneration",
      reason: true,
      reasonLabel: "What should the new candidate fix?",
      description: "A regeneration request is queued for the next content refresh of this category and language.",
    },
    flag_factual: {
      title: "Flag for factual investigation",
      label: "Flag",
      reason: true,
      description: "The candidate stays unpublished and is marked for factual investigation.",
    },
    edit_resubmit: { title: "", label: "", reason: false, description: "" },
  };

  return (
    <div className="space-y-6">
      <Panel>
        <div className="flex flex-wrap items-center gap-2">
          <Badge value={item.reviewStatus} />
          <Badge value="format">{categoryLabel(item.category)}</Badge>
          <Badge value="format">{languageLabel(item.language)}</Badge>
          <Badge value="format">{item.format || item.momentType || "content"}</Badge>
          {item.contentType ? <Badge value="format">{item.contentType}</Badge> : null}
          <span className="ml-auto text-xs text-lilac">Created {formatDate(item.createdAt)}</span>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="success" disabled={!canEdit || !open || busy} onClick={() => setDialog("approve")}>
            Approve
          </Button>
          <Button variant="danger" disabled={!canEdit || !open || busy} onClick={() => setDialog("reject")}>
            Reject
          </Button>
          <Button disabled={!canEdit || !open || busy} onClick={() => setEditing((value) => !value)}>
            {editing ? "Close editor" : "Edit and resubmit"}
          </Button>
          <Button disabled={!canEdit || !open || busy} onClick={() => setDialog("request_regeneration")}>
            Request regeneration
          </Button>
          <Button disabled={!canEdit || !open || busy} onClick={() => setDialog("flag_factual")}>
            Flag for factual investigation
          </Button>
        </div>
        {!canEdit ? <p className="mt-3 text-xs text-lilac">Your role is read-only.</p> : null}
        {!open ? <p className="mt-3 text-xs text-lilac">This item has been decided and can no longer be changed.</p> : null}
        {message ? (
          <div className="mt-3">
            <Notice tone="success">{message}</Notice>
          </div>
        ) : null}
        {error && !dialog ? (
          <div className="mt-3">
            <Notice tone="error">{error}</Notice>
          </div>
        ) : null}
      </Panel>

      {editing ? (
        <Panel title="Edit candidate" description="The edited candidate is resubmitted to quality evaluation and publication validation.">
          <div className="space-y-3">
            <Field label="Prompt">
              <textarea className={`${inputClass} min-h-20`} value={draftPrompt} onChange={(event) => setDraftPrompt(event.target.value)} />
            </Field>
            <div className="space-y-2">
              <p className="font-mono text-xs uppercase tracking-wider text-lilac">Options</p>
              {draftOptions.map((option, index) => (
                <div key={index} className="flex items-center gap-2">
                  <input
                    className={`${inputClass} flex-1`}
                    value={option.label}
                    onChange={(event) =>
                      setDraftOptions(draftOptions.map((entry, i) => (i === index ? { ...entry, label: event.target.value } : entry)))
                    }
                  />
                  <label className="flex items-center gap-1 text-xs text-lilac">
                    <input
                      type="checkbox"
                      checked={option.isCorrect}
                      onChange={(event) =>
                        setDraftOptions(
                          draftOptions.map((entry, i) => ({
                            ...entry,
                            isCorrect: i === index ? event.target.checked : item.scoringMode === "correct_option" ? false : entry.isCorrect,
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
              <input className={inputClass} value={draftSource} onChange={(event) => setDraftSource(event.target.value)} />
            </Field>
            <Field label="Editorial note">
              <input className={inputClass} value={editReason} onChange={(event) => setEditReason(event.target.value)} />
            </Field>
            <Button variant="primary" disabled={busy || !draftPrompt.trim()} onClick={() => void resubmit()}>
              {busy ? "Resubmitting…" : "Resubmit for validation"}
            </Button>
          </div>
        </Panel>
      ) : null}

      <div className="grid gap-6 2xl:grid-cols-[1fr_380px]">
        <div className="space-y-6">
          <Panel title="Quality evaluation">
            <div className="flex items-end gap-4">
              <p
                className={`font-display text-5xl font-bold ${
                  score === null ? "text-lilac" : score >= 90 ? "text-lime" : score >= 75 ? "text-amber-200" : "text-pink-soft"
                }`}
              >
                {score === null ? "—" : number(score)}
              </p>
              <p className="pb-2 text-sm text-lilac">
                Overall score / 100{item.outcome ? ` · outcome: ${item.outcome}` : ""}
              </p>
            </div>
            <div className="mt-4 space-y-3">
              {DIMENSION_ORDER.map((key) => {
                const dimension = item.dimensions[key];
                const value = dimension?.score ?? null;
                return (
                  <div key={key} className="rounded-xl bg-card-alt p-3">
                    <div className="flex items-center justify-between text-sm">
                      <span className="font-medium">{DIMENSION_LABELS[key]}</span>
                      <span className="font-mono">{value === null ? "—" : number(value)}</span>
                    </div>
                    <div className="mt-2 h-2 rounded-full bg-ink">
                      <div
                        className="h-full rounded-full"
                        style={{
                          width: `${value ?? 0}%`,
                          background: value === null ? "#8f7fc0" : value >= 90 ? "#c6ff3d" : value >= 75 ? "#fcd34d" : "#ff4d8d",
                        }}
                      />
                    </div>
                    <p className="mt-2 text-xs text-lilac">{dimension?.explanation || "No explanation recorded."}</p>
                  </div>
                );
              })}
            </div>
          </Panel>

          <div className="grid gap-6 md:grid-cols-2">
            <Panel title="Factual verification">
              <dl className="space-y-2 text-sm">
                <div>
                  <dt className="text-xs text-lilac">Verification status</dt>
                  <dd>{item.verificationStatus ? <Badge value={item.verificationStatus === "verified" || item.verificationStatus === "human-verified" ? "approved" : "pending"}>{item.verificationStatus}</Badge> : "—"}</dd>
                </div>
                <div>
                  <dt className="text-xs text-lilac">Source references</dt>
                  <dd>
                    {item.sourceReferences.length ? (
                      <ul className="space-y-1">
                        {item.sourceReferences.map((source) => (
                          <li key={source} className="break-all">
                            {/^https?:\/\//.test(source) ? (
                              <a href={source} target="_blank" rel="noreferrer" className="text-pink underline">
                                {source}
                              </a>
                            ) : (
                              source
                            )}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <span className="text-lilac">No source reference recorded.</span>
                    )}
                  </dd>
                </div>
                {item.explanation ? (
                  <div>
                    <dt className="text-xs text-lilac">Explanation</dt>
                    <dd>{item.explanation}</dd>
                  </div>
                ) : null}
              </dl>
            </Panel>
            <Panel title="Duplicate detection">
              <Badge value={item.duplicateDetection.duplicateDetected ? "rejected" : "approved"}>
                {item.duplicateDetection.duplicateDetected ? "Duplicate detected" : "No duplicate detected"}
              </Badge>
              {item.duplicateDetection.reasons.length ? (
                <ul className="mt-2 list-disc pl-5 text-sm">
                  {item.duplicateDetection.reasons.map((reason) => (
                    <li key={reason}>{reason}</li>
                  ))}
                </ul>
              ) : null}
              <p className="mt-2 text-xs text-lilac">
                {item.duplicateDetection.originalityExplanation || "No originality explanation recorded."}
              </p>
            </Panel>
          </div>

          <Panel title="Rejection reasons and suggested improvements">
            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <p className="mb-2 text-xs uppercase tracking-wider text-lilac">Reasons</p>
                {item.rejectionReasons.filter(Boolean).length ? (
                  <ul className="flex flex-wrap gap-2">
                    {item.rejectionReasons.filter(Boolean).map((reason) => (
                      <li key={reason}>
                        <Badge value="rejected">{reason}</Badge>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-lilac">None recorded.</p>
                )}
              </div>
              <div>
                <p className="mb-2 text-xs uppercase tracking-wider text-lilac">Suggested improvements</p>
                {item.suggestedImprovements.length ? (
                  <ul className="list-disc space-y-1 pl-5 text-sm">
                    {item.suggestedImprovements.map((suggestion) => (
                      <li key={suggestion}>{suggestion}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-lilac">None recorded.</p>
                )}
              </div>
            </div>
          </Panel>

          <Panel title="Topic and generation batch">
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              <Info label="Topic" value={item.topicName || "—"} />
              <Info
                label="Topic status"
                value={item.topicStatus ? <Badge value={item.topicStatus.toLowerCase()}>{item.topicStatus}</Badge> : "—"}
              />
              <Info label="Topic ID" value={<span className="font-mono text-xs">{item.topicId || "—"}</span>} />
              <Info label="Generation batch" value={<span className="font-mono text-xs">{item.generationBatchId || "—"}</span>} />
              <Info label="Review ID" value={<span className="font-mono text-xs">{item.id}</span>} />
              <Info label="Tags" value={item.tags.join(", ") || "—"} />
            </dl>
          </Panel>

          <details className="rounded-2xl border border-line bg-card p-5">
            <summary className="cursor-pointer font-display text-lg font-bold">Complete content payload</summary>
            <div className="mt-3">
              <JsonBlock value={item.payload} />
            </div>
          </details>

          {item.history?.length || item.regenerationRequests?.length ? (
            <Panel title="Review history">
              <ul className="space-y-2 text-sm">
                {item.history?.map((entry) => (
                  <li key={entry.id} className="rounded-xl bg-card-alt p-3">
                    <span className="font-medium">{entry.action}</span> by {entry.actor_label}
                    <span className="ml-2 text-xs text-lilac">{formatDate(entry.created_at)}</span>
                    {entry.reason ? <p className="mt-1 text-lilac">{entry.reason}</p> : null}
                  </li>
                ))}
                {item.regenerationRequests?.map((request) => (
                  <li key={request.id} className="rounded-xl bg-card-alt p-3">
                    Regeneration request <Badge value={request.status} />
                    <span className="ml-2 text-xs text-lilac">{formatDate(request.created_at)}</span>
                    {request.reason ? <p className="mt-1 text-lilac">{request.reason}</p> : null}
                  </li>
                ))}
              </ul>
            </Panel>
          ) : null}
        </div>
        <div className="2xl:sticky 2xl:top-6 2xl:self-start">
          <Panel title="Mobile card preview">
            <ContentPreview
              prompt={item.prompt}
              options={item.options}
              category={item.category}
              language={item.language}
              format={item.format}
              imageUrl={item.promptImageUrl}
              media={reviewMedia(item.details, item.payload)}
              videoUrl={item.promptVideoUrl}
              isQuiz={item.scoringMode === "correct_option" || item.tags.some((tag) => tag === "quiz" || tag === "trivia")}
            />
          </Panel>
        </div>
      </div>

      {dialog && dialog !== "edit_resubmit" ? (
        <ConfirmDialog
          open
          title={dialogCopy[dialog].title}
          description={dialogCopy[dialog].description}
          confirmLabel={dialogCopy[dialog].label}
          destructive={dialogCopy[dialog].destructive}
          requireReason={dialogCopy[dialog].reason}
          reasonLabel={dialogCopy[dialog].reasonLabel}
          busy={busy}
          error={error}
          onCancel={() => {
            setDialog(null);
            setError(null);
          }}
          onConfirm={(reason) => void run(dialog, reason)}
        />
      ) : null}
    </div>
  );
}

function Info({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-lilac">{label}</dt>
      <dd className="mt-0.5">{value}</dd>
    </div>
  );
}
