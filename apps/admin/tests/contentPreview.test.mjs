import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

/* Renders the real ContentPreview to HTML. TypeScript transpiles it so this runs on Node 20. */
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

const cms = load("lib/cms.ts");
const { ContentPreview } = load("components/cms/ContentPreview.tsx");
const render = (props) => renderToStaticMarkup(React.createElement(ContentPreview, { prompt: "Pick one", options: [], ...props }));
const styles = (html, name) =>
  [...html.matchAll(new RegExp(`<[^>]*data-preview="${name}"[^>]*>`, "g"))].map((m) => m[0].match(/style="([^"]*)"/)[1]);

const meta = { key: "feed/a.jpg", subject: "Kohli", alt: "Kohli", credit: "Asha", license: "CC BY 4.0", width: 600, height: 600, fit: "cover",
  sourceUrl: "https://commons.wikimedia.org/wiki/File:A.jpg", licenseUrl: "https://creativecommons.org/licenses/by/4.0" };
const options = [
  { id: "a", label: "Kohli", imageUrl: "https://cdn.test/a.jpg", imageKey: "feed/a.jpg", sortOrder: 0 },
  { id: "b", label: "Ravichandran Ashwin Krishnamurthy", imageUrl: "https://cdn.test/b.jpg", imageKey: "feed/b.jpg", sortOrder: 1 },
];
const media = { status: "attached", options: { 0: meta, 1: { ...meta, key: "feed/b.jpg", credit: "Ravi" } } };

describe("two-image preview layout", () => {
  it("gives both images the same fixed frame whatever the label length", () => {
    const html = render({ options, media });
    const frames = styles(html, "tile-image");
    assert.equal(frames.length, 2);
    assert.equal(frames[0], frames[1]);
    assert.match(frames[0], /aspect-ratio:1 \/ 1/);
    assert.match(frames[0], /width:100%/);
    assert.match(frames[0], /flex-shrink:0/);
    assert.match(frames[0], /object-fit:cover/);
    assert.match(styles(html, "image-grid")[0], /repeat\(2, minmax\(0, 1fr\)\)/);
  });

  it("stacks the label under the image and lets it wrap", () => {
    const html = render({ options, media });
    for (const tile of styles(html, "image-tile")) {
      assert.match(tile, /flex-direction:column/);
      assert.match(tile, /min-width:0/);
    }
    assert.match(html, /overflow-wrap:anywhere[^>]*>Ravichandran Ashwin Krishnamurthy/);
  });

  it("keeps a frame for an option without an image and does not crop unknown uploads", () => {
    const frames = styles(render({ options: [options[0], { id: "c", label: "None" }] }), "tile-image");
    assert.equal(frames.length, 2);
    assert.match(frames[0], /object-fit:contain/);
    assert.match(frames[1], /aspect-ratio:1 \/ 1/);
  });

  it("matches game image pairs", () => {
    const frames = styles(render({ attributes: { leftImage: "https://cdn.test/l.jpg", rightImage: "https://cdn.test/r.jpg" } }), "tile-image");
    assert.equal(frames.length, 2);
    assert.equal(frames[0], frames[1]);
  });

  it("leaves text-only cards as rows", () => {
    const html = render({ options: [{ label: "Yes" }, { label: "No" }] });
    assert.equal(styles(html, "image-grid").length, 0);
    assert.match(html, />Yes</);
  });
});

describe("preview credits", () => {
  it("shows credits with source and licence links below the images", () => {
    const html = render({ options, media });
    assert.ok(html.indexOf("Asha") > html.lastIndexOf('data-preview="tile-image"'));
    assert.match(html, /Ravi/);
    assert.match(html, /creativecommons\.org\/licenses\/by\/4\.0/);
  });

  it("ignores metadata recorded for another image", () => {
    assert.equal(cms.optionImageMeta(media, { ...options[0], imageKey: "feed/other.jpg" }, 0), undefined);
    assert.equal(cms.optionImageMeta(media, options[1], 0).credit, "Ravi");
  });

  it("finds metadata on review rows", () => {
    assert.equal(cms.reviewMedia({ media }, {}).options[0].credit, "Asha");
    assert.equal(cms.reviewMedia({}, { imageMeta: { prompt: meta } }).prompt.credit, "Asha");
    assert.equal(cms.reviewMedia(undefined, { imageMeta: "x" }), null);
  });
});
