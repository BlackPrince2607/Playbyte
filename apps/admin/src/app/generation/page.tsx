"use client";

import { useMemo, useState } from "react";
import { useAdmin } from "@/components/cms/AuthGate";
import { defaultFilters, FilterState, Filters } from "@/components/cms/Filters";
import { GameInventorySummary, GameRunDetails } from "@/components/cms/GameMetrics";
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
  Loading,
  Notice,
  Panel,
  Stat,
  Table,
} from "@/components/cms/ui";
import { api, cmsPath } from "@/lib/api";
import { categoryLabel, formatDate, languageLabel, number, percent, runNotes } from "@/lib/cms";
import { type GameRunMetrics, type HiddenGameItem, type Tally, gameCountCells, gameExtraCounts, gameRunMetrics, reasonLabel, tallyText } from "@/lib/gameMetrics";

type Run = {
  id: string;
  status: string;
  category: string | null;
  language: string | null;
  triggerReason: string | null;
  candidates: number;
  approved: number;
  rejected: number;
  loggedRejections: number;
  modelCalls: number;
  estimatedCostUsd: number | null;
  startedAt: string | null;
  finishedAt: string | null;
  notes: string | null;
  errors: string[];
  rejectionDetails: { id: string; stage: string; reason: string; prompt: string | null; reviewStatus: string | null }[];
};

type Demand = {
  category: string;
  language: string;
  inventory: number;
  minimumInventory: number;
  targetInventory: number;
  demandScore: number;
  generationReason: string;
  needsGeneration: boolean;
  selectedUsers: number;
  belowMinimum: boolean;
  generationSuccessRate: number | null;
  estimatedGenerationCostUsd: number;
};

type Request = {
  id: string;
  kind: string;
  status: string;
  category: string | null;
  language: string | null;
  reviewId: string | null;
  requestedBy: string | null;
  reason: string | null;
  createdAt: string | null;
  finishedAt: string | null;
  details: { dispatch?: { dispatched: boolean; detail: string } } | null;
};

function nextScheduledRun(now = new Date()) {
  const next = new Date(now);
  next.setUTCMinutes(0, 0, 0);
  next.setUTCHours(next.getUTCHours() + (4 - (next.getUTCHours() % 4)));
  return next;
}

type Generation = {
  runs: Run[];
  totals: {
    runs: number;
    candidates: number;
    approved: number;
    rejected: number;
    modelCalls: number;
    estimatedCostUsd: number;
    failed: number;
    byStatus: Record<string, number>;
  };
  demand: Demand[];
  inventoryUnavailable: string | null;
  requests: Request[];
  requestsAvailable: boolean;
  runningJobs: number;
  workflowDispatchConfigured: boolean;
  gameInventory?: {
    unavailable?: string;
    checkedAt?: string | null;
    rejected?: HiddenGameItem[];
    hiddenByCategory?: Tally;
    generation24h?: { jobs?: number; counts?: Tally; rejectionCategories?: Tally };
    packs?: Record<
      string,
      {
        generationMode?: string;
        locales?: Record<
          string,
          {
            approved?: number;
            available?: number;
            consumed?: number;
            rejected?: number;
            minimum?: number;
            target?: number;
            maximum?: number;
            lastInventoryCheck?: string | null;
            lastGenerationAt?: string | null;
            candidatesGenerated?: number;
            approvedGenerated?: number;
            rejectedGenerated?: number;
            validatedGenerated?: number | null;
            heldGenerated?: number | null;
            lastGenerationRunId?: string | null;
            lastGenerationMetrics?: GameRunMetrics | null;
            rejectionCategories?: Tally;
            verificationFailureCategories?: Tally;
            rejectionReasons?: Record<string, number>;
            generationFailure?: string | null;
            nextEligibleAt?: string | null;
            inventoryHealth?: string;
            generationMode?: string;
          }
        >;
      }
    >;
  };
};

export default function GenerationPage() {
  const { session } = useAdmin();
  const [filters, setFilters] = useState<FilterState>(() => defaultFilters(30));
  const [status, setStatus] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);
  const [trigger, setTrigger] = useState<"plan" | "refresh" | null>(null);
  const [cancelId, setCancelId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const path = useMemo(
    () =>
      cmsPath("/generation", {
        from: filters.from,
        to: filters.to,
        category: filters.category,
        language: filters.language,
        status,
      }),
    [filters, status],
  );
  const { data, error: loadError, loading, reload } = useApi<Generation>(path);
  const canAdmin = Boolean(session?.permissions.administer);

  async function requestGeneration(kind: "plan" | "refresh", reason: string) {
    setBusy(true);
    setError(null);
    try {
      const result = await api("/v1/admin/cms/generation/requests", {
        method: "POST",
        body: JSON.stringify({ kind, reason, confirm: true }),
      });
      setTrigger(null);
      setMessage(`Request queued. ${result.dispatch?.detail ?? ""}`);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      setBusy(false);
    }
  }

  async function cancel(reason: string) {
    if (!cancelId) return;
    setBusy(true);
    setError(null);
    try {
      await api(`/v1/admin/cms/generation/requests/${cancelId}/cancel`, {
        method: "POST",
        body: JSON.stringify({ reason, confirm: true }),
      });
      setCancelId(null);
      setMessage("Request cancelled.");
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cancel failed");
    } finally {
      setBusy(false);
    }
  }

  const activeRequest = data?.requests.find(
    (request) => (request.kind === "plan" || request.kind === "refresh") && ["queued", "processing"].includes(request.status),
  );

  return (
    <Shell
      title="Generation"
      subtitle="Generation runs, inventory health, manual requests and failures."
      actions={
        <>
          <Button
            disabled={!canAdmin || Boolean(activeRequest) || Boolean(data?.runningJobs)}
            onClick={() => {
              setError(null);
              setTrigger("plan");
            }}
            title={canAdmin ? undefined : "Requires the admin role"}
          >
            Trigger generation plan
          </Button>
          <Button
            variant="primary"
            disabled={!canAdmin || Boolean(activeRequest) || Boolean(data?.runningJobs)}
            onClick={() => {
              setError(null);
              setTrigger("refresh");
            }}
            title={canAdmin ? undefined : "Requires the admin role"}
          >
            Trigger content refresh
          </Button>
        </>
      }
    >
      <Filters value={filters} onChange={setFilters}>
        <Field label="Run status">
          <select className={inputClass} value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">All statuses</option>
            <option value="running">Running</option>
            <option value="published">Published</option>
            <option value="partial">Partial</option>
            <option value="failed">Failed</option>
          </select>
        </Field>
      </Filters>

      {message ? (
        <div className="mb-4">
          <Notice tone="success">{message}</Notice>
        </div>
      ) : null}
      {data && (activeRequest || data.runningJobs > 0) ? (
        <div className="mb-4">
          <Notice>
            {activeRequest
              ? `A manual ${activeRequest.kind} request is ${activeRequest.status}. New manual requests are blocked until it finishes.`
              : `${data.runningJobs} generation job${data.runningJobs === 1 ? " is" : "s are"} running. New manual requests are blocked until they finish.`}
          </Notice>
        </div>
      ) : null}
      {loadError ? <ErrorState message={loadError} onRetry={reload} /> : null}
      {loading && !data ? <Loading label="Loading generation runs…" /> : null}

      {data ? (
        <div className={`space-y-6 ${loading ? "opacity-60" : ""}`}>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Last run"
              value={data.runs[0] ? <Badge value={data.runs[0].status} /> : "—"}
              hint={
                data.runs[0]
                  ? `${formatDate(data.runs[0].startedAt)} · ${data.runs[0].category ? categoryLabel(data.runs[0].category) : "All categories"} · ${data.runs[0].language ? languageLabel(data.runs[0].language) : "All languages"}`
                  : "No run in this period"
              }
            />
            <Stat label="Next scheduled run" value={formatDate(nextScheduledRun().toISOString())} hint="Every 4 hours" />
            <Stat
              label="Candidates"
              value={number(data.totals.candidates)}
              hint={`${number(data.totals.approved)} approved · ${number(data.totals.rejected)} rejected`}
            />
            <Stat
              label="Estimated cost"
              value={`$${data.totals.estimatedCostUsd.toFixed(3)}`}
              hint={`${data.totals.failed} failed runs · ${data.totals.modelCalls} model calls`}
              tone={data.totals.failed ? "bad" : "default"}
            />
            <Stat
              label="Inventory health"
              value={
                data.demand.some((row) => row.needsGeneration)
                  ? `${data.demand.filter((row) => row.needsGeneration).length} need generation`
                  : "Healthy"
              }
              hint={`${data.demand.length} category and language combinations`}
              tone={data.demand.some((row) => row.needsGeneration) ? "warn" : "good"}
            />
            <Stat label="Run status" value={Object.entries(data.totals.byStatus).map(([key, count]) => `${key} ${count}`).join(" · ") || "—"} hint={`${number(data.totals.runs)} runs`} />
          </div>

          <Panel title="Generation runs">
            {data.runs.length ? (
              <Table
                head={["Started", "Status", "Category", "Language", "Trigger", "Candidates", "Approved", "Rejected", "Calls", "Cost", ""]}
              >
                {data.runs.flatMap((run) => {
                  const rows = [
                    <tr key={run.id} className={run.status === "failed" ? "bg-pink/5" : ""}>
                      <td className="whitespace-nowrap px-3 py-2 text-xs">{formatDate(run.startedAt)}</td>
                      <td className="px-3 py-2">
                        <Badge value={run.status} />
                      </td>
                      <td className="px-3 py-2">{run.category ? categoryLabel(run.category) : "All"}</td>
                      <td className="px-3 py-2">{run.language ? languageLabel(run.language) : "—"}</td>
                      <td className="px-3 py-2 text-lilac">{run.triggerReason || "—"}</td>
                      <td className="px-3 py-2 font-mono">{run.candidates}</td>
                      <td className="px-3 py-2 font-mono text-lime">{run.approved}</td>
                      <td className="px-3 py-2 font-mono">{Math.max(run.rejected, run.loggedRejections)}</td>
                      <td className="px-3 py-2 font-mono">{run.modelCalls}</td>
                      <td className="px-3 py-2 font-mono">
                        {run.estimatedCostUsd === null ? "—" : `$${run.estimatedCostUsd.toFixed(3)}`}
                      </td>
                      <td className="px-3 py-2">
                        <button
                          type="button"
                          className="text-xs text-pink underline"
                          onClick={() => setExpanded(expanded === run.id ? null : run.id)}
                        >
                          {expanded === run.id ? "Hide details" : "Details"}
                        </button>
                      </td>
                    </tr>,
                  ];
                  if (expanded === run.id) {
                    const game = gameRunMetrics(run.notes);
                    rows.push(
                      <tr key={`${run.id}-details`}>
                        <td colSpan={11} className="bg-ink/40 px-4 py-3 text-sm">
                          <p className="font-mono text-xs text-lilac">Run {run.id}</p>
                          <p className="mt-1">Finished: {formatDate(run.finishedAt)}</p>
                          {run.status === "failed" && run.notes ? <p className="mt-1">Failure: {runNotes(run.notes).summary}</p> : null}
                          {game ? <GameRunDetails metrics={game} /> : null}
                          {(["counts", "images"] as const).map((group) => {
                            const rows = game ? [] : runNotes(run.notes)[group];
                            return rows.length ? (
                              <p key={group} className="mt-1 text-xs text-lilac">
                                {group === "counts" ? "Content" : "Images"}: {rows.map(([name, value]) => `${name} ${value}`).join(" · ")}
                              </p>
                            ) : null;
                          })}
                          <details className="mt-2">
                            <summary className="cursor-pointer text-xs text-pink">Technical log</summary>
                            <p className="mt-1">Notes: {run.notes || "—"}</p>
                            {run.errors.length ? (
                              <p className="mt-1 text-pink-soft">Errors: {run.errors.join("; ")}</p>
                            ) : null}
                          </details>
                          {run.rejectionDetails.length ? (
                            <ul className="mt-2 space-y-1">
                              {run.rejectionDetails.map((rejection) => (
                                <li key={rejection.id} className="rounded-lg bg-card-alt p-2">
                                  <Badge value={rejection.stage === "human-review" ? "pending" : "rejected"}>{rejection.stage}</Badge>{" "}
                                  <span className="font-mono text-xs">{rejection.reason}</span>
                                  {rejection.prompt ? <span className="text-lilac"> — {rejection.prompt}</span> : null}
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <p className="mt-1 text-lilac">No rejection records linked to this run.</p>
                          )}
                        </td>
                      </tr>,
                    );
                  }
                  return rows;
                })}
              </Table>
            ) : (
              <Empty title="No generation runs in this period" />
            )}
          </Panel>

          <Panel
            title="Inventory levels and generation demand"
            description={
              data.inventoryUnavailable
                ? `Inventory report unavailable: ${data.inventoryUnavailable}`
                : "Demand-aware decisions for each category and language."
            }
          >
            {data.demand.length ? (
              <Table head={["Category", "Language", "Inventory", "Min / target", "Demand", "Selections", "Reason", "Success", "Cost", "Decision"]}>
                {data.demand.map((row) => (
                  <tr key={`${row.category}-${row.language}`}>
                    <td className="px-3 py-2">{categoryLabel(row.category)}</td>
                    <td className="px-3 py-2">{languageLabel(row.language)}</td>
                    <td className={`px-3 py-2 font-mono ${row.belowMinimum ? "text-pink-soft" : ""}`}>{row.inventory}</td>
                    <td className="px-3 py-2 font-mono text-lilac">
                      {row.minimumInventory} / {row.targetInventory}
                    </td>
                    <td className="px-3 py-2 font-mono">{number(row.demandScore, 2)}</td>
                    <td className="px-3 py-2 font-mono">{row.selectedUsers}</td>
                    <td className="px-3 py-2 text-lilac">{row.generationReason}</td>
                    <td className="px-3 py-2 font-mono">{percent(row.generationSuccessRate, 0)}</td>
                    <td className="px-3 py-2 font-mono">${row.estimatedGenerationCostUsd.toFixed(3)}</td>
                    <td className="px-3 py-2">
                      <Badge value={row.needsGeneration ? "pending" : "approved"}>{row.needsGeneration ? "generate" : "skip"}</Badge>
                    </td>
                  </tr>
                ))}
              </Table>
            ) : (
              <Empty title="No inventory data" />
            )}
          </Panel>

          <Panel
            title="Mini-game inventory"
            description={
              data.gameInventory?.unavailable
                ? `Mini-game inventory unavailable: ${data.gameInventory.unavailable}`
                : `Approved playable questions by game and language. Last check ${formatDate(data.gameInventory?.checkedAt)}.`
            }
          >
            <GameInventorySummary
              generation={data.gameInventory?.generation24h}
              hiddenByCategory={data.gameInventory?.hiddenByCategory}
              hidden={data.gameInventory?.rejected}
            />
            {data.gameInventory?.packs && Object.keys(data.gameInventory.packs).length ? (
              <Table
                head={[
                  "Game",
                  "Language",
                  "Health",
                  "Available",
                  "Approved",
                  "Consumed",
                  "Rejected",
                  "Min / target / max",
                  "Last generation",
                  "Generated / validated / approved / rejected / held",
                  "Next eligible",
                  "Failure",
                ]}
              >
                {Object.entries(data.gameInventory.packs).flatMap(([packId, pack]) =>
                  Object.entries(pack.locales ?? {}).map(([locale, row]) => (
                    <tr key={`${packId}-${locale}`}>
                      <td className="px-3 py-2">{packId}</td>
                      <td className="px-3 py-2">{languageLabel(locale)}</td>
                      <td className="px-3 py-2">
                        <Badge value={row.inventoryHealth || "healthy"}>{(row.inventoryHealth || "healthy").replaceAll("_", " ")}</Badge>
                      </td>
                      <td className="px-3 py-2 font-mono">{row.available ?? "—"}</td>
                      <td className="px-3 py-2 font-mono">{row.approved ?? "—"}</td>
                      <td className="px-3 py-2 font-mono">{row.consumed ?? "—"}</td>
                      <td className="px-3 py-2 font-mono">
                        {row.rejected ?? "—"}
                        {tallyText(row.verificationFailureCategories) ? (
                          <p className="font-sans text-xs text-lilac">Hidden: {tallyText(row.verificationFailureCategories, reasonLabel)}</p>
                        ) : null}
                      </td>
                      <td className="px-3 py-2 font-mono text-lilac">
                        {row.minimum ?? "—"} / {row.target ?? "—"} / {row.maximum ?? "—"}
                      </td>
                      <td className="px-3 py-2 text-xs text-lilac">
                        {formatDate(row.lastGenerationAt)}
                        {row.lastGenerationRunId ? (
                          <p className="font-mono" title={`Run ${row.lastGenerationRunId}`}>
                            Run {row.lastGenerationRunId.slice(0, 8)}
                          </p>
                        ) : null}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 font-mono">
                        {gameCountCells(row)}
                        {gameExtraCounts(row.lastGenerationMetrics?.counts) ? (
                          <p className="font-sans text-xs text-lilac">{gameExtraCounts(row.lastGenerationMetrics?.counts)}</p>
                        ) : null}
                      </td>
                      <td className="px-3 py-2 text-xs text-lilac">{formatDate(row.nextEligibleAt)}</td>
                      <td className="max-w-xs px-3 py-2 text-xs text-lilac">
                        {tallyText(row.rejectionCategories) ? <p className="text-paper">{tallyText(row.rejectionCategories, reasonLabel)}</p> : null}
                        {row.generationFailure ||
                          Object.entries(row.rejectionReasons ?? {})
                            .map(([reason, count]) => `${reason} (${count})`)
                            .join(", ") ||
                          (pack.generationMode === "reviewed_restore" ? "Reviewed pack restore only" : "—")}
                      </td>
                    </tr>
                  )),
                )}
              </Table>
            ) : (
              <Empty title="No mini-game inventory data" />
            )}
          </Panel>

          <Panel
            title="Manual and regeneration requests"
            description={
              data.requestsAvailable
                ? data.workflowDispatchConfigured
                  ? "Queued requests dispatch the refresh workflow."
                  : "Queued requests are picked up by the next scheduled content refresh."
                : "Request storage is unavailable until migration 0022_editorial_cms.sql is applied."
            }
          >
            {data.requests.length ? (
              <Table head={["Requested", "Kind", "Status", "Scope", "Requested by", "Reason", ""]}>
                {data.requests.map((request) => (
                  <tr key={request.id}>
                    <td className="whitespace-nowrap px-3 py-2 text-xs">{formatDate(request.createdAt)}</td>
                    <td className="px-3 py-2">{request.kind}</td>
                    <td className="px-3 py-2">
                      <Badge value={request.status} />
                    </td>
                    <td className="px-3 py-2 text-lilac">
                      {request.category ? `${categoryLabel(request.category)} · ${languageLabel(request.language)}` : "Demand plan"}
                    </td>
                    <td className="px-3 py-2">{request.requestedBy || "—"}</td>
                    <td className="max-w-sm px-3 py-2 text-lilac">
                      {request.reason || "—"}
                      {request.details?.dispatch?.detail ? (
                        <span className="block text-xs">{request.details.dispatch.detail}</span>
                      ) : null}
                    </td>
                    <td className="px-3 py-2">
                      {request.status === "queued" && canAdmin ? (
                        <button type="button" className="text-xs text-pink-soft underline" onClick={() => setCancelId(request.id)}>
                          Cancel
                        </button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </Table>
            ) : (
              <Empty title="No generation requests" />
            )}
          </Panel>
        </div>
      ) : null}

      <ConfirmDialog
        open={trigger !== null}
        title={trigger === "plan" ? "Trigger a generation plan?" : "Trigger a content refresh?"}
        description="The request runs through the existing demand-aware generation process. Category and language jobs are generated only where inventory needs it, and every candidate still passes quality checks before publication. Duplicate requests are blocked."
        confirmLabel={trigger === "plan" ? "Queue generation plan" : "Queue refresh"}
        requireReason
        busy={busy}
        error={error}
        onCancel={() => setTrigger(null)}
        onConfirm={(reason) => trigger && void requestGeneration(trigger, reason)}
      />
      <ConfirmDialog
        open={cancelId !== null}
        title="Cancel this queued request?"
        confirmLabel="Cancel request"
        destructive
        requireReason
        busy={busy}
        error={error}
        onCancel={() => setCancelId(null)}
        onConfirm={(reason) => void cancel(reason)}
      />
    </Shell>
  );
}
