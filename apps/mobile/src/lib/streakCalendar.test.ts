import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { countWeekDone, streakMonthCells, streakWeekCells } from "./streakCalendar";

describe("streak week strip", () => {
  it("shows the Monday to Sunday week and marks the current streak", () => {
    // 2026-12-19 is a Saturday.
    const cells = streakWeekCells({ today: "2026-12-19", streak: 3, claimedDays: ["2026-12-19"] });
    assert.equal(cells.length, 7);
    assert.deepEqual(
      cells.map((cell) => cell.label),
      ["M", "T", "W", "T", "F", "S", "S"],
    );
    assert.equal(cells[5]?.date, "2026-12-19");
    assert.equal(cells[5]?.state, "today");
    assert.equal(cells[4]?.state, "done");
    assert.equal(cells[3]?.state, "done");
    assert.equal(cells[2]?.state, "idle");
    assert.equal(cells[6]?.state, "idle");
  });

  it("marks yesterday missed after a broken streak", () => {
    const cells = streakWeekCells({
      today: "2026-12-19",
      streak: 4,
      claimedDays: ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-19"],
      missed: true,
    });
    assert.equal(cells[4]?.date, "2026-12-18");
    assert.equal(cells[4]?.state, "missed");
    assert.equal(cells[5]?.state, "today");
    assert.equal(cells[3]?.state, "done");
  });

  it("counts completed days in the current week", () => {
    assert.equal(countWeekDone({ today: "2026-12-19", streak: 3, claimedDays: ["2026-12-19"] }), 3);
  });
});

describe("streak month calendar", () => {
  it("starts the grid on Monday and marks today", () => {
    const cells = streakMonthCells({
      today: "2026-12-19",
      year: 2026,
      month: 11,
      streak: 3,
      claimedDays: ["2026-12-17", "2026-12-18", "2026-12-19"],
    });
    assert.equal(cells.length % 7, 0);
    assert.equal(cells[0]?.date, "2026-11-30");
    assert.equal(cells[0]?.state, "outside");
    const today = cells.find((cell) => cell.date === "2026-12-19");
    assert.equal(today?.state, "today");
    assert.equal(cells.find((cell) => cell.date === "2026-12-18")?.state, "done");
    assert.equal(cells.find((cell) => cell.date === "2026-12-20")?.state, "future");
  });
});
