import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const src = join(dirname(fileURLToPath(import.meta.url)), "..", "src");

function load(file) {
  const code = ts.transpileModule(readFileSync(join(src, file), "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020, esModuleInterop: true },
  }).outputText;
  const mod = { exports: {} };
  new Function("require", "module", "exports", code)((name) => (name.startsWith("@/") ? load(`${name.slice(2)}.ts`) : require(name)), mod, mod.exports);
  return mod.exports;
}

const lib = load("lib/gameMetrics.ts");
const { GameRunDetails, GameInventorySummary } = load("components/cms/GameMetrics.tsx");
const render = (component, props) => renderToStaticMarkup(React.createElement(component, props));

const metrics = {
  runId: "r1", refreshId: "gha-5-1", packId: "landmark", locale: "hi-IN",
  counts: { generated: 9, validated: 5, published: 4, rejected: 4, held: 1, surplus: 0, failed: 0 },
  rejectionReasons: { "duplicate-answer": 3, "weak-hint": 1 },
  rejectionCategories: { duplicate: 3, quality: 1 },
  errors: [{ reason: "sources-unavailable", category: "source-unavailable" }],
};

describe("mini-game metrics", () => {
  it("shows every count, including zero, and marks unknown figures", () => {
    assert.equal(lib.gameCountCells({ candidatesGenerated: 9, validatedGenerated: 5, approvedGenerated: 4, rejectedGenerated: 5, heldGenerated: 0 }), "9 / 5 / 4 / 5 / 0");
    assert.equal(lib.gameCountCells({ candidatesGenerated: 3, approvedGenerated: 2, rejectedGenerated: 1 }), "3 / — / 2 / 1 / —");
  });

  it("shows surplus and failed candidates beside the table figures", () => {
    const counts = { ...metrics.counts, generated: 12, surplus: 2, failed: 1 };
    assert.equal(lib.gameExtraCounts(counts), "surplus 2 · failed 1");
    assert.equal(lib.gameExtraCounts(metrics.counts), "");
    assert.equal(lib.gameExtraCounts(undefined), "");
    assert.ok(lib.gameCountsText(counts).endsWith("held 1 · surplus 2 · failed 1"));
    assert.match(readFileSync(join(src, "app/generation/page.tsx"), "utf8"), /gameExtraCounts\(row\.lastGenerationMetrics\?\.counts\)/);
  });

  it("reads only mini-game run metrics", () => {
    assert.equal(lib.gameRunMetrics(`ok metrics=${JSON.stringify(metrics)}`).packId, "landmark");
    assert.equal(lib.gameRunMetrics('ok metrics={"counts":{"generated":3}}'), null);
    assert.equal(lib.gameRunMetrics("ok metrics={broken"), null);
    assert.equal(lib.gameRunMetrics(null), null);
  });

  it("renders run details with pack, locale, refresh and reasons", () => {
    const html = render(GameRunDetails, { metrics });
    for (const text of ["landmark", "hi-IN", "gha-5-1", "validated 5", "held 1", "Duplicate (3), Quality (1)", "duplicate-answer (3)", "Source unavailable"]) {
      assert.ok(html.includes(text), text);
    }
    assert.ok(!html.includes("surplus"));
  });

  it("explains outdated verification rules", () => {
    const html = render(GameInventorySummary, {
      generation: { jobs: 2, counts: metrics.counts, rejectionCategories: { duplicate: 3 } },
      hiddenByCategory: { "outdated-verification-rule": 1 },
      hidden: [{ id: "x1", packId: "fact", locale: "en-IN", reason: "outdated-verification-rule", category: "outdated-verification-rule", storedRuleVersion: "v1", currentRuleVersion: "v2" }],
    });
    assert.match(html, /2 runs/);
    assert.match(html, /Outdated verification rule \(1\)/);
    assert.match(html, /Verified under v1; current rule is v2/);
  });

  it("renders nothing for an older API", () => {
    assert.equal(render(GameInventorySummary, { hidden: [{ id: "x", packId: "p", locale: "l", reason: "source-unavailable" }] }), "");
  });
});
