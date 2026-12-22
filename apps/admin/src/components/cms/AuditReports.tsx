"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useAdmin } from "@/components/cms/AuthGate";
import { useApi } from "@/components/cms/hooks";
import {
  Badge,
  Button,
  Empty,
  ErrorState,
  Field,
  inputClass,
  JsonBlock,
  Loading,
  Notice,
  Panel,
  Table,
} from "@/components/cms/ui";
import { api, cmsPath } from "@/lib/api";
import { categoryLabel, formatDate, languageLabel, number } from "@/lib/cms";

type Finding = { key: string; title: string; severity: string; detail: string; count: number };
type Example = { kind: string; id: string; prompt: string | null; note: string; category?: string | null; language?: string | null };
type ActionItem = { text: string; owner: string | null; done: boolean };

type Audit = {
  id: string;
  cadence: "daily" | "weekly" | "monthly";
  periodStart: string;
  periodEnd: string;
  findings: Finding[];
  metrics: Record<string, unknown>;
  examples: Example[];
  adminNotes: string | null;
  actionItems: ActionItem[];
  owner: string | null;
  status: string;
  createdAt: string;
  updatedAt: string;
  completedAt: string | null;
};

type AuditDetail = Audit & {
  comparison: {
    previousAuditId: string;
    previousPeriodStart: string;
    previousPeriodEnd: string;
    metrics: { key: string; previous: number | null; current: number | null; change: number | null }[];
  } | null;
  history: { id: string; actor: string; action: string; createdAt: string; reason: string | null }[];
};

const CADENCES: { value: Audit["cadence"]; label: string; scope: string[] }[] = [
  {
    value: "daily",
    label: "Daily",
    scope: ["Failed generation jobs", "Urgent factual issues", "Pending reviews", "Expired content still requiring attention"],
  },
  {
    value: "weekly",
    label: "Weekly",
    scope: ["Weak content patterns", "Category-level quality", "Language quality", "Repeated concepts", "Content with high skip rates"],
  },
  {
    value: "monthly",
    label: "Monthly",
    scope: ["Retention and engagement trends", "Category demand", "Generation costs", "Content quality improvements", "Editorial recommendations"],
  },
];

const SEVERITY: Record<string, string> = {
  high: "rejected",
  medium: "pending",
  info: "processing",
  ok: "approved",
};

type RepeatedItem = {
  kind: string;
  id: string;
  prompt: string | null;
  category: string | null;
  language: string | null;
  contentType: string | null;
  createdAt: string | null;
  conceptFirstSeenAt: string | null;
  conceptCopies: number;
  reuseEligible: boolean;
  reuseRejectionReason: string | null;
  recommendation: string;
};

type RepeatedReport = {
  liveCards: number;
  liveCardsReusingEarlierConcept: number;
  liveCardsMissingTopic: number;
  liveCardsMissingConceptId: number;
  liveCardsMissingQuality: number;
  liveRecommendations: Record<string, number>;
  approvedGameItems: number;
  gameItemsReusingEarlierConcept: number;
  gameItemRecommendations: Record<string, number>;
  repeated: RepeatedItem[];
  repeatedTotal: number;
  note: string;
};

export function RepeatedConceptReport() {
  const { data, error, loading, reload } = useApi<RepeatedReport>(cmsPath("/lifecycle/repeated-concepts", { scope: "live", limit: 100 }));
  return (
    <div className="mt-6">
      <Panel title="Repeated concepts and reintroduced content">
        <p className="mb-3 text-sm text-lilac">
          Live feed cards whose concept appeared in an earlier record, including older content recreated with a new ID.
          Recommendations are for manual review and do not change content.
        </p>
        {error ? <ErrorState message={error} onRetry={reload} /> : null}
        {loading && !data ? <Loading label="Loading repeated concepts…" /> : null}
        {data ? (
          <>
            <dl className="mb-4 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-xl bg-card-alt p-3"><dt className="text-xs text-lilac">Live cards</dt><dd className="font-mono">{data.liveCards}</dd></div>
              <div className="rounded-xl bg-card-alt p-3"><dt className="text-xs text-lilac">Live cards reusing an earlier concept</dt><dd className="font-mono">{data.liveCardsReusingEarlierConcept}</dd></div>
              <div className="rounded-xl bg-card-alt p-3"><dt className="text-xs text-lilac">Live cards missing topic metadata</dt><dd className="font-mono">{data.liveCardsMissingTopic}</dd></div>
              <div className="rounded-xl bg-card-alt p-3"><dt className="text-xs text-lilac">Approved game items</dt><dd className="font-mono">{data.approvedGameItems}</dd></div>
              <div className="rounded-xl bg-card-alt p-3"><dt className="text-xs text-lilac">Live recommendations</dt><dd>{Object.entries(data.liveRecommendations).map(([key, count]) => `${key}: ${count}`).join(" · ") || "—"}</dd></div>
              <div className="rounded-xl bg-card-alt p-3"><dt className="text-xs text-lilac">Game item recommendations</dt><dd>{Object.entries(data.gameItemRecommendations).map(([key, count]) => `${key}: ${count}`).join(" · ") || "—"}</dd></div>
            </dl>
            {data.repeated.length ? (
              <Table head={["Content", "Category", "Language", "Type", "Created", "Concept first seen", "Copies", "Reuse", "Recommendation"]}>
                {data.repeated.map((item) => (
                  <tr key={`${item.kind}-${item.id}`}>
                    <td className="max-w-md px-3 py-2">
                      <Link href={`/library/${item.kind}/${encodeURIComponent(item.id)}`} className="line-clamp-2 hover:text-pink">{item.prompt}</Link>
                    </td>
                    <td className="px-3 py-2">{categoryLabel(item.category)}</td>
                    <td className="px-3 py-2">{languageLabel(item.language)}</td>
                    <td className="px-3 py-2 text-lilac">{item.contentType || "—"}</td>
                    <td className="px-3 py-2 text-xs text-lilac">{formatDate(item.createdAt, false)}</td>
                    <td className="px-3 py-2 text-xs text-lilac">{formatDate(item.conceptFirstSeenAt, false)}</td>
                    <td className="px-3 py-2 font-mono">{item.conceptCopies}</td>
                    <td className="px-3 py-2 text-xs">{item.reuseEligible ? "Eligible" : item.reuseRejectionReason || "Not eligible"}</td>
                    <td className="px-3 py-2"><Badge value={item.recommendation === "reusable" ? "published" : "pending"}>{item.recommendation}</Badge></td>
                  </tr>
                ))}
              </Table>
            ) : (
              <Empty title="No repeated concepts among live cards" />
            )}
            <p className="mt-3 text-xs text-lilac">Showing {data.repeated.length} of {data.repeatedTotal}. {data.note}</p>
          </>
        ) : null}
      </Panel>
    </div>
  );
}

export function AuditReports() {
  const { session } = useAdmin();
  const canEdit = Boolean(session?.permissions.edit);
  const [cadence, setCadence] = useState<Audit["cadence"]>("daily");
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");

  const listPath = useMemo(() => cmsPath("/audits", { cadence }), [cadence]);
  const list = useApi<{ audits: Audit[]; available: boolean }>(listPath);
  const detail = useApi<AuditDetail>(selected ? cmsPath(`/audits/${selected}`) : null);

  async function generate(refresh = false) {
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, unknown> = { cadence, refresh };
      if (refresh && detail.data) {
        body.periodStart = detail.data.periodStart;
        body.periodEnd = detail.data.periodEnd;
      } else if (customStart && customEnd) {
        body.periodStart = new Date(`${customStart}T00:00:00Z`).toISOString();
        body.periodEnd = new Date(`${customEnd}T00:00:00Z`).toISOString();
      }
      const result = (await api("/v1/admin/cms/audits", { method: "POST", body: JSON.stringify(body) })) as Audit;
      setSelected(result.id);
      await list.reload();
      await detail.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate audit");
    } finally {
      setBusy(false);
    }
  }

  const current = CADENCES.find((item) => item.value === cadence)!;

  return (
    <div>
      <div className="mb-6 grid gap-3 md:grid-cols-3">
        {CADENCES.map((item) => (
          <button
            key={item.value}
            type="button"
            onClick={() => {
              setCadence(item.value);
              setSelected(null);
            }}
            className={`rounded-2xl border p-4 text-left ${
              cadence === item.value ? "border-pink bg-card-alt" : "border-line bg-card hover:border-pink/50"
            }`}
          >
            <p className="font-display text-lg font-bold">{item.label}</p>
            <ul className="mt-2 space-y-0.5 text-xs text-lilac">
              {item.scope.map((scope) => (
                <li key={scope}>• {scope}</li>
              ))}
            </ul>
          </button>
        ))}
      </div>

      <Panel
        title={`Generate ${current.label.toLowerCase()} audit`}
        description="By default the audit covers the most recent completed day, ISO week or calendar month. Choose dates to audit another period."
        className="mb-6"
      >
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Period start (optional)">
            <input type="date" className={inputClass} value={customStart} onChange={(event) => setCustomStart(event.target.value)} />
          </Field>
          <Field label="Period end, exclusive (optional)">
            <input type="date" className={inputClass} value={customEnd} onChange={(event) => setCustomEnd(event.target.value)} />
          </Field>
          <Button variant="primary" disabled={!canEdit || busy || Boolean(customStart) !== Boolean(customEnd)} onClick={() => void generate(false)}>
            {busy ? "Generating…" : "Generate audit"}
          </Button>
          {detail.data && detail.data.status !== "completed" ? (
            <Button disabled={!canEdit || busy} onClick={() => void generate(true)}>
              Refresh findings for selected audit
            </Button>
          ) : null}
        </div>
        {error ? (
          <div className="mt-3">
            <Notice tone="error">{error}</Notice>
          </div>
        ) : null}
      </Panel>

      {list.data && !list.data.available ? (
        <div className="mb-4">
          <Notice tone="error">Audit history storage is unavailable until migration 0022_editorial_cms.sql is applied.</Notice>
        </div>
      ) : null}

      <div className="grid gap-6 xl:grid-cols-[360px_1fr]">
        <div>
          {list.error ? <ErrorState message={list.error} onRetry={list.reload} /> : null}
          {list.loading && !list.data ? <Loading /> : null}
          {list.data && !list.data.audits.length ? <Empty title={`No ${current.label.toLowerCase()} audits yet`} /> : null}
          <ul className="space-y-2">
            {list.data?.audits.map((audit) => (
              <li key={audit.id}>
                <button
                  type="button"
                  onClick={() => setSelected(audit.id)}
                  className={`w-full rounded-2xl border p-4 text-left ${
                    selected === audit.id ? "border-pink bg-card-alt" : "border-line bg-card hover:border-pink/50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium">
                      {formatDate(audit.periodStart, false)} – {formatDate(audit.periodEnd, false)}
                    </span>
                    <Badge value={audit.status} />
                  </div>
                  <p className="mt-1 text-xs text-lilac">
                    Owner: {audit.owner || "Unassigned"} · {audit.findings.filter((finding) => finding.count > 0).length} findings with items
                  </p>
                  {audit.completedAt ? <p className="text-xs text-lilac">Completed {formatDate(audit.completedAt)}</p> : null}
                </button>
              </li>
            ))}
          </ul>
        </div>
        <div>
          {!selected ? (
            <Empty title="Select an audit" description="Open a saved audit to review findings, add notes and action items, and compare with the previous period." />
          ) : detail.error ? (
            <ErrorState message={detail.error} onRetry={detail.reload} />
          ) : !detail.data ? (
            <Loading />
          ) : (
            <AuditWorkspace
              key={detail.data.id + detail.data.updatedAt}
              audit={detail.data}
              canEdit={canEdit}
              onSaved={() => {
                void detail.reload();
                void list.reload();
              }}
              onOpen={setSelected}
            />
          )}
        </div>
      </div>
    </div>
  );
}

function AuditWorkspace({
  audit,
  canEdit,
  onSaved,
  onOpen,
}: {
  audit: AuditDetail;
  canEdit: boolean;
  onSaved: () => void;
  onOpen: (id: string) => void;
}) {
  const [notes, setNotes] = useState(audit.adminNotes ?? "");
  const [owner, setOwner] = useState(audit.owner ?? "");
  const [status, setStatus] = useState(audit.status);
  const [items, setItems] = useState<ActionItem[]>(audit.actionItems ?? []);
  const [newItem, setNewItem] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function save(nextStatus = status) {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await api(`/v1/admin/cms/audits/${audit.id}`, {
        method: "PATCH",
        body: JSON.stringify({ adminNotes: notes, owner, status: nextStatus, actionItems: items }),
      });
      setStatus(nextStatus);
      setMessage(nextStatus === "completed" ? "Audit marked complete." : "Audit saved.");
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setBusy(false);
    }
  }

  const scalarMetrics = Object.entries(audit.metrics).filter(
    ([, value]) => value === null || ["number", "string", "boolean"].includes(typeof value),
  );

  return (
    <div className="space-y-6">
      <Panel>
        <div className="flex flex-wrap items-center gap-2">
          <Badge value={audit.cadence}>{audit.cadence}</Badge>
          <Badge value={audit.status} />
          <span className="text-sm">
            Review period: {formatDate(audit.periodStart)} → {formatDate(audit.periodEnd)}
          </span>
        </div>
        <p className="mt-2 text-xs text-lilac">
          Generated {formatDate(audit.createdAt)} · Updated {formatDate(audit.updatedAt)}
          {audit.completedAt ? ` · Completed ${formatDate(audit.completedAt)}` : ""}
        </p>
      </Panel>

      <Panel title="Generated findings">
        <ul className="space-y-3">
          {audit.findings.map((finding) => (
            <li key={finding.key} className="rounded-xl border border-line p-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge value={SEVERITY[finding.severity] ?? "draft"}>{finding.severity}</Badge>
                <span className="font-medium">{finding.title}</span>
                <span className="ml-auto font-mono text-sm">{finding.count}</span>
              </div>
              <p className="mt-1 text-sm text-lilac">{finding.detail}</p>
            </li>
          ))}
        </ul>
      </Panel>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="Supporting metrics">
          {scalarMetrics.length ? (
            <dl className="grid grid-cols-2 gap-2 text-sm">
              {scalarMetrics.map(([key, value]) => (
                <div key={key} className="rounded-xl bg-card-alt p-3">
                  <dt className="text-xs text-lilac">{key.replace(/([A-Z])/g, " $1").toLowerCase()}</dt>
                  <dd className="font-mono">{typeof value === "number" ? number(value, 3) : String(value ?? "—")}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <Empty title="No metrics" />
          )}
          {Object.entries(audit.metrics)
            .filter(([, value]) => value && typeof value === "object")
            .map(([key, value]) => (
              <details key={key} className="mt-3">
                <summary className="cursor-pointer text-sm text-pink">{key.replace(/([A-Z])/g, " $1").toLowerCase()}</summary>
                <div className="mt-2">
                  <JsonBlock value={value} />
                </div>
              </details>
            ))}
        </Panel>
        <Panel title="Comparison with previous period">
          {audit.comparison ? (
            <>
              <button
                type="button"
                className="mb-3 text-sm text-pink underline"
                onClick={() => onOpen(audit.comparison!.previousAuditId)}
              >
                Previous audit: {formatDate(audit.comparison.previousPeriodStart, false)} –{" "}
                {formatDate(audit.comparison.previousPeriodEnd, false)}
              </button>
              <Table head={["Metric", "Previous", "Current", "Change"]}>
                {audit.comparison.metrics.map((row) => (
                  <tr key={row.key}>
                    <td className="px-3 py-2">{row.key.replace(/([A-Z])/g, " $1").toLowerCase()}</td>
                    <td className="px-3 py-2 font-mono">{row.previous === null ? "—" : number(row.previous, 3)}</td>
                    <td className="px-3 py-2 font-mono">{row.current === null ? "—" : number(row.current, 3)}</td>
                    <td className={`px-3 py-2 font-mono ${row.change && row.change < 0 ? "text-pink-soft" : row.change ? "text-lime" : ""}`}>
                      {row.change === null ? "—" : `${row.change > 0 ? "+" : ""}${number(row.change, 3)}`}
                    </td>
                  </tr>
                ))}
              </Table>
            </>
          ) : (
            <Empty title="No earlier audit of this cadence to compare" />
          )}
        </Panel>
      </div>

      <Panel title="Content examples">
        {audit.examples.length ? (
          <ul className="space-y-2">
            {audit.examples.map((example, index) => (
              <li key={`${example.kind}-${example.id}-${index}`} className="rounded-xl bg-card-alt p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge value="draft">{example.kind.replaceAll("-", " ")}</Badge>
                  {example.category ? <span className="text-xs text-lilac">{categoryLabel(example.category)}</span> : null}
                  {example.language ? <span className="text-xs text-lilac">{languageLabel(example.language)}</span> : null}
                  {example.kind === "moment" ? (
                    <Link href={`/library/moment/${example.id}`} className="ml-auto text-xs text-pink underline">
                      Open content
                    </Link>
                  ) : null}
                  {example.kind === "review" ? (
                    <Link href="/review" className="ml-auto text-xs text-pink underline">
                      Open review queue
                    </Link>
                  ) : null}
                </div>
                {example.prompt ? <p className="mt-1">{example.prompt}</p> : null}
                <p className="mt-1 text-lilac">{example.note}</p>
              </li>
            ))}
          </ul>
        ) : (
          <Empty title="No content examples for this period" />
        )}
      </Panel>

      <Panel title="Notes, action items and ownership">
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Owner">
            <input className={inputClass} value={owner} disabled={!canEdit} onChange={(event) => setOwner(event.target.value)} />
          </Field>
          <Field label="Status">
            <select className={inputClass} value={status} disabled={!canEdit} onChange={(event) => setStatus(event.target.value)}>
              <option value="open">Open</option>
              <option value="in_progress">In progress</option>
              <option value="completed">Completed</option>
            </select>
          </Field>
        </div>
        <div className="mt-4">
          <Field label="Admin notes">
            <textarea
              className={`${inputClass} min-h-28`}
              value={notes}
              disabled={!canEdit}
              onChange={(event) => setNotes(event.target.value)}
            />
          </Field>
        </div>
        <div className="mt-4">
          <p className="mb-2 font-mono text-xs uppercase tracking-wider text-lilac">Action items</p>
          <ul className="space-y-2">
            {items.map((item, index) => (
              <li key={index} className="flex flex-wrap items-center gap-2 rounded-xl bg-card-alt p-2 text-sm">
                <input
                  type="checkbox"
                  checked={item.done}
                  disabled={!canEdit}
                  onChange={(event) => setItems(items.map((entry, i) => (i === index ? { ...entry, done: event.target.checked } : entry)))}
                />
                <span className={`flex-1 ${item.done ? "text-lilac line-through" : ""}`}>{item.text}</span>
                <input
                  className={`${inputClass} w-40`}
                  placeholder="Owner"
                  value={item.owner ?? ""}
                  disabled={!canEdit}
                  onChange={(event) =>
                    setItems(items.map((entry, i) => (i === index ? { ...entry, owner: event.target.value || null } : entry)))
                  }
                />
                {canEdit ? (
                  <button type="button" className="text-xs text-pink-soft" onClick={() => setItems(items.filter((_, i) => i !== index))}>
                    Remove
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
          {canEdit ? (
            <form
              className="mt-2 flex gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                if (!newItem.trim()) return;
                setItems([...items, { text: newItem.trim(), owner: null, done: false }]);
                setNewItem("");
              }}
            >
              <input
                className={`${inputClass} flex-1`}
                placeholder="Add an action item"
                value={newItem}
                onChange={(event) => setNewItem(event.target.value)}
              />
              <Button type="submit">Add</Button>
            </form>
          ) : null}
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="primary" disabled={!canEdit || busy} onClick={() => void save()}>
            {busy ? "Saving…" : "Save"}
          </Button>
          {audit.status !== "completed" ? (
            <Button variant="success" disabled={!canEdit || busy} onClick={() => void save("completed")}>
              Mark complete
            </Button>
          ) : null}
        </div>
        {message ? (
          <div className="mt-3">
            <Notice tone="success">{message}</Notice>
          </div>
        ) : null}
        {error ? (
          <div className="mt-3">
            <Notice tone="error">{error}</Notice>
          </div>
        ) : null}
      </Panel>

      {audit.history.length ? (
        <Panel title="Change history">
          <ul className="space-y-1 text-sm">
            {audit.history.map((entry) => (
              <li key={entry.id} className="flex flex-wrap gap-2">
                <span className="font-medium">{entry.action}</span>
                <span className="text-lilac">by {entry.actor}</span>
                <span className="ml-auto text-xs text-lilac">{formatDate(entry.createdAt)}</span>
              </li>
            ))}
          </ul>
        </Panel>
      ) : null}
    </div>
  );
}
