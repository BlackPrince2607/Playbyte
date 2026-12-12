import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { dailyDayKey, msUntilDailyReset, msUntilReset, remainingUntilReset } from "./countdown";

describe("daily arena midnight reset", () => {
  it("keeps the calendar day until 12:00 AM IST", () => {
    const before = Date.parse("2026-05-04T18:29:59.000Z");
    assert.equal(dailyDayKey(before), "2026-05-04");
    assert.equal(msUntilDailyReset(before), 1000);
  });

  it("rolls the day at 12:00 AM IST for every player", () => {
    const midnight = Date.parse("2026-05-04T18:30:00.000Z");
    assert.equal(dailyDayKey(midnight), "2026-05-05");
    assert.equal(msUntilDailyReset(midnight), 24 * 60 * 60 * 1000);
  });

  it("counts down to the shared server reset instant", () => {
    const now = Date.parse("2026-05-04T12:00:00.000Z");
    assert.equal(msUntilReset("2026-05-04T18:30:00.000Z", now), 6.5 * 60 * 60 * 1000);
  });

  it("starts the next midnight once the shared reset has passed", () => {
    const midnight = Date.parse("2026-05-04T18:30:00.000Z");
    assert.equal(remainingUntilReset("2026-05-04T18:30:00.000Z", midnight), 24 * 60 * 60 * 1000);
  });
});
