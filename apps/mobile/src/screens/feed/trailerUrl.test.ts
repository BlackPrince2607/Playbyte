import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { youtubeId } from "./trailerUrl";

const ID = "dQw4w9WgXcQ";

describe("trailer URL parsing", () => {
  it("supports generated, shortened, mobile and embedded YouTube trailer URLs", () => {
    for (const url of [
      `https://www.youtube.com/watch?v=${ID}`,
      `https://m.youtube.com/watch?feature=share&v=${ID}#t=15`,
      `https://youtu.be/${ID}?si=share`,
      `https://youtube.com/embed/${ID}?playsinline=1`,
    ]) assert.equal(youtubeId(url), ID);
  });

  it("does not mistake unrelated URLs or partial IDs for playable trailers", () => {
    for (const url of [
      null, "", "not a URL",
      `https://notyoutube.com/watch?v=${ID}`,
      `https://example.com/youtube.com/watch?v=${ID}`,
      `https://youtube.com@example.com/watch?v=${ID}`,
      `https://youtu.be/${ID}extra`,
      `https://youtu.be/${ID}/extra`,
      `https://youtube.com/watch?v=short`,
      `https://youtube.com/embed/${ID}/extra`,
      `file://youtube.com/watch?v=${ID}`,
    ]) assert.equal(youtubeId(url), null);
  });
});
