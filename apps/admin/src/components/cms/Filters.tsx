"use client";

import { Field, inputClass } from "@/components/cms/ui";
import { CATEGORY_LABELS, categoryLabel, daysAgo, isoDate } from "@/lib/cms";

export type FilterState = {
  from: string;
  to: string;
  category: string;
  language: string;
};

export function defaultFilters(days = 7): FilterState {
  return { from: daysAgo(days - 1), to: isoDate(new Date()), category: "", language: "" };
}

export function Filters({
  value,
  onChange,
  showDates = true,
  categories = Object.keys(CATEGORY_LABELS),
  children,
}: {
  value: FilterState;
  onChange: (next: FilterState) => void;
  showDates?: boolean;
  categories?: string[];
  children?: React.ReactNode;
}) {
  const presets = [
    { label: "Today", days: 1 },
    { label: "7 days", days: 7 },
    { label: "30 days", days: 30 },
    { label: "90 days", days: 90 },
  ];
  return (
    <div className="mb-5 flex flex-wrap items-end gap-3">
      {showDates ? (
        <>
          <Field label="From">
            <input
              type="date"
              className={inputClass}
              value={value.from}
              max={value.to}
              onChange={(event) => onChange({ ...value, from: event.target.value })}
            />
          </Field>
          <Field label="To">
            <input
              type="date"
              className={inputClass}
              value={value.to}
              min={value.from}
              onChange={(event) => onChange({ ...value, to: event.target.value })}
            />
          </Field>
          <div className="flex gap-1 pb-0.5">
            {presets.map((preset) => (
              <button
                key={preset.label}
                type="button"
                className="rounded-full border border-line px-3 py-1.5 text-xs text-lilac hover:border-pink hover:text-paper"
                onClick={() => onChange({ ...value, from: daysAgo(preset.days - 1), to: isoDate(new Date()) })}
              >
                {preset.label}
              </button>
            ))}
          </div>
        </>
      ) : null}
      <Field label="Category">
        <select
          className={inputClass}
          value={value.category}
          onChange={(event) => onChange({ ...value, category: event.target.value })}
        >
          <option value="">All 13 categories</option>
          {categories.map((slug) => (
            <option key={slug} value={slug}>
              {categoryLabel(slug)}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Language">
        <select
          className={inputClass}
          value={value.language}
          onChange={(event) => onChange({ ...value, language: event.target.value })}
        >
          <option value="">English and Hindi</option>
          <option value="en">English</option>
          <option value="hi">Hindi</option>
        </select>
      </Field>
      {children}
    </div>
  );
}
