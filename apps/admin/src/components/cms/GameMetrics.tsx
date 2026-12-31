import { type GameRunMetrics, type HiddenGameItem, type Tally, gameCountsText, hiddenReason, reasonLabel, tallyText } from "@/lib/gameMetrics";

export function GameRunDetails({ metrics }: { metrics: GameRunMetrics }) {
  const categories = tallyText(metrics.rejectionCategories, reasonLabel);
  const reasons = tallyText(metrics.rejectionReasons);
  return (
    <div className="mt-1 space-y-1 text-xs text-lilac" data-metrics="run">
      <p>
        Pack {metrics.packId} · {metrics.locale}
        {metrics.refreshId ? <span className="font-mono"> · refresh {metrics.refreshId}</span> : null}
      </p>
      <p>Candidates: {gameCountsText(metrics.counts)}</p>
      {categories ? <p>Rejected for: {categories}</p> : null}
      {reasons ? <p className="font-mono break-words">Exact reasons: {reasons}</p> : null}
      {(metrics.errors ?? []).map((error, index) => (
        <p key={index} className="break-words text-pink-soft">
          {reasonLabel(error.category)}: {error.reason}
        </p>
      ))}
    </div>
  );
}

export function GameInventorySummary({
  generation,
  hiddenByCategory,
  hidden,
}: {
  generation?: { jobs?: number; counts?: Tally; rejectionCategories?: Tally } | null;
  hiddenByCategory?: Tally;
  hidden?: HiddenGameItem[];
}) {
  const diagnosed = (hidden ?? []).filter((item) => item.category);
  if (!generation?.jobs && !diagnosed.length) return null;
  const rejected = tallyText(generation?.rejectionCategories, reasonLabel);
  return (
    <div className="mb-3 space-y-2 text-sm" data-metrics="summary">
      {generation?.jobs ? (
        <p className="text-lilac">
          Last 24 hours, {generation.jobs} {generation.jobs === 1 ? "run" : "runs"}: {gameCountsText(generation.counts)}
          {rejected ? `. Rejected for: ${rejected}` : ""}
        </p>
      ) : null}
      {diagnosed.length ? (
        <details>
          <summary className="cursor-pointer text-lilac">Hidden approved items: {tallyText(hiddenByCategory, reasonLabel)}</summary>
          <ul className="mt-2 max-h-64 space-y-1 overflow-auto text-xs">
            {diagnosed.map((item) => (
              <li key={`${item.packId}-${item.locale}-${item.id}`} className="break-words rounded-lg bg-card-alt p-2">
                <span className="font-mono">{item.id}</span> · {item.packId} · {item.locale} · {reasonLabel(item.category)}
                <span className="text-lilac"> — {hiddenReason(item)}</span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}
