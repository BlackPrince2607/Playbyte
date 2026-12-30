"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { defaultFilters, FilterState, Filters } from "@/components/cms/Filters";
import { useApi } from "@/components/cms/hooks";
import { Shell } from "@/components/cms/Shell";
import { Badge, Empty, ErrorState, Loading, Panel, Stat } from "@/components/cms/ui";
import { cmsPath } from "@/lib/api";
import { categoryLabel, formatDate, languageLabel, number, runNotes } from "@/lib/cms";

type InventoryCell = {
  inventory: number;
  minimum: number | null;
  target: number | null;
  belowMinimum: boolean;
  needsGeneration: boolean;
  expired: number;
};

type Overview = {
  totalPublished: number;
  publishedMoments: number;
  publishedGameItems: number;
  averageQualityScore: number | null;
  pendingHumanReviews: number;
  expiredContent: number;
  expiringContent: number;
  expiringTopics: number;
  inventoryByCategory: ({ category: string } & Partial<Record<"en" | "hi", InventoryCell>>)[];
  generationFailures: number;
  generationFailureDetails: {
    id: string;
    category: string | null;
    language: string | null;
    startedAt: string | null;
    notes: string | null;
  }[];
};

type ConceptReport = {
  liveCards: number;
  liveCardsReusingEarlierConcept: number;
};

type GenerationSummary = {
  runs: { status: string; startedAt: string | null; category: string | null; language: string | null }[];
  runningJobs: number;
};

function nextScheduledRun(now = new Date()) {
  const next = new Date(now);
  next.setUTCMinutes(0, 0, 0);
  next.setUTCHours(next.getUTCHours() + (4 - (next.getUTCHours() % 4)));
  return next;
}

export default function OverviewPage() {
  const [filters, setFilters] = useState<FilterState>(() => defaultFilters(7));
  const path = useMemo(
    () =>
      cmsPath("/overview", {
        from: filters.from,
        to: filters.to,
        category: filters.category,
        language: filters.language,
      }),
    [filters],
  );
  const { data, error, loading, reload } = useApi<Overview>(path);
  const concepts = useApi<ConceptReport>(cmsPath("/lifecycle/repeated-concepts", { scope: "live", limit: 1 }));
  const generation = useApi<GenerationSummary>(cmsPath("/generation", {}));

  const shortInventory = (data?.inventoryByCategory ?? []).filter(
    (row) => row.en?.needsGeneration || row.hi?.needsGeneration || row.en?.belowMinimum || row.hi?.belowMinimum,
  );
  const lastRun = generation.data?.runs[0];
  const newConcepts =
    concepts.data ? Math.max(0, concepts.data.liveCards - concepts.data.liveCardsReusingEarlierConcept) : null;

  const attention: { text: string; href: string }[] = [];
  if (data?.pendingHumanReviews) {
    attention.push({ text: `${number(data.pendingHumanReviews)} candidates are waiting for review.`, href: "/review" });
  }
  if (data?.generationFailures) {
    attention.push({ text: `${number(data.generationFailures)} generation runs failed in this period.`, href: "/generation" });
  }
  if (shortInventory.length) {
    attention.push({
      text: `${shortInventory.length} categories need more inventory in English or Hindi.`,
      href: "/generation",
    });
  }
  if (data?.expiringContent) {
    attention.push({ text: `${number(data.expiringContent)} content items expire within 24 hours.`, href: "/library?status=published" });
  }
  if (concepts.data?.liveCardsReusingEarlierConcept) {
    attention.push({
      text: `${number(concepts.data.liveCardsReusingEarlierConcept)} live cards reuse an earlier concept.`,
      href: "/insights?tab=freshness",
    });
  }

  return (
    <Shell title="Overview" subtitle="What is published, what needs a decision, and whether generation is keeping inventory healthy.">
      <Filters value={filters} onChange={setFilters} />
      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {loading && !data ? <Loading label="Loading overview…" /> : null}
      {data ? (
        <div className={`space-y-6 ${loading ? "opacity-60" : ""}`}>
          <Panel title="Needs attention">
            {attention.length ? (
              <ul className="divide-y divide-line">
                {attention.map((item) => (
                  <li key={item.text} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                    <span>{item.text}</span>
                    <Link href={item.href} className="text-pink underline">
                      Open
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty title="Nothing needs attention" description="Reviews, generation and inventory are clear for this period." />
            )}
          </Panel>

          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Published content"
              value={number(data.totalPublished)}
              hint={`${number(data.publishedMoments)} feed cards · ${number(data.publishedGameItems)} game items`}
            />
            <Stat
              label="Pending reviews"
              value={number(data.pendingHumanReviews)}
              hint={<Link href="/review" className="text-pink underline">Open review</Link>}
              tone={data.pendingHumanReviews ? "warn" : "good"}
            />
            <Stat
              label="Average quality"
              value={data.averageQualityScore === null ? "—" : data.averageQualityScore.toFixed(1)}
              hint="Out of 100"
              tone={
                data.averageQualityScore === null
                  ? "default"
                  : data.averageQualityScore >= 90
                    ? "good"
                    : data.averageQualityScore >= 75
                      ? "warn"
                      : "bad"
              }
            />
            <Stat
              label="New vs reused concepts"
              value={
                concepts.data && newConcepts !== null
                  ? `${number(newConcepts)} / ${number(concepts.data.liveCardsReusingEarlierConcept)}`
                  : concepts.error
                    ? "—"
                    : "…"
              }
              hint={
                <Link href="/insights?tab=freshness" className="text-pink underline">
                  Live cards: new / reused
                </Link>
              }
            />
            <Stat
              label="Expired content"
              value={number(data.expiredContent)}
              hint={`${number(data.expiringContent)} expiring within 24h · ${number(data.expiringTopics)} expiring topics`}
            />
            <Stat
              label="Generation failures"
              value={number(data.generationFailures)}
              hint={<Link href="/generation" className="text-pink underline">Open generation</Link>}
              tone={data.generationFailures ? "bad" : "good"}
            />
            <Stat
              label="Inventory health"
              value={shortInventory.length ? `${shortInventory.length} need content` : "Healthy"}
              hint={`${data.inventoryByCategory.length} categories across English and Hindi`}
              tone={shortInventory.length ? "warn" : "good"}
            />
            <Stat
              label="Next scheduled generation"
              value={formatDate(nextScheduledRun().toISOString())}
              hint={
                lastRun
                  ? `Last run ${formatDate(lastRun.startedAt)} · ${lastRun.status}`
                  : generation.loading
                    ? "Loading last run…"
                    : "Every 4 hours"
              }
            />
          </div>

          {shortInventory.length || data.generationFailureDetails.length ? (
            <div className="grid gap-6 lg:grid-cols-2">
              {shortInventory.length ? (
                <Panel title="Inventory needing content">
                  <ul className="space-y-2 text-sm">
                    {shortInventory.map((row) => (
                      <li key={row.category} className="flex flex-wrap items-center gap-3">
                        <span className="font-medium">{categoryLabel(row.category)}</span>
                        <span className="text-lilac">English {row.en?.inventory ?? "—"}</span>
                        <span className="text-lilac">Hindi {row.hi?.inventory ?? "—"}</span>
                        <Badge value="pending">needed</Badge>
                      </li>
                    ))}
                  </ul>
                </Panel>
              ) : null}
              {data.generationFailureDetails.length ? (
                <Panel title="Recent generation failures">
                  <ul className="space-y-2 text-sm">
                    {data.generationFailureDetails.slice(0, 5).map((failure) => (
                      <li key={failure.id}>
                        <span>{categoryLabel(failure.category)}</span>
                        <span className="text-lilac"> · {languageLabel(failure.language)} · {formatDate(failure.startedAt)}</span>
                        <p className="text-xs text-lilac">{runNotes(failure.notes).summary || "No failure details recorded."}</p>
                      </li>
                    ))}
                  </ul>
                </Panel>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </Shell>
  );
}
