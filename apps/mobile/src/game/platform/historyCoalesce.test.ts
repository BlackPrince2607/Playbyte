import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { createRequestCoalescer } from "./historyCoalesce";

describe("history request coalescing", () => {
  it("shares one in-flight history request across callers", async () => {
    const coalescer = createRequestCoalescer<{ completedItemIds: string[] }>(15_000);
    let calls = 0;
    const fetcher = async () => {
      calls += 1;
      await new Promise((resolve) => setTimeout(resolve, 20));
      return { completedItemIds: ["myth.sita"] };
    };
    const [first, second] = await Promise.all([coalescer.load(fetcher), coalescer.load(fetcher)]);
    assert.equal(calls, 1);
    assert.deepEqual(first.completedItemIds, ["myth.sita"]);
    assert.deepEqual(second.completedItemIds, ["myth.sita"]);
  });

  it("loads again after the shared history is invalidated", async () => {
    const coalescer = createRequestCoalescer<number>(15_000);
    let calls = 0;
    const fetcher = async () => {
      calls += 1;
      return calls;
    };
    assert.equal(await coalescer.load(fetcher), 1);
    coalescer.reset();
    assert.equal(await coalescer.load(fetcher), 2);
  });

  it("does not let an in-flight request overwrite newer history", async () => {
    const coalescer = createRequestCoalescer<string>(15_000);
    let release: ((value: string) => void) | undefined;
    const stale = coalescer.load(
      () =>
        new Promise<string>((resolve) => {
          release = resolve;
        }),
    );
    coalescer.reset();
    const fresh = coalescer.load(async () => "after-answer");
    release?.("before-answer");
    assert.equal(await stale, "before-answer");
    assert.equal(await fresh, "after-answer");
    assert.equal(await coalescer.load(async () => "should-not-run"), "after-answer");
  });

  it("keeps history isolated per account scope", async () => {
    const coalescer = createRequestCoalescer<string>(15_000);
    assert.equal(await coalescer.load(async () => "account-a", "token-a"), "account-a");
    assert.equal(await coalescer.load(async () => "account-b", "token-b"), "account-b");
    assert.equal(await coalescer.load(async () => "leaked", "token-b"), "account-b");
  });

  it("reloads after the freshness window expires", async () => {
    const coalescer = createRequestCoalescer<number>(20);
    let calls = 0;
    const fetcher = async () => {
      calls += 1;
      return calls;
    };
    assert.equal(await coalescer.load(fetcher), 1);
    await new Promise((resolve) => setTimeout(resolve, 30));
    assert.equal(await coalescer.load(fetcher), 2);
  });
});
