import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import type { FeedMoment, MomentImageMeta } from "../api";
import { mergeMomentFeedItem } from "../screens/feed/momentAnswer";
import { parseFeedSnapshot } from "./feedCache";
import {
  fallbackFrameHeight,
  IMAGE_FAILURE_TTL_MS,
  IMAGE_RETRY_DELAYS_MS,
  imageCredit,
  ImageMemory,
  imageLoadReducer,
  initialLoadState,
  mediaBudget,
  momentImageUrls,
  numericLabel,
  optionMedia,
  optionsCredit,
  optionsCreditLinks,
  promptFrame,
  promptMedia,
  resolveImage,
  safeImageUrl,
  tileLayout,
  uncreditedImageUrl,
} from "./momentImage";

const URL_A = "https://cdn.test/storage/v1/object/public/moment-media/feed/cricket/Q1-abc.jpg";
const URL_B = "https://cdn.test/storage/v1/object/public/moment-media/feed/cricket/Q2-def.jpg";
const meta: MomentImageMeta = {
  subject: "MS Dhoni", alt: "MS Dhoni", credit: "Asha", license: "CC BY-SA 4.0",
  sourceUrl: "https://commons.wikimedia.org/wiki/File:A.jpg", provider: "wikimedia-commons",
  width: 960, height: 480, aspectRatio: 2, fit: "cover",
};
const card = (over: Partial<FeedMoment> = {}): FeedMoment => ({
  type: "moment", id: "m1", cardType: "pulse", prompt: "Which team did MS Dhoni lead?", category: null,
  options: [{ id: "a", label: "India", sortOrder: 0 }, { id: "b", label: "Nepal", sortOrder: 1 }],
  myOptionId: null, result: null, ...over,
});
const frame = { pageWidth: 360, pageHeight: 740, insetTop: 24, optionCount: 4, promptLength: 60, promptFontSize: 20, promptLineHeight: 28 };
const tick = () => new Promise((r) => setTimeout(r, 0));

describe("moment image metadata", () => {
  it("reads the fields the feed API sends", () => {
    const media = promptMedia(card({ promptImageUrl: URL_A, promptImage: meta, imageStatus: "attached" }));
    assert.equal(media.kind, "image");
    if (media.kind !== "image") return;
    const { attribution, ...image } = media.image;
    assert.deepEqual(image, { url: URL_A, ratio: 2, fit: "cover", alt: "MS Dhoni", credit: "Asha · CC BY-SA 4.0", sourceUrl: meta.sourceUrl });
    assert.equal(attribution?.author, "Asha");
  });

  it("keeps older uploads without metadata uncropped", () => {
    const image = resolveImage(URL_A, null)!;
    assert.equal(image.fit, "contain");
    assert.equal(image.credit, undefined);
    assert.equal(resolveImage(URL_A, { width: 0, height: 0 })!.fit, "contain");
  });

  it("credits licensed photos only", () => {
    assert.equal(imageCredit({ ...meta, provider: "maja-design" }), undefined);
    assert.equal(imageCredit({ license: "CC0" }), "CC0");
    assert.equal(resolveImage(URL_A, { ...meta, sourceUrl: "javascript:alert(1)" })!.sourceUrl, undefined);
  });

  it("resolves option tiles and their credit", () => {
    const options = [
      { id: "a", label: "A", sortOrder: 0, imageUrl: URL_A, image: meta },
      { id: "b", label: "B", sortOrder: 1, imageUrl: URL_B, image: { ...meta, credit: "Ravi" } },
    ];
    assert.equal(optionMedia(options[1])!.url, URL_B);
    assert.equal(optionsCredit(options), "Asha · CC BY-SA 4.0 / Ravi · CC BY-SA 4.0");
    assert.deepEqual(promptMedia(card({ options, imageStatus: "attached" })), { kind: "none" });
    assert.deepEqual(momentImageUrls(card({ options, promptImageUrl: URL_A })), [URL_A, URL_B]);
  });
});

describe("broken and missing images", () => {
  it("rejects unusable URLs", () => {
    for (const bad of [null, undefined, "", "  ", "feed/a.jpg", "file:///etc/passwd", "javascript:x", "https://", "https://a b/c.jpg", 4]) {
      assert.equal(safeImageUrl(bad), null);
    }
    assert.equal(safeImageUrl(` ${URL_A} `), URL_A);
  });

  it("shows a deliberate fallback only where an image was expected", () => {
    assert.deepEqual(promptMedia(card()), { kind: "none" });
    assert.deepEqual(promptMedia(card({ imageStatus: "not-eligible" })), { kind: "none" });
    assert.deepEqual(promptMedia(card({ imageStatus: "fallback" })), { kind: "fallback", required: false });
    assert.deepEqual(promptMedia(card({ imageStatus: "attached", promptImageUrl: null })), { kind: "fallback", required: false });
    assert.deepEqual(promptMedia(card({ promptImageUrl: "broken" })), { kind: "fallback", required: false });
    assert.deepEqual(promptMedia(card({ imageRequired: true })), { kind: "fallback", required: true });
  });

  it("retries a bounded number of times and then falls back", () => {
    let state = initialLoadState(URL_A);
    for (let i = 0; i < IMAGE_RETRY_DELAYS_MS.length; i++) {
      state = imageLoadReducer(state, { type: "error", url: URL_A });
      assert.equal(state.status, "retrying");
      state = imageLoadReducer(state, { type: "retry", url: URL_A });
      assert.equal(state.status, "loading");
    }
    state = imageLoadReducer(state, { type: "error", url: URL_A });
    assert.equal(state.status, "failed");
    assert.equal(imageLoadReducer(state, { type: "retry", url: URL_A }).status, "failed");
  });

  it("recovers when a retry succeeds", () => {
    let state = imageLoadReducer(initialLoadState(URL_A), { type: "error", url: URL_A });
    state = imageLoadReducer(state, { type: "retry", url: URL_A });
    assert.equal(imageLoadReducer(state, { type: "load", url: URL_A }).status, "loaded");
  });

  it("ignores late events from a previous card's image", () => {
    const state = imageLoadReducer(initialLoadState(URL_A), { type: "reset", url: URL_B });
    assert.equal(imageLoadReducer(state, { type: "error", url: URL_A }), state);
    assert.equal(imageLoadReducer(state, { type: "load", url: URL_A }).status, "loading");
  });
});

describe("image caching", () => {
  it("prefetches each URL once and retries failed prefetches", async () => {
    const memory = new ImageMemory();
    const calls: string[] = [];
    const ok = async (u: string) => (calls.push(u), true);
    memory.warm([URL_A, URL_A], ok);
    await tick();
    memory.warm([URL_A], ok);
    memory.warm([URL_B], async (u) => { calls.push(u); throw new Error("offline"); });
    await tick();
    memory.warm([URL_B], ok);
    await tick();
    assert.deepEqual(calls, [URL_A, URL_B, URL_B]);
    assert.ok(memory.isLoaded(URL_A) && memory.isLoaded(URL_B));
  });

  it("forgets failures after a cool-off and bounds memory", () => {
    let now = 0;
    const memory = new ImageMemory(() => now, 2);
    memory.markFailed(URL_A);
    assert.ok(memory.hasFailed(URL_A));
    now = IMAGE_FAILURE_TTL_MS + 1;
    assert.ok(!memory.hasFailed(URL_A));
    for (const u of ["1", "2", "3"]) memory.markLoaded(u);
    assert.ok(!memory.isLoaded("1") && memory.isLoaded("3"));
  });

  it("keeps image metadata in the feed snapshot and takes the newest image on refresh", () => {
    const item = card({ promptImageUrl: URL_A, promptImage: meta, imageStatus: "attached" });
    const snap = parseFeedSnapshot({ ownerId: "u", lang: "en", items: [item], cursor: null, savedAt: 1000 }, "u", "en", 2000)!;
    assert.deepEqual((snap.items[0] as FeedMoment).promptImage, meta);
    const merged = mergeMomentFeedItem({ ...item, result: { totalResponses: 3, optionCounts: {} } }, { ...item, promptImageUrl: URL_B });
    assert.equal(merged.promptImageUrl, URL_B);
  });
});

describe("image layout", () => {
  it("fits the space left on the card", () => {
    const roomy = promptFrame({ ...frame, pageHeight: 900 }, 2)!;
    assert.equal(roomy.width, mediaBudget(frame).width);
    assert.equal(roomy.height, Math.round(roomy.width / 2));
    const tight = promptFrame({ ...frame, pageHeight: 600 }, 2)!;
    assert.ok(tight.height < roomy.height && tight.height >= 64);
    assert.ok(tight.width / tight.height <= 2.45);
  });

  it("always reserves space for a required image", () => {
    const tiny = { ...frame, pageHeight: 480 };
    assert.equal(fallbackFrameHeight(tiny, false), 0);
    assert.ok(fallbackFrameHeight(tiny, true) >= 64);
    assert.equal(promptFrame(tiny, 2, false), null);
    assert.ok(promptFrame(tiny, 2, true)!.height >= 64);
    assert.ok(tileLayout({ ...frame, optionCount: 2 }, { labels: ["A", "B"] }).imageHeight >= 100);
  });

  it("keeps numeric answers in Hindi", () => {
    assert.equal(numericLabel("1983"), "1983");
    assert.equal(numericLabel("₹400"), "₹400");
    assert.equal(numericLabel("Dhoni 7"), "");
  });

  it("keeps licensed images off surfaces without credits", () => {
    assert.equal(uncreditedImageUrl(URL_A, { ...meta, license: "CC BY-SA 4.0" }), null);
    assert.equal(uncreditedImageUrl(URL_A, { ...meta, license: "Public domain" }), URL_A);
    assert.equal(uncreditedImageUrl(URL_A, null), URL_A);
    const source = "https://commons.wikimedia.org/wiki/File:A.jpg";
    const links = optionsCreditLinks([{ id: "1", label: "A", sortOrder: 0, imageUrl: URL_A, image: { ...meta, sourceUrl: source } }]);
    assert.deepEqual(links.map((l) => [l.credit, l.sourceUrl]), [[imageCredit(meta), source]]);
    const api = readFileSync(new URL("../api.ts", import.meta.url), "utf8");
    assert.match(api, /"X-Image-Credits": "1"/);
  });

  it("is wired into the feed card and answer tiles", () => {
    const page = readFileSync(new URL("../screens/feed/MomentFeedPage.tsx", import.meta.url), "utf8");
    const button = readFileSync(new URL("../components/AnswerButton.tsx", import.meta.url), "utf8");
    assert.match(page, /promptMedia\(local\)/);
    assert.match(page, /<MomentImageFallback/);
    assert.equal(page.match(/imageMeta=\{o\.image\}/g)?.length, 2);
    assert.match(button, /resolveImage\(imageUrl, imageMeta\)/);
  });
});
