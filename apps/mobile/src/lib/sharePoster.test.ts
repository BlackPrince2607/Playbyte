import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { posterImageCount } from "./sharePosterSpec";

describe("posterImageCount", () => {
  it("counts the prompt image and option images on a poll", () => {
    assert.equal(
      posterImageCount({
        kind: "moment",
        promptImageUrl: "https://cdn.example/q.png",
        options: [{ imageUrl: "https://cdn.example/a.png" }, { imageUrl: null }, { imageUrl: "https://cdn.example/b.png" }],
      }),
      3,
    );
  });

  it("does not wait on remote art for a game card", () => {
    assert.equal(posterImageCount({ kind: "game" }), 0);
  });
});
