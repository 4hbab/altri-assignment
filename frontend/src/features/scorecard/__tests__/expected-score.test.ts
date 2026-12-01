/**
 * Lost-update protection for scores (BONUS-2, INT-21): the body the score editor sends and the
 * value it was looking at (src/features/scorecard/expected-score.ts). FE-36..39, FE-47.
 */
import { describe, expect, it } from "vitest";

import type { Scorecard } from "@/lib/api/types";

import { EXACT_SCORE_LIMIT, cellValue, scoreWriteBody } from "../expected-score";

const scorecard = {
  weeks: ["2026-11-02", "2026-11-09"],
  current_week: "2026-11-09",
  last_closed_week: "2026-11-02",
  measurables: [
    {
      id: "m1",
      name: "New deals closed",
      unit: "count",
      owner: { id: "u2", name: "Blake Brooks" },
      goal: { type: "at_least", value: 10 },
      cells: [
        { measurable_id: "m1", week_start: "2026-11-02", value: 8, status: "off_track" },
        { measurable_id: "m1", week_start: "2026-11-09", value: null, status: "pending" },
      ],
    },
  ],
} as unknown as Scorecard;

describe("scoreWriteBody", () => {
  it("FE-36 always names the value the editor started from, including an empty cell", () => {
    expect(scoreWriteBody(12, 8)).toEqual({ value: 12, expected: 8 });
    expect(scoreWriteBody(null, 8)).toEqual({ value: null, expected: 8 });
    expect(scoreWriteBody(12, null)).toEqual({ value: 12, expected: null });
    expect(JSON.stringify(scoreWriteBody(12, null))).toBe('{"value":12,"expected":null}');
    expect(JSON.stringify(scoreWriteBody(4.5, 2.1))).toBe('{"value":4.5,"expected":2.1}');
  });

  it("FE-37 keeps every score below 10^11 exact (at most 15 significant digits round-trip a double)", () => {
    expect(scoreWriteBody(1, 99_999_999_999.9999)).toEqual({ value: 1, expected: 99_999_999_999.9999 });
    expect(JSON.stringify(scoreWriteBody(1, -99_999_999_999.9999))).toBe('{"value":1,"expected":-99999999999.9999}');
  });

  it("FE-38 omits `expected` (last write wins) for a score too large to compare exactly", () => {
    expect(EXACT_SCORE_LIMIT).toBe(1e11);
    expect(scoreWriteBody(1, 1e11)).toEqual({ value: 1 });
    expect(scoreWriteBody(1, -999_999_999_999.0003)).toEqual({ value: 1 });
    expect("expected" in scoreWriteBody(null, 5e11)).toBe(false);
  });
});

describe("scoreWriteBody without a seen value", () => {
  it("FE-47 omits `expected` when the editor's starting value is unknown (never guesses it from the cache)", () => {
    expect(scoreWriteBody(12, undefined)).toEqual({ value: 12 });
    expect("expected" in scoreWriteBody(12, undefined)).toBe(false);
    expect(JSON.stringify(scoreWriteBody(null, undefined))).toBe('{"value":null}');
  });
});

describe("cellValue", () => {
  it("FE-39 reads the shown value of one cell; unknown cells read as empty", () => {
    expect(cellValue(scorecard, { measurableId: "m1", week: "2026-11-02" })).toBe(8);
    expect(cellValue(scorecard, { measurableId: "m1", week: "2026-11-09" })).toBeNull();
    expect(cellValue(scorecard, { measurableId: "m9", week: "2026-11-02" })).toBeNull();
    expect(cellValue(undefined, { measurableId: "m1", week: "2026-11-02" })).toBeNull();
  });
});
