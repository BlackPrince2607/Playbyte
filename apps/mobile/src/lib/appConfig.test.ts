import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { decideForceUpdateFor, type AppConfig } from "./appConfigLogic";

const STORE = "https://play.google.com/store/apps/details?id=app.maja.mobile";

describe("force update decision", () => {
  it("does not force when minVersionCode is 0", () => {
    const config: AppConfig = {
      android: { minVersionCode: 0, storeUrl: STORE },
      ios: {},
    };
    assert.equal(
      decideForceUpdateFor(config, {
        platform: "android",
        build: 10,
        version: "1.0.0",
        fallbackStoreUrl: STORE,
      }).required,
      false,
    );
  });

  it("forces android builds below the minimum code", () => {
    const config: AppConfig = {
      android: { minVersionCode: 14, storeUrl: STORE },
      ios: {},
    };
    assert.equal(
      decideForceUpdateFor(config, {
        platform: "android",
        build: 13,
        version: "1.0.5",
        fallbackStoreUrl: STORE,
      }).required,
      true,
    );
    assert.equal(
      decideForceUpdateFor(config, {
        platform: "android",
        build: 14,
        version: "1.0.6",
        fallbackStoreUrl: STORE,
      }).required,
      false,
    );
    assert.equal(
      decideForceUpdateFor(config, {
        platform: "android",
        build: 15,
        version: "1.0.7",
        fallbackStoreUrl: STORE,
      }).required,
      false,
    );
  });

  it("fails open when config is missing", () => {
    assert.equal(
      decideForceUpdateFor(null, {
        platform: "android",
        build: 1,
        version: "1.0.0",
        fallbackStoreUrl: STORE,
      }).required,
      false,
    );
  });
});
