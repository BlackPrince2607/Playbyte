/** Formatting for mini-game generation metrics. Older API versions omit these fields. */

export type Tally = Record<string, number>;

export type GameRunMetrics = {
  runId?: string;
  refreshId?: string | null;
  packId?: string;
  locale?: string;
  counts?: Tally;
  rejectionReasons?: Tally;
  rejectionCategories?: Tally;
  errors?: { reason: string; category?: string }[];
};

export type HiddenGameItem = {
  id: string;
  packId: string;
  locale: string;
  reason: string;
  category?: string;
  storedRuleVersion?: string | null;
  currentRuleVersion?: string | null;
};

export const GAME_COUNTS = ["generated", "validated", "published", "rejected", "held"] as const;

const LABELS: Record<string, string> = {
  "source-unavailable": "Source unavailable",
  "outdated-verification-rule": "Outdated verification rule",
  duplicate: "Duplicate",
  quality: "Quality",
  verification: "Verification",
  format: "Format",
  budget: "Budget",
  model: "Model error",
  supply: "No new subjects",
  publication: "Publication",
};

export function reasonLabel(category: string | null | undefined): string {
  if (!category) return "Unclassified";
  return LABELS[category] ?? category;
}

export function tallyText(tally: Tally | null | undefined, label: (key: string) => string = (key) => key): string {
  return Object.entries(tally ?? {})
    .filter(([, count]) => count > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([key, count]) => `${label(key)} (${count})`)
    .join(", ");
}

/** One figure per column. Runs recorded before separate counting show a dash for unknown figures. */
export function gameCountCells(row: {
  candidatesGenerated?: number;
  validatedGenerated?: number | null;
  approvedGenerated?: number;
  rejectedGenerated?: number;
  heldGenerated?: number | null;
}): string {
  return [row.candidatesGenerated ?? 0, row.validatedGenerated, row.approvedGenerated ?? 0, row.rejectedGenerated ?? 0, row.heldGenerated]
    .map((value) => (value === null || value === undefined ? "—" : String(value)))
    .join(" / ");
}

/** Outcomes outside the table columns, so the figures shown add up to the generated total. */
export function gameExtraCounts(counts: Tally | null | undefined): string {
  return ["surplus", "failed"]
    .filter((name) => (counts?.[name] ?? 0) > 0)
    .map((name) => `${name} ${counts?.[name]}`)
    .join(" · ");
}

export function gameCountsText(counts: Tally | null | undefined): string {
  return [...GAME_COUNTS.map((name) => `${name} ${counts?.[name] ?? 0}`), gameExtraCounts(counts)].filter(Boolean).join(" · ");
}

export function gameRunMetrics(notes: string | null | undefined): GameRunMetrics | null {
  const marker = " metrics=";
  const at = (notes || "").indexOf(marker);
  if (at < 0) return null;
  try {
    const parsed = JSON.parse((notes || "").slice(at + marker.length)) as GameRunMetrics | null;
    return parsed?.packId && typeof parsed.counts?.generated === "number" ? parsed : null;
  } catch {
    return null;
  }
}

export function hiddenReason(item: HiddenGameItem): string {
  if (item.category === "outdated-verification-rule" && item.currentRuleVersion) {
    return `Verified under ${item.storedRuleVersion || "an unknown rule"}; current rule is ${item.currentRuleVersion}`;
  }
  return item.reason;
}
