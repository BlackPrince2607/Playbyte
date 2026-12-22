"use client";

import { useMemo, useState } from "react";
import { defaultFilters, FilterState, Filters } from "@/components/cms/Filters";
import { useApi } from "@/components/cms/hooks";
import {
  BarChart,
  Empty,
  ErrorState,
  LineChart,
  Loading,
  Panel,
  Stat,
  Table,
} from "@/components/cms/ui";
import { cmsPath } from "@/lib/api";
import { categoryLabel, languageLabel, number, percent } from "@/lib/cms";

type Quality = {
  qualityTrends: { date: string; averageQualityScore: number | null; scoredContent: number; rejections: number }[];
  dimensions: { key: string; label: string; averageScore: number | null; samples: number }[];
  byLanguage: Record<
    string,
    { averageQualityScore: number | null; scoredContent: number; rejections: number; dimensions: Record<string, number | null> }
  >;
  byCategory: {
    category: string;
    averageQualityScore: number | null;
    scoredContent: number;
    rejections: number;
    duplicateRejections: number;
    byLanguage: Record<string, number | null>;
  }[];
  rejectionCount: number;
  duplicateRejections: number;
  duplicateRejectionRate: number | null;
  factualVerificationFailures: number;
  factualVerificationFailureRate: number | null;
  weakPollRejections: number;
  weakPollRate: number | null;
  invalidQuizRejections: number;
  invalidQuizRate: number | null;
  rejectionReasons: Record<string, number>;
  humanReviewOutcomes: {
    total: number;
    byStatus: Record<string, number>;
    approved: number;
    rejected: number;
    pending: number;
    factualInvestigation: number;
    regenerationRequested: number;
  };
};

export function QualityInsights({ view = "quality" }: { view?: "quality" | "categories" }) {
  const [filters, setFilters] = useState<FilterState>(() => defaultFilters(30));
  const path = useMemo(
    () =>
      cmsPath("/quality", {
        from: filters.from,
        to: filters.to,
        category: filters.category,
        language: filters.language,
      }),
    [filters],
  );
  const { data, error, loading, reload } = useApi<Quality>(path);

  return (
    <div>
      <Filters value={filters} onChange={setFilters} />
      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {loading && !data ? <Loading label="Loading quality analytics…" /> : null}
      {data ? (
        <div className={`space-y-6 ${loading ? "opacity-60" : ""}`}>
          {view === "quality" ? (
          <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat
              label="Duplicate rejection rate"
              value={percent(data.duplicateRejectionRate)}
              hint={`${data.duplicateRejections} of ${data.rejectionCount} rejections`}
            />
            <Stat
              label="Factual verification failures"
              value={number(data.factualVerificationFailures)}
              hint={`${percent(data.factualVerificationFailureRate)} of rejections`}
              tone={data.factualVerificationFailures ? "bad" : "good"}
            />
            <Stat
              label="Weak poll rate"
              value={percent(data.weakPollRate)}
              hint={`${data.weakPollRejections} weak or meaningless polls`}
            />
            <Stat
              label="Invalid quiz rate"
              value={percent(data.invalidQuizRate)}
              hint={`${data.invalidQuizRejections} invalid quizzes or puzzles`}
            />
          </div>

          <Panel title="Quality trend over time" description="Average overall quality score of content created each day, out of 100.">
            <LineChart
              labels={data.qualityTrends.map((point) => point.date.slice(5))}
              series={[
                {
                  name: "Average quality score",
                  color: "#c6ff3d",
                  values: data.qualityTrends.map((point) => point.averageQualityScore),
                },
              ]}
            />
          </Panel>

          <div className="grid gap-6 xl:grid-cols-2">
            <Panel title="Five-dimensional quality breakdown">
              <BarChart
                max={100}
                color="#c6ff3d"
                format={(value) => value.toFixed(1)}
                data={data.dimensions.map((dimension) => ({
                  label: dimension.label,
                  value: dimension.averageScore,
                  hint: `${dimension.samples} samples`,
                }))}
              />
            </Panel>
            <Panel title="English vs Hindi">
              <Table head={["Measure", "English", "Hindi"]}>
                <tr>
                  <td className="px-3 py-2">Average quality</td>
                  <td className="px-3 py-2 font-mono">{data.byLanguage.en?.averageQualityScore ?? "—"}</td>
                  <td className="px-3 py-2 font-mono">{data.byLanguage.hi?.averageQualityScore ?? "—"}</td>
                </tr>
                <tr>
                  <td className="px-3 py-2">Scored content</td>
                  <td className="px-3 py-2 font-mono">{data.byLanguage.en?.scoredContent ?? 0}</td>
                  <td className="px-3 py-2 font-mono">{data.byLanguage.hi?.scoredContent ?? 0}</td>
                </tr>
                <tr>
                  <td className="px-3 py-2">Rejections</td>
                  <td className="px-3 py-2 font-mono">{data.byLanguage.en?.rejections ?? 0}</td>
                  <td className="px-3 py-2 font-mono">{data.byLanguage.hi?.rejections ?? 0}</td>
                </tr>
                {data.dimensions.map((dimension) => (
                  <tr key={dimension.key}>
                    <td className="px-3 py-2 text-lilac">{dimension.label}</td>
                    <td className="px-3 py-2 font-mono">{data.byLanguage.en?.dimensions[dimension.key]?.toFixed(1) ?? "—"}</td>
                    <td className="px-3 py-2 font-mono">{data.byLanguage.hi?.dimensions[dimension.key]?.toFixed(1) ?? "—"}</td>
                  </tr>
                ))}
              </Table>
            </Panel>
          </div>

          </>
          ) : null}

          <Panel title="Category-level quality comparison">
            <Table head={["Category", "Average quality", "English", "Hindi", "Scored", "Rejections", "Duplicates", ""]}>
              {data.byCategory.map((row) => (
                <tr key={row.category}>
                  <td className="px-3 py-2">{categoryLabel(row.category)}</td>
                  <td className="px-3 py-2 font-mono">{row.averageQualityScore ?? "—"}</td>
                  <td className="px-3 py-2 font-mono">{row.byLanguage.en ?? "—"}</td>
                  <td className="px-3 py-2 font-mono">{row.byLanguage.hi ?? "—"}</td>
                  <td className="px-3 py-2 font-mono">{row.scoredContent}</td>
                  <td className="px-3 py-2 font-mono">{row.rejections}</td>
                  <td className="px-3 py-2 font-mono">{row.duplicateRejections}</td>
                  <td className="w-48 px-3 py-2">
                    <div className="h-2 rounded-full bg-card-alt">
                      <div
                        className="h-full rounded-full"
                        style={{
                          width: `${row.averageQualityScore ?? 0}%`,
                          background: (row.averageQualityScore ?? 0) >= 90 ? "#c6ff3d" : (row.averageQualityScore ?? 0) >= 75 ? "#fcd34d" : "#ff4d8d",
                        }}
                      />
                    </div>
                  </td>
                </tr>
              ))}
            </Table>
          </Panel>

          {view === "quality" ? (
          <div className="grid gap-6 xl:grid-cols-2">
            <Panel title="Rejection reasons">
              {Object.keys(data.rejectionReasons).length ? (
                <BarChart
                  data={Object.entries(data.rejectionReasons).map(([reason, count]) => ({ label: reason, value: count }))}
                />
              ) : (
                <Empty title="No rejections in this period" />
              )}
            </Panel>
            <Panel title="Human review outcomes">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                {[
                  ["Total", data.humanReviewOutcomes.total],
                  ["Approved", data.humanReviewOutcomes.approved],
                  ["Rejected", data.humanReviewOutcomes.rejected],
                  ["Pending", data.humanReviewOutcomes.pending],
                  ["Factual investigation", data.humanReviewOutcomes.factualInvestigation],
                  ["Regeneration requested", data.humanReviewOutcomes.regenerationRequested],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-xl bg-card-alt p-3">
                    <p className="text-xs text-lilac">{label}</p>
                    <p className="font-display text-2xl font-bold">{value}</p>
                  </div>
                ))}
              </div>
              {Object.keys(data.humanReviewOutcomes.byStatus).length ? (
                <ul className="mt-4 space-y-1 text-sm text-lilac">
                  {Object.entries(data.humanReviewOutcomes.byStatus).map(([status, count]) => (
                    <li key={status} className="flex justify-between">
                      <span>{status.replaceAll("_", " ")}</span>
                      <span className="font-mono">{count}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
              <p className="mt-3 text-xs text-lilac">
                Languages tracked independently: {Object.keys(data.byLanguage).map(languageLabel).join(", ")}.
              </p>
            </Panel>
          </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
