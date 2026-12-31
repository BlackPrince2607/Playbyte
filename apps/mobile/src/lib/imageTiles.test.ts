import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import ts from "typescript";

import type { FeedMoment, MomentImageMeta } from "../api";
import { defaultToPool } from "../game/engines/quiz/logic/engine";
import type { ContentItem } from "../game/content/types";
import { en, hi } from "../i18n/strings";
import * as theme from "../theme/colors";
import * as typography from "../theme/typography";
import { parseFeedSnapshot } from "./feedCache";
import * as feedLayout from "./feedLayout";
import * as lib from "./momentImage";

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
const url = (n: string) => `https://cdn.test/moment-media/feed/cricket/${n}.jpg`;
const meta: MomentImageMeta = {
  subject: "MS Dhoni", alt: "MS Dhoni", credit: "Asha", license: "CC BY-SA 4.0",
  licenseUrl: "https://creativecommons.org/licenses/by-sa/4.0",
  sourceUrl: "https://commons.wikimedia.org/wiki/File:A.jpg", provider: "wikimedia-commons",
  width: 600, height: 600, fit: "cover",
};
// Feed page heights are the screen height minus the bottom navigation.
const screens = [[320, 570], [360, 640], [360, 710], [412, 845]].map(([pageWidth, pageHeight]) => ({
  pageWidth, pageHeight, insetTop: 24, optionCount: 2, promptLength: 40, promptFontSize: 22, promptLineHeight: 30,
}));
const SHORT = ["Kohli", "Rohit"];
const MIXED = ["Kohli", "Ravichandran Ashwin"];

/* Renders the real AnswerButton against minimal stand-ins. */
type Node = { type: any; props: Record<string, any> };
function loadAnswerButton() {
  const el = (type: any, props: Record<string, any>): Node => ({ type, props });
  const same = (v: unknown) => v;
  const modules: Record<string, unknown> = {
    react: { useEffect: () => undefined },
    "react/jsx-runtime": { jsx: el, jsxs: el, Fragment: "Fragment" },
    "react-native": { Pressable: "Pressable", Text: "Text", View: "View", StyleSheet: { create: same } },
    "react-native-reanimated": {
      __esModule: true, default: { View: "AnimatedView" }, Easing: { out: same, cubic: same },
      useAnimatedStyle: (f: () => unknown) => f(), useSharedValue: (value: unknown) => ({ value }), withSpring: same, withTiming: same,
    },
    "expo-haptics": {},
    "../context/LanguageContext": { useLanguage: () => ({ fonts: typography.fonts }) },
    "../game/ui/feedback": { prefersReducedMotion: () => true },
    "../lib/feedLayout": feedLayout,
    "../lib/momentImage": lib,
    "./MomentImage": { MomentImage: "MomentImage", MomentImageFallback: "MomentImageFallback" },
    "../theme/colors": theme,
    "../theme/typography": typography,
  };
  const code = ts.transpileModule(read("../components/AnswerButton.tsx"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports: Record<string, any> = {};
  new Function("require", "exports", code)((name: string) => {
    assert.ok(name in modules, `missing stand-in for ${name}`);
    return modules[name];
  }, exports);
  return exports.AnswerButton as (props: Record<string, unknown>) => Node;
}
function all(node: any, type: string): Node[] {
  if (Array.isArray(node)) return node.flatMap((n) => all(n, type));
  if (!node || typeof node !== "object") return [];
  return [...(node.type === type ? [node] : []), ...all(node.props.children, type)];
}
const flat = (style: any): Record<string, any> => Object.assign({}, ...[style].flat(5).filter(Boolean));

describe("two-image tile layout", () => {
  const AnswerButton = loadAnswerButton();

  it("renders both images at one fixed size when a name wraps", () => {
    for (const screen of screens) {
      const tile = lib.tileLayout(screen, { labels: MIXED, credits: 2 });
      const [a, b] = MIXED.map((label, i) => AnswerButton({ label, imageUrl: url(`${i}`), imageMeta: meta, tile }));
      const [sa, sb] = [a, b].map((n) => flat(all(n, "MomentImage")[0].props.style));
      assert.deepEqual(sa, sb);
      assert.equal(sa.width, tile.imageWidth);
      assert.equal(sa.height, tile.imageHeight);
      assert.equal(sa.flex, undefined);
      assert.equal(sa.flexShrink, 0);
      assert.equal(sa.flexGrow, 0);
      const label = all(b, "Text")[0];
      assert.ok(label.props.numberOfLines >= 2);
      if (!tile.stacked) assert.equal(flat(label.props.style).flex, undefined);
      assert.equal(flat(label.props.style).fontSize, flat(all(a, "Text")[0].props.style).fontSize);
      assert.ok(tile.labelFontSize >= 13 && tile.labelFontSize <= typography.feedCard.option.fontSize);
    }
  });

  it("shrinks labels slightly so a long word fits on narrow tiles", () => {
    const narrow = lib.tileLayout(screens[0], { labels: MIXED });
    assert.ok(narrow.labelFontSize < typography.feedCard.option.fontSize);
    assert.ok(narrow.labelFontSize * 0.58 * "Ravichandran".length <= narrow.labelWidth);
    assert.equal(lib.tileLayout(screens[0], { labels: SHORT }).labelFontSize, typography.feedCard.option.fontSize);
    assert.equal(lib.tileLayout(screens[3], { labels: MIXED }).labelFontSize, typography.feedCard.option.fontSize);
    assert.equal(lib.tileLayout(screens[0], { labels: ["x".repeat(60), "B"] }).labelFontSize, 13);
  });

  it("does not resize an image when it is selected, answered or missing", () => {
    const tile = lib.tileLayout(screens[2], { labels: MIXED });
    const base = { label: MIXED[1], imageUrl: url("a"), imageMeta: meta, tile };
    const states = [{}, { selected: true, showCheck: true }, { selected: true, showCheck: true, percent: 60 }, { incorrect: true, percent: 40 }];
    const boxes = states.map((s) => {
      const node = AnswerButton({ ...base, ...s });
      const box = flat(all(node, "AnimatedView")[0].props.style);
      const img = flat(all(node, "MomentImage")[0].props.style);
      return [box.borderWidth, box.paddingHorizontal, box.paddingVertical, img.width, img.height];
    });
    for (const box of boxes) assert.deepEqual(box, boxes[0]);
    assert.equal(boxes[0][1], lib.TILE.pad);
    const missing = flat(all(AnswerButton({ label: "None", tile }), "MomentImageFallback")[0].props.style);
    assert.deepEqual([missing.width, missing.height], [tile.imageWidth, tile.imageHeight]);
    const answered = AnswerButton({ ...base, label: "", percent: 60, selected: true });
    assert.equal(answered.props.accessibilityLabel, "MS Dhoni, 60%");
    assert.equal(answered.props.accessibilityState.selected, true);
  });

  it("keeps square pictures square when there is room", () => {
    for (const screen of screens.slice(1)) {
      const tile = lib.tileLayout(screen, { labels: MIXED, ratio: 1, credits: 2 });
      assert.equal(tile.imageWidth, tile.imageHeight);
      assert.equal(lib.tileFit(lib.resolveImage(url("a"), meta)!, tile), "cover");
    }
  });

  it("fits small screens and shows the whole picture in a shortened frame", () => {
    for (const screen of screens) {
      for (const labels of [SHORT, MIXED, ["A very long answer that keeps going and going", "B"]]) {
        const tile = lib.tileLayout(screen, { labels, credits: 2 });
        const { width, free } = lib.mediaBudget({ ...screen, dense: tile.dense, optionCount: 0 });
        const inset = 2 * (lib.TILE.pad + lib.TILE.border);
        assert.ok(tile.gridWidth <= width + 2 * lib.TILE.bleed);
        const lines = Math.min(tile.labelLines, Math.max(...labels.map((l) => lib.estimateLines(l, tile.labelWidth / (tile.labelFontSize * 0.56)))));
        const used = tile.stacked
          ? 2 * (tile.imageHeight + inset) + tile.rowGap + lib.creditBlockHeight(2)
          : tile.imageHeight + inset + lib.TILE.labelGap + lib.TILE.labelPadBottom + lines * tile.labelLineHeight + lib.creditBlockHeight(2);
        if (!tile.stacked) assert.ok(2 * (tile.imageWidth + inset) + lib.TILE.gap <= tile.gridWidth);
        // Up to 8px may come out of the card's own padding to keep a photo uncropped.
        assert.ok(used <= free + 8, `${screen.pageWidth}x${screen.pageHeight}: ${used} > ${free}`);
        assert.ok(tile.imageHeight >= 56);
      }
    }
    const four = lib.tileLayout({ ...screens[2], optionCount: 4 }, { labels: [...MIXED, ...MIXED], credits: 4 });
    assert.ok(four.imageHeight < four.imageWidth);
    assert.equal(lib.tileFit(lib.resolveImage(url("a"), meta)!, { imageWidth: 120, imageHeight: 60 }), "contain");
  });

  it("allows for larger system text and mixed picture shapes", () => {
    const normal = lib.tileLayout(screens[0], { labels: MIXED, credits: 2 });
    const large = lib.tileLayout(screens[0], { labels: MIXED, credits: 2, fontScale: 2 });
    assert.ok(large.imageHeight <= normal.imageHeight);
    const wide = lib.resolveImage(url("w"), { ...meta, width: 900, height: 600 });
    assert.equal(lib.tileRatio([wide, wide]), 1.5);
    assert.equal(lib.tileRatio([wide, lib.resolveImage(url("a"), meta)]), 1);
    assert.equal(lib.tileRatio([lib.resolveImage(url("a"), null), null]), 1);
    assert.equal(lib.estimateLines("Ravichandran Ashwin", 13), 2);
    assert.equal(lib.estimateLines("", 10), 1);
  });

  it("computes one layout per card and no fixed row height", () => {
    const page = read("../screens/feed/MomentFeedPage.tsx");
    assert.equal(page.match(/tileLayout\(/g)?.length, 1);
    assert.equal(page.match(/tile=\{tiles\}/g)?.length, 2);
    assert.doesNotMatch(page, /styles\.gridRow, \{ height/);
    assert.match(read("../components/SharePoster.tsx"), /tile && styles\.optionTileBorder/);
  });
});

describe("image-first feed cards", () => {
  const AnswerButton = loadAnswerButton();
  const inset = 2 * (lib.TILE.pad + lib.TILE.border);
  // Photo sizes the padded layout produced on the same screens.
  const before = [100, 120, 120, 146];

  it("gives each photo clearly more of the card than the padded tiles did", () => {
    screens.forEach((screen, i) => {
      const tile = lib.tileLayout(screen, { labels: SHORT, credits: 2 });
      assert.ok(tile.imageWidth * tile.imageHeight >= before[i] ** 2 * 1.3, `${screen.pageWidth}: ${tile.imageWidth}x${tile.imageHeight}`);
    });
  });

  it("fills the tile edge to edge and leaves the photo untinted", () => {
    for (const screen of screens) {
      const tile = lib.tileLayout(screen, { labels: SHORT, credits: 2 });
      const node = AnswerButton({ label: "Kohli", imageUrl: url("a"), imageMeta: meta, tile, selected: true, showCheck: true, percent: 60 });
      const box = flat(all(node, "AnimatedView")[0].props.style);
      const img = flat(all(node, "MomentImage")[0].props.style);
      assert.equal(box.paddingHorizontal, 0);
      assert.equal(box.paddingVertical, 0);
      if (!tile.stacked) assert.equal(flat(node.props.style).width, tile.imageWidth + inset);
      for (const style of [box, img]) {
        assert.equal(style.opacity, undefined);
        assert.equal(style.tintColor, undefined);
      }
      // The vote bar is drawn behind the photo and the result badge stays on top of it.
      const [body] = all(node, "AnimatedView");
      const order = [body.props.children].flat(3).filter(Boolean);
      assert.equal(all(order[0], "MomentImage").length, 0);
      assert.equal(all(order[0], "AnimatedView").length, 1);
      const frame = all(node, "View").find((v) => all(v, "MomentImage").length && flat(v.props.style).width === tile.imageWidth)!;
      assert.ok(all(frame, "Text").some((t) => [t.props.children].flat().join("") === "60%"));
    }
  });

  it("stacks a pair only when that shows a clearly larger, uncropped photo", () => {
    const mid = lib.tileLayout(screens[1], { labels: SHORT, credits: 2 });
    assert.equal(mid.stacked, false);
    const tall = lib.tileLayout(screens[3], { labels: MIXED, credits: 2 });
    assert.equal(tall.stacked, true);
    assert.equal(tall.imageWidth, tall.imageHeight);
    assert.ok(tall.labelWidth >= 120);
    const node = AnswerButton({ label: "Kohli", imageUrl: url("a"), imageMeta: meta, tile: tall, percent: 60 });
    assert.equal(flat(all(node, "AnimatedView")[0].props.style).flexDirection, "row");
    assert.ok(all(node, "View").some((v) => flat(v.props.style).left === tall.imageWidth));
    assert.equal(lib.tileLayout({ ...screens[3], optionCount: 4 }, { labels: [...SHORT, ...SHORT] }).stacked, false);
    assert.match(read("../screens/feed/MomentFeedPage.tsx"), /tiles\.stacked \? local\.options\.map/);
  });

  it("keeps photos square and the grid bounded in a desktop-sized window", () => {
    const tile = lib.tileLayout({ ...screens[3], pageWidth: 1280, pageHeight: 730 }, { labels: SHORT, credits: 2 });
    assert.equal(tile.imageWidth, tile.imageHeight);
    assert.ok(tile.gridWidth <= 560);
    const hero = lib.promptFrame({ ...screens[3], pageWidth: 1280, pageHeight: 900, optionCount: 2 }, 16 / 9)!;
    assert.ok(hero.width <= 440);
  });

  it("gives long English and Hindi labels the lines they need", () => {
    const long = lib.tileLayout(screens[2], { labels: ["Gadar: Ek Prem Katha Special Extended Edition", "Jab We Met"], credits: 2 });
    assert.ok(long.labelLines >= 3);
    const hindi = lib.tileLayout(screens[2], { labels: ["दीपिका पादुकोण", "यामी गौतम"], credits: 2, labelLineHeight: 24 });
    assert.equal(hindi.labelLineHeight, 24);
    assert.equal(hindi.imageWidth, hindi.imageHeight);
  });

  it("keeps the picture on a short screen when the copy really fits", () => {
    const prompt = "If Gulab jamun had a topping bar, what would you add?";
    const optionLabels = ["Crushed almonds", "Chopped pistachios", "Toasted coconut", "A little extra syrup"];
    const input = { pageWidth: 320, pageHeight: 571, insetTop: 24, optionCount: 4, prompt, promptLength: prompt.length,
      promptFontSize: 19, promptLineHeight: 26, optionLabels, dense: true };
    assert.ok(lib.promptFrame(input, 2.4, false));
    assert.equal(lib.promptFrame({ ...input, pageHeight: 480 }, 2.4, false), null);
    // Room is kept for the two-line message a wrong answer shows on a narrow card.
    const reserved = lib.mediaBudget({ ...input, status: "Not this time. The right answer is ticked." }).free;
    assert.equal(lib.mediaBudget(input).free - reserved, 20);
  });

  it("grows a framed photo only into its blurred side bars", () => {
    const roomy = { ...screens[3], optionCount: 4 };
    const framed = lib.resolveImage(url("f"), { ...meta, width: 960, height: 540, contentWidth: 0.54 })!;
    const whole = lib.resolveImage(url("w"), { ...meta, width: 960, height: 540, contentWidth: 1 })!;
    const a = lib.promptFrame(roomy, framed.ratio, false, framed)!;
    const b = lib.promptFrame(roomy, whole.ratio, false, whole)!;
    assert.equal(b.height, Math.round(b.width / whole.ratio));
    assert.ok(a.height > b.height);
    assert.ok(a.width / a.height >= framed.ratio * 0.54);
    const partly = lib.resolveImage(url("p"), { ...meta, width: 960, height: 540, contentWidth: 0.9 })!;
    assert.ok(Math.abs(lib.tallestRatio(partly.ratio, partly) - partly.ratio * 0.9) < 1e-9);
    assert.equal(lib.resolveImage(url("x"), { ...meta, contentWidth: 7 })!.contentWidth, undefined);
    const short = { ...screens[0], optionCount: 4, dense: true };
    const low = lib.promptFrame(short, framed.ratio, true, framed)!;
    assert.equal(low.width, lib.mediaBudget(short).width);
    // A short frame shows the whole subject and never cuts off its top and bottom.
    assert.equal(lib.promptFit(framed, low), "contain");
    assert.equal(lib.promptFit(framed, a), "cover");
    assert.equal(lib.promptFit(whole, low), "cover");
  });

  it("keeps older wide pipeline photos at their stored shape", () => {
    const old = lib.resolveImage(url("o"), { ...meta, width: 960, height: 400 })!;
    assert.equal(old.ratio, 2.4);
    assert.equal(lib.tallestRatio(old.ratio, old), 2.4);
    const roomy = { ...screens[3], optionCount: 4 };
    const frame = lib.promptFrame(roomy, old.ratio, true, old)!;
    assert.equal(frame.width, Math.min(lib.mediaBudget(roomy).width, 440));
    assert.ok(Math.abs(frame.width / frame.height - 2.4) < 0.03);
    const puzzle = lib.resolveImage(url("z"), { ...meta, width: 960, height: 400, provider: "maja-design", license: "generated-by-maja" })!;
    assert.equal(lib.tallestRatio(puzzle.ratio, puzzle), 2.4);
  });

  it("gives a 45-character answer a fifth line on a narrow tile", () => {
    const labels = ["Gadar: Ek Prem Katha Special Extended Edition", "Jab We Met"];
    const narrow = lib.tileLayout({ ...screens[0], prompt: "Which film has the more memorable soundtrack?", promptLength: 48, optionLabels: labels, status: "Pick one to see how everyone voted" }, { labels, credits: 2 });
    assert.ok(narrow.labelLines >= 5, String(narrow.labelLines));
    assert.ok(narrow.imageHeight >= 72, String(narrow.imageHeight));
    assert.ok(narrow.imageWidth >= 110, String(narrow.imageWidth));
    const wider = lib.tileLayout({ ...screens[1], optionLabels: labels }, { labels, credits: 2 });
    assert.ok(wider.labelLines >= 4);
    assert.equal(wider.imageWidth, wider.imageHeight);
  });

  it("places the picture between the question and the answers, as in the Stitch designs", () => {
    const page = read("../screens/feed/MomentFeedPage.tsx");
    const question = page.indexOf("numberOfLines={PROMPT_LINES}");
    const picture = page.indexOf("fit: promptFit(media.image, frame)");
    assert.ok(question > 0 && picture > question && picture < page.indexOf("styles.status,"));
    assert.match(page, /borderRadius: MEDIA_RADIUS/);
  });
});

describe("image credits", () => {
  const option = (id: string, image: MomentImageMeta | null, label = id) => ({ id, label, sortOrder: 0, imageUrl: url(id), image });

  it("carries author, licence, both links and the change note", () => {
    assert.deepEqual(lib.imageAttribution(meta), {
      credit: "Asha · CC BY-SA 4.0", author: "Asha", license: "CC BY-SA 4.0", licenseUrl: meta.licenseUrl,
      sourceUrl: meta.sourceUrl, provider: "Wikimedia Commons", title: "MS Dhoni", modified: true, required: true,
    });
  });

  it("falls back sensibly when fields are missing or unsafe", () => {
    assert.equal(lib.imageCredit({ license: "GODL-India", provider: "wikimedia-commons" }), "Wikimedia Commons · GODL-India");
    assert.equal(lib.imageCredit({ sourceUrl: "https://www.example.org/p" }), "example.org");
    assert.equal(lib.imageCredit({ credit: "Asha" }), "Asha");
    assert.equal(lib.imageAttribution({ width: 600, height: 600 }), undefined);
    assert.equal(lib.imageAttribution({ credit: "Maja", license: "generated-by-maja" }), undefined);
    assert.equal(lib.imageAttribution({ ...meta, licenseUrl: "http://x.test/l" })!.licenseUrl, undefined);
    assert.equal(lib.imageAttribution({ ...meta, licenseUrl: "javascript:alert(1)" })!.licenseUrl, undefined);
    assert.equal(lib.imageAttribution({ ...meta, license: "CC0" })!.required, false);
    assert.equal(lib.imageAttribution("junk" as unknown as MomentImageMeta), undefined);
  });

  it("keeps separate photos by the same author and names each tile", () => {
    const other = { ...meta, sourceUrl: "https://commons.wikimedia.org/wiki/File:B.jpg" };
    const links = lib.optionsCreditLinks([option("a", meta, "Kohli"), option("b", other, "Rohit"), option("c", meta), option("d", null)]);
    assert.deepEqual(links.map((l) => [l.title, l.urls]), [["Kohli", [url("a"), url("c")]], ["Rohit", [url("b")]]]);
  });

  it("leads a long list with a required credit", () => {
    const links = lib.optionsCreditLinks([
      option("a", { credit: "Free", license: "CC0" }), option("b", meta), option("c", { credit: "Ravi", license: "CC BY 4.0" }),
    ]);
    const summary = lib.creditSummary(links);
    assert.equal(summary.shown[0].author, "Asha");
    assert.equal(summary.more, 2);
    assert.equal(summary.moreLicenses, "CC0, CC BY 4.0");
    assert.equal(lib.creditBlockHeight(0), 0);
    assert.equal(lib.creditBlockHeight(4), lib.creditBlockHeight(2));
  });

  it("survives the offline feed snapshot", () => {
    const item = { type: "moment", id: "m", cardType: "pulse", prompt: "Pick", category: null, myOptionId: null, result: null,
      options: [option("a", meta), option("b", { ...meta, credit: "Ravi" })] } as FeedMoment;
    const stored = JSON.parse(JSON.stringify({ ownerId: "u", lang: "en", items: [item], cursor: null, savedAt: 1000 }));
    const back = parseFeedSnapshot(stored, "u", "en", 2000)!.items[0] as FeedMoment;
    assert.deepEqual(lib.optionsCreditLinks(back.options), lib.optionsCreditLinks(item.options));
    assert.match(read("./appUpgrade.ts"), /clearFeedSnapshot\(\)/);
  });

  it("passes credits through to game image clues", () => {
    const item = { id: "i", answer: "Taj", attributes: {}, media: [{ kind: "image", url: url("g"), credit: "Asha", license: "CC BY 4.0" }] } as unknown as ContentItem;
    assert.equal(lib.imageCredit(defaultToPool(item)!.clues[0].credit), "Asha · CC BY 4.0");
    const plain = { ...item, media: [{ kind: "image", url: url("g") }] } as ContentItem;
    assert.ok(!("credit" in defaultToPool(plain)!.clues[0]));
  });

  it("is shown on every surface that draws a card image", () => {
    const root = fileURLToPath(new URL("..", import.meta.url));
    const files = (readdirSync(root, { recursive: true }) as string[]).filter((f) => f.endsWith(".tsx"));
    const users = files.filter((f) => /\.(promptImageUrl|imageUrl)\b/.test(readFileSync(join(root, f), "utf8"))).map((f) => f.replace(/\\/g, "/")).sort();
    assert.deepEqual(users, ["components/SharePoster.tsx", "screens/feed/MomentFeedPage.tsx", "screens/live/LiveNowScreen.tsx"]);
    for (const f of ["screens/feed/MomentFeedPage.tsx", "screens/live/LiveNowScreen.tsx", "game/ui/kit.tsx"]) {
      const source = readFileSync(join(root, f), "utf8");
      assert.match(source, /useImageCredits\(\)/, f);
      assert.match(source, /\{credits\.sheet\}/, f);
      assert.match(source, /<MomentImageCredit/, f);
    }
    assert.match(read("../screens/feed/MomentFeedPage.tsx"), /uncreditedImageUrl\(local\.promptImageUrl, local\.promptImage\)/);
  });

  it("has wording in both languages", () => {
    for (const key of Object.keys(en).filter((k) => k.startsWith("imageCredit")) as (keyof typeof en)[]) {
      assert.ok(hi[key] && hi[key] !== en[key], key);
      assert.deepEqual(hi[key].match(/\{\w+\}/g), en[key].match(/\{\w+\}/g), key);
    }
  });
});
