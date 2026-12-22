"use client";

import { Suspense, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AuditReports, RepeatedConceptReport } from "@/components/cms/AuditReports";
import { defaultFilters, FilterState, Filters } from "@/components/cms/Filters";
import { useApi } from "@/components/cms/hooks";
import { QualityInsights } from "@/components/cms/QualityInsights";
import { SectionTabs } from "@/components/cms/SectionTabs";
import { Shell } from "@/components/cms/Shell";
import { ErrorState, Loading, Panel } from "@/components/cms/ui";
import { cmsPath } from "@/lib/api";
import { number, percent } from "@/lib/cms";

const TABS = [
  { id: "quality", label: "Quality", href: "/insights?tab=quality" },
  { id: "freshness", label: "Freshness", href: "/insights?tab=freshness" },
  { id: "engagement", label: "Engagement", href: "/insights?tab=engagement" },
  { id: "categories", label: "Category performance", href: "/insights?tab=categories" },
  { id: "audits", label: "Audit reports", href: "/insights?tab=audits" },
];

type Engagement = {
  engagement: {
    viewers: number;
    impressions: number;
    answered: number;
    responses: number;
    likes: number;
    shares: number;
    skips: number;
    skipRate: number | null;
    answerRate: number | null;
    source: string;
  };
};

function EngagementInsights() {
  const [filters, setFilters] = useState<FilterState>(() => defaultFilters(30));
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
  const { data, error, loading, reload } = useApi<Engagement>(path);
  const rows = data
    ? [
        ["Viewers", number(data.engagement.viewers)],
        ["Impressions", number(data.engagement.impressions)],
        ["Answered", number(data.engagement.answered)],
        ["Responses", number(data.engagement.responses)],
        ["Likes", number(data.engagement.likes)],
        ["Shares", number(data.engagement.shares)],
        ["Skips", number(data.engagement.skips)],
        ["Skip rate", percent(data.engagement.skipRate)],
        ["Answer rate", percent(data.engagement.answerRate)],
      ]
    : [];

  return (
    <div>
      <Filters value={filters} onChange={setFilters} />
      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {loading && !data ? <Loading label="Loading engagement…" /> : null}
      {data ? (
        <Panel title="Recorded engagement" description={data.engagement.source}>
          <dl className="divide-y divide-line text-sm">
            {rows.map(([label, value]) => (
              <div key={label} className="flex justify-between py-2">
                <dt className="text-lilac">{label}</dt>
                <dd className="font-mono">{value}</dd>
              </div>
            ))}
          </dl>
        </Panel>
      ) : null}
    </div>
  );
}

function InsightsContent() {
  const params = useSearchParams();
  const requested = params.get("tab") ?? "quality";
  const tab = TABS.some((item) => item.id === requested) ? requested : "quality";

  return (
    <Shell title="Insights & Audits" subtitle="Quality, freshness, engagement, category performance and saved audit reports.">
      <SectionTabs label="Insights sections" tabs={TABS} active={tab} />
      {tab === "quality" ? <QualityInsights view="quality" /> : null}
      {tab === "categories" ? <QualityInsights view="categories" /> : null}
      {tab === "freshness" ? <RepeatedConceptReport /> : null}
      {tab === "engagement" ? <EngagementInsights /> : null}
      {tab === "audits" ? <AuditReports /> : null}
    </Shell>
  );
}

export default function InsightsPage() {
  return (
    <Suspense fallback={<Loading label="Loading insights…" />}>
      <InsightsContent />
    </Suspense>
  );
}
