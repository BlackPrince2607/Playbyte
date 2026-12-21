import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { legalLinks, supportMailto, supportTel } from "./links";

describe("links", () => {
  it("builds legal page URLs from an override site", () => {
    assert.deepEqual(legalLinks("https://admin.maja.app/"), {
      privacy: "https://admin.maja.app/privacy",
      dataDeletion: "https://admin.maja.app/data-deletion",
    });
  });

  it("uses the production API legal pages when no site is configured", () => {
    assert.deepEqual(legalLinks(undefined), {
      privacy: "https://majaa-production.up.railway.app/privacy",
      dataDeletion: "https://majaa-production.up.railway.app/data-deletion",
    });
    assert.deepEqual(legalLinks("  "), {
      privacy: "https://majaa-production.up.railway.app/privacy",
      dataDeletion: "https://majaa-production.up.railway.app/data-deletion",
    });
  });

  it("hides legal links when the override isn't a URL", () => {
    assert.equal(legalLinks("admin.maja.app"), null);
  });

  it("encodes the support email subject and body", () => {
    assert.equal(
      supportMailto("Bug report", "Version 1.0 & Android", "help@maja.app"),
      "mailto:help@maja.app?subject=Bug%20report&body=Version%201.0%20%26%20Android",
    );
  });

  it("builds a tel link for the support phone", () => {
    assert.equal(supportTel("9131119711"), "tel:+919131119711");
  });
});
