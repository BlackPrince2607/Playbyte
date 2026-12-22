"use client";

import Link from "next/link";
import { Suspense, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import { defaultFilters, FilterState, Filters } from "@/components/cms/Filters";
import { useApi } from "@/components/cms/hooks";
import { MomentsManager } from "@/components/cms/MomentsManager";
import { SectionTabs } from "@/components/cms/SectionTabs";
import { Shell } from "@/components/cms/Shell";
import {
  Badge,
  Button,
  Empty,
  ErrorState,
  Field,
  inputClass,
  Loading,
  Pagination,
  Panel,
  Table,
} from "@/components/cms/ui";
import { cmsPath } from "@/lib/api";
import { categoryLabel, formatDate, languageLabel, number } from "@/lib/cms";

type LibraryItem = {
  kind: "moment" | "item";
  id: string;
  libraryStatus: string;
  category: string | null;
  language: string;
  format: string | null;
  prompt: string;
  qualityScore100: number | null;
  createdAt: string | null;
  lifecycle?: {
    globalValidity: string;
    reuseEligible: boolean;
    reuseRejectionReason: string | null;
    concept: "new" | "reused";
    flags: string[];
  };
};

type LibraryResponse = {
  items: LibraryItem[];
  total: number;
  countsByStatus: Record<string, number>;
  countsByLifecycle?: Record<string, number>;
};

const LIMIT = 50;
const STATUSES = ["all", "published", "expired", "archived", "invalidated", "draft", "ready", "scheduled"];

const CONTENT_TABS = [
  { id: "library", label: "Library", href: "/library" },
  { id: "moments", label: "Moments", href: "/library?tab=moments" },
  { id: "windows", label: "Seasonal windows", href: "/library?tab=windows" },
];

function freshnessLabel(item: LibraryItem) {
  const flags = item.lifecycle?.flags ?? [];
  if (flags.includes("expired") || item.libraryStatus === "expired") return "Expired";
  if (flags.includes("stale")) return "Stale";
  if (flags.includes("needs-verification")) return "Needs verification";
  if (item.lifecycle?.concept === "reused") return "Reused concept";
  if (item.lifecycle?.concept === "new") return "New concept";
  return item.lifecycle?.globalValidity || "—";
}

function LibraryTable({ initialStatus }: { initialStatus: string }) {
  const [filters, setFilters] = useState<FilterState>(() => defaultFilters(30));
  const [useDates, setUseDates] = useState(false);
  const [status, setStatus] = useState(STATUSES.includes(initialStatus) ? initialStatus : "all");
  const [kind, setKind] = useState("");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [minQuality, setMinQuality] = useState("");
  const [maxQuality, setMaxQuality] = useState("");
  const [offset, setOffset] = useState(0);
  const [lifecycle, setLifecycle] = useState("");
  const [concept, setConcept] = useState("");
  const [freshness, setFreshness] = useState("");
  const [engagement, setEngagement] = useState("");
  const [advanced, setAdvanced] = useState(false);

  const lifecycleQuery = [lifecycle, concept, freshness, engagement].filter(Boolean).join(",");

  const path = useMemo(
    () =>
      cmsPath("/library", {
        q: query,
        category: filters.category,
        language: filters.language,
        status,
        kind,
        from: useDates ? filters.from : "",
        to: useDates ? filters.to : "",
        minQuality,
        maxQuality,
        lifecycle: lifecycleQuery,
        limit: LIMIT,
        offset,
      }),
    [query, filters, status, kind, useDates, minQuality, maxQuality, lifecycleQuery, offset],
  );
  const { data, error, loading, reload } = useApi<LibraryResponse>(path);

  function update(setter: (value: string) => void) {
    return (value: string) => {
      setter(value);
      setOffset(0);
    };
  }

  const advancedCount = [kind, lifecycle, concept, freshness, engagement, minQuality, maxQuality, useDates ? "dates" : ""].filter(Boolean).length;

  return (
    <>
      <div className="mb-4 space-y-3">
        <div className="flex flex-wrap items-end gap-3 rounded-2xl border border-line bg-card/70 p-3">
          <form
            className="flex min-w-[220px] flex-1 items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              setQuery(search);
              setOffset(0);
            }}
          >
            <Field label="Search">
              <input
                className={`${inputClass} w-full`}
                placeholder="Prompt, topic, option or ID"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </Field>
            <Button type="submit">Search</Button>
          </form>
          <Filters
            value={filters}
            onChange={(next) => {
              setFilters(next);
              setOffset(0);
            }}
            showDates={false}
          />
          <Field label="Status">
            <select className={inputClass} value={status} onChange={(event) => update(setStatus)(event.target.value)}>
              {STATUSES.map((value) => (
                <option key={value} value={value}>
                  {value === "all" ? "All statuses" : value[0].toUpperCase() + value.slice(1)}
                  {data?.countsByStatus[value] !== undefined ? ` (${data.countsByStatus[value]})` : ""}
                </option>
              ))}
            </select>
          </Field>
          <Button onClick={() => setAdvanced((value) => !value)}>
            {advanced ? "Hide advanced filters" : "Advanced filters"}
            {advancedCount ? ` (${advancedCount})` : ""}
          </Button>
        </div>

        {advanced ? (
          <div className="flex flex-wrap items-end gap-3 rounded-2xl border border-line bg-card/40 p-3">
            <Field label="Content type">
              <select className={inputClass} value={kind} onChange={(event) => update(setKind)(event.target.value)}>
                <option value="">Feed cards and game items</option>
                <option value="moment">Feed cards</option>
                <option value="item">Game items</option>
              </select>
            </Field>
            <Field label="Lifecycle">
              <select className={inputClass} value={lifecycle} onChange={(event) => update(setLifecycle)(event.target.value)}>
                <option value="">All lifecycle states</option>
                <option value="evergreen">Evergreen</option>
                <option value="high-repetition">High repetition</option>
              </select>
            </Field>
            <Field label="Concept">
              <select className={inputClass} value={concept} onChange={(event) => update(setConcept)(event.target.value)}>
                <option value="">New and reused</option>
                <option value="new-concept">New concepts</option>
                <option value="reused-concept">Reused concepts</option>
              </select>
            </Field>
            <Field label="Freshness">
              <select className={inputClass} value={freshness} onChange={(event) => update(setFreshness)(event.target.value)}>
                <option value="">Any freshness</option>
                <option value="stale">Stale</option>
                <option value="expired">Expired</option>
                <option value="needs-verification">Needs verification</option>
              </select>
            </Field>
            <Field label="Engagement">
              <select className={inputClass} value={engagement} onChange={(event) => update(setEngagement)(event.target.value)}>
                <option value="">Any engagement</option>
                <option value="low-engagement">Low engagement</option>
              </select>
            </Field>
            <Field label="Min quality">
              <input type="number" min={0} max={100} className={`${inputClass} w-24`} value={minQuality} onChange={(event) => update(setMinQuality)(event.target.value)} />
            </Field>
            <Field label="Max quality">
              <input type="number" min={0} max={100} className={`${inputClass} w-24`} value={maxQuality} onChange={(event) => update(setMaxQuality)(event.target.value)} />
            </Field>
            <label className="flex items-center gap-2 pb-2 text-sm text-lilac">
              <input
                type="checkbox"
                checked={useDates}
                onChange={(event) => {
                  setUseDates(event.target.checked);
                  setOffset(0);
                }}
              />
              Filter by creation date
            </label>
            {useDates ? (
              <>
                <Field label="From">
                  <input
                    type="date"
                    className={inputClass}
                    value={filters.from}
                    max={filters.to}
                    onChange={(event) => {
                      setFilters({ ...filters, from: event.target.value });
                      setOffset(0);
                    }}
                  />
                </Field>
                <Field label="To">
                  <input
                    type="date"
                    className={inputClass}
                    value={filters.to}
                    min={filters.from}
                    onChange={(event) => {
                      setFilters({ ...filters, to: event.target.value });
                      setOffset(0);
                    }}
                  />
                </Field>
              </>
            ) : null}
          </div>
        ) : null}
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : null}
      {loading && !data ? <Loading label="Loading content library…" /> : null}
      {data ? (
        <Panel className={loading ? "opacity-60" : ""}>
          {data.items.length ? (
            <Table head={["Content preview", "Category", "Language", "Status", "Quality", "Freshness", "Created", "Actions"]}>
              {data.items.map((item) => (
                <tr key={`${item.kind}-${item.id}`} className="hover:bg-card-alt/60">
                  <td className="max-w-md px-3 py-2.5">
                    <Link href={`/library/${item.kind}/${encodeURIComponent(item.id)}`} className="line-clamp-2 font-medium hover:text-pink">
                      {item.prompt}
                    </Link>
                    <p className="text-[11px] text-lilac">
                      {item.kind === "moment" ? item.format || "Feed card" : `Game item · ${item.format}`}
                    </p>
                  </td>
                  <td className="px-3 py-2.5">{categoryLabel(item.category)}</td>
                  <td className="px-3 py-2.5">{languageLabel(item.language)}</td>
                  <td className="px-3 py-2.5">
                    <Badge value={item.libraryStatus} />
                  </td>
                  <td className="px-3 py-2.5 font-mono">{item.qualityScore100 === null ? "—" : number(item.qualityScore100)}</td>
                  <td className="px-3 py-2.5 text-xs">{freshnessLabel(item)}</td>
                  <td className="px-3 py-2.5 text-xs text-lilac">{formatDate(item.createdAt, false)}</td>
                  <td className="px-3 py-2.5">
                    <Link href={`/library/${item.kind}/${encodeURIComponent(item.id)}`} className="text-sm text-pink">
                      View
                    </Link>
                  </td>
                </tr>
              ))}
            </Table>
          ) : (
            <Empty title="No content matches these filters" description="Change the search or filters to see other content." />
          )}
          <Pagination offset={offset} limit={LIMIT} total={data.total} onChange={setOffset} />
        </Panel>
      ) : null}
    </>
  );
}

function ContentPage() {
  const params = useSearchParams();
  const requested = params.get("tab") ?? "library";
  const tab = CONTENT_TABS.some((item) => item.id === requested) ? requested : "library";

  return (
    <Shell title="Content" subtitle="Content library, moment management and seasonal windows.">
      <SectionTabs label="Content sections" tabs={CONTENT_TABS} active={tab} />
      {tab === "library" ? <LibraryTable initialStatus={params.get("status") ?? "all"} /> : null}
      {tab === "moments" ? <MomentsManager view="moments" /> : null}
      {tab === "windows" ? <MomentsManager view="windows" /> : null}
    </Shell>
  );
}

export default function LibraryPage() {
  return (
    <Suspense fallback={<Loading label="Loading content…" />}>
      <ContentPage />
    </Suspense>
  );
}
