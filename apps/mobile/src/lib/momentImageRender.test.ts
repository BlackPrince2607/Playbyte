import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import ts from "typescript";

import * as theme from "../theme/colors";
import * as lib from "./momentImage";

/* Renders the real MomentImage component against minimal React and React Native stand-ins. */
type Node = { type: any; props: Record<string, any> };

function mount() {
  let state: any;
  let effects: Array<() => unknown> = [];
  const timers: Array<() => void> = [];
  const el = (type: any, props: Record<string, any>): Node => ({ type, props });
  const modules: Record<string, unknown> = {
    react: {
      memo: (fn: unknown) => fn,
      useEffect: (fn: () => unknown) => effects.push(fn),
      useReducer: (reduce: any, arg: any, init: any) => {
        state ??= init(arg);
        return [state, (event: any) => (state = reduce(state, event))];
      },
    },
    "react/jsx-runtime": { jsx: el, jsxs: el, Fragment: "Fragment" },
    "react-native": {
      Image: "Image", Pressable: "Pressable", Text: "Text", View: "View",
      Linking: { openURL: async () => true },
      StyleSheet: { create: (s: unknown) => s, absoluteFill: {} },
    },
    "../lib/momentImage": lib,
    "../theme/colors": theme,
  };
  const source = readFileSync(new URL("../components/MomentImage.tsx", import.meta.url), "utf8");
  const code = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const exports: Record<string, any> = {};
  new Function("require", "exports", "setTimeout", "clearTimeout", code)(
    (name: string) => modules[name], exports, (fn: () => void) => timers.push(fn), () => undefined,
  );
  const expand = (node: any): any => {
    if (Array.isArray(node)) return node.map(expand);
    if (!node || typeof node !== "object") return node;
    if (typeof node.type === "function") return expand(node.type(node.props));
    return { type: node.type, props: { ...node.props, children: expand(node.props.children) } };
  };
  const render = (url: string, extra: Record<string, unknown> = {}): Node => {
    const image = lib.resolveImage(url, { subject: "Taj Mahal", credit: "A. Author", license: "CC BY 4.0", width: 800, height: 450 });
    const props = { image, fallbackIcon: "🏏", showCredit: true, ...extra };
    effects = [];
    timers.length = 0;
    exports.MomentImage(props);
    effects.forEach((fn) => fn());
    return expand(exports.MomentImage(props));
  };
  return { render, fire: () => timers.pop()?.(), credits: (props: Record<string, unknown>): Node => expand(exports.MomentImageCredit(props)) };
}

function all(node: any, type: string): Node[] {
  if (Array.isArray(node)) return node.flatMap((n) => all(n, type));
  if (!node || typeof node !== "object") return [];
  return [...(node.type === type ? [node] : []), ...all(node.props.children, type)];
}
const texts = (node: Node) => all(node, "Text").map((n) => n.props.children);

function find(node: any, type: string): Node | undefined {
  if (Array.isArray(node)) return node.map((n) => find(n, type)).find(Boolean);
  if (!node || typeof node !== "object") return undefined;
  return node.type === type ? node : find(node.props.children, type);
}

describe("MomentImage rendering", () => {
  it("renders the card's image and shows credit once loaded", () => {
    const view = mount();
    const url = "https://cdn.example.com/feed/a.jpg";
    const image = find(view.render(url), "Image")!;
    assert.equal(image.props.source.uri, url);
    assert.equal(image.props.resizeMode, "cover");
    assert.equal(image.props.accessibilityLabel, "Taj Mahal");
    assert.equal(find(view.render(url), "Text"), undefined);
    image.props.onLoad();
    assert.deepEqual(texts(view.render(url)), ["A. Author", "· CC BY 4.0"]);
    assert.ok(lib.imageMemory.isLoaded(url));
    assert.equal(find(mount().render(url), "Image")!.props.fadeDuration, 0);
  });

  it("retries a broken image and then shows the fallback in the same frame", () => {
    const view = mount();
    const url = "https://cdn.example.com/feed/broken.jpg";
    const style = { width: 300, height: 150 };
    for (let i = 0; i < lib.IMAGE_RETRY_DELAYS_MS.length; i++) {
      find(view.render(url, { style }), "Image")!.props.onError();
      const waiting = view.render(url, { style });
      assert.equal(waiting.props.testID, "moment-image");
      assert.ok(waiting.props.style.includes(style));
      view.fire();
    }
    find(view.render(url, { style }), "Image")!.props.onError();
    const failed = view.render(url, { style, fallbackLabel: "Image unavailable" });
    assert.equal(failed.props.testID, "moment-image-fallback");
    assert.ok(failed.props.style.includes(style));
    assert.equal(failed.props.accessibilityLabel, "Image unavailable");
    assert.equal(mount().render(url).props.testID, "moment-image-fallback");
  });

  it("does not carry one card's state over to another", () => {
    const view = mount();
    find(view.render("https://cdn.example.com/feed/one.jpg"), "Image")!.props.onLoad();
    const next = view.render("https://cdn.example.com/feed/two.jpg");
    assert.equal(find(next, "Image")!.props.source.uri, "https://cdn.example.com/feed/two.jpg");
    assert.equal(find(next, "Text"), undefined);
  });
});

describe("image credit rendering", () => {
  const long = "Ministry of Information and Broadcasting, Government of India Press Bureau";
  const image = (n: string) => lib.resolveImage(`https://cdn.example.com/feed/${n}.jpg`, {
    alt: "Taj Mahal", credit: long, license: "CC BY-SA 4.0", licenseUrl: "https://creativecommons.org/licenses/by-sa/4.0",
    sourceUrl: `https://commons.wikimedia.org/wiki/File:${n}.jpg`, width: 960, height: 400,
  })!;
  const shrink = (n: Node) => Object.assign({}, ...n.props.style.flat(3).filter(Boolean)).flexShrink;

  it("shortens only the author and opens the full credit", () => {
    const img = image("credit1");
    lib.imageMemory.markLoaded(img.url);
    const opened: unknown[] = [];
    const view = mount().render(img.url, { image: img, frameWidth: 280, onCreditPress: (a: unknown) => opened.push(a) });
    const [author, license] = all(view, "Text");
    assert.equal(shrink(author), 1);
    assert.equal(shrink(license), 0);
    const button = find(view, "Pressable")!;
    assert.equal(button.props.accessibilityRole, "button");
    assert.equal(button.props.accessibilityLabel, `Image credit: ${long}, CC BY-SA 4.0`);
    assert.ok(button.props.accessibilityHint);
    button.props.onPress();
    assert.deepEqual(opened, [img.attribution]);
  });

  it("stacks the credit on a narrow picture and stays readable without a link", () => {
    const img = image("credit2");
    lib.imageMemory.markLoaded(img.url);
    const view = mount().render(img.url, { image: img, frameWidth: 150 });
    assert.deepEqual(texts(view), [long, "CC BY-SA 4.0"]);
    assert.equal(find(view, "Pressable")!.props.accessibilityRole, "link");
    const bare = mount().render("https://cdn.example.com/feed/a.jpg");
    const plain = find(bare, "Pressable")!;
    assert.equal(plain.props.accessibilityRole, "text");
    assert.equal(plain.props.accessibilityState.disabled, false);
  });

  it("reports a failed image", () => {
    const url = "https://cdn.example.com/feed/gone.jpg";
    lib.imageMemory.markFailed(url);
    const failed: string[] = [];
    mount().render(url, { onFailed: (u: string) => failed.push(u) });
    assert.deepEqual(failed, [url]);
  });

  it("lists tile credits, speaks all of them, and holds its space", () => {
    const links = lib.optionsCreditLinks(["1", "2", "3", "4"].map((n, i) => ({
      id: n, label: n, sortOrder: i, imageUrl: `https://cdn.example.com/${n}.jpg`,
      image: { credit: `Author ${n}`, license: "CC BY 4.0" },
    })));
    const view = mount();
    assert.deepEqual(texts(view.credits({ links: links.slice(0, 2) })), ["Author 1", "· CC BY 4.0", "Author 2", "· CC BY 4.0"]);
    let opened = 0;
    const many = view.credits({ links, onPress: () => opened++ });
    assert.deepEqual(texts(many), ["Author 1", "· CC BY 4.0", "+3 more", "· CC BY 4.0"]);
    assert.match(many.props.accessibilityLabel, /Author 4, CC BY 4\.0/);
    many.props.onPress();
    assert.equal(opened, 1);
    const empty = view.credits({ links: [], reserved: 2 });
    assert.equal(empty.type, "View");
    assert.equal(empty.props.style[1].minHeight, 2 * lib.CREDIT_LINE_HEIGHT);
  });
});
