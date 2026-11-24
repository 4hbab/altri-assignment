/**
 * Unit tests for the display helpers added with the pages slice (frontend/src/lib).
 * Like FE-01..35 these run in the forks pool; FE-x7 changes process.env.TZ.
 */
import { describe, expect, it } from "vitest";
import { addDays, goalLabel, instantDateLabel, instantDateTimeLabel, numberLabel, ratingLabel } from "../format";
import { clockOffsetMs, formatMinutesSeconds, formatSectionTimer, sectionElapsedMs, sectionElapsedSeconds } from "../timer";

describe("sectionElapsedMs", () => {
  const start = "2026-11-11T15:00:00Z";
  const startMs = Date.parse(start);

  it("is 0 at the section start and counts whole milliseconds", () => {
    expect(sectionElapsedMs(start, 0, startMs)).toBe(0);
    expect(sectionElapsedMs(start, 0, startMs + 1234)).toBe(1234);
  });

  it("applies the server clock offset (client behind and ahead)", () => {
    expect(sectionElapsedMs(start, 5_000, startMs)).toBe(5_000);
    expect(sectionElapsedMs(start, -2_000, startMs + 3_500)).toBe(1_500);
  });

  it("is never negative", () => {
    expect(sectionElapsedMs(start, -10_000, startMs)).toBe(0);
  });

  it("floors fractional offsets to whole milliseconds", () => {
    expect(sectionElapsedMs(start, 0.9, startMs + 10)).toBe(10);
  });

  it("agrees with sectionElapsedSeconds at every instant", () => {
    const offset = clockOffsetMs("2026-11-11T15:06:00.250Z", startMs);
    for (const dt of [0, 999, 1000, 299_999, 360_250, 3_600_001]) {
      const ms = sectionElapsedMs(start, offset, startMs + dt);
      expect(Math.floor(ms / 1000)).toBe(sectionElapsedSeconds(start, offset, startMs + dt));
    }
    // 360 s into a 5 min Scorecard is one minute over time (E2E-27).
    expect(formatSectionTimer(Math.floor(sectionElapsedMs(start, offset, startMs) / 1000), 300)).toEqual({
      text: "+01:00",
      overTime: true,
    });
  });

  it("rejects an instant without a zone designator", () => {
    expect(() => sectionElapsedMs("2026-11-11T15:00:00", 0, startMs)).toThrow(RangeError);
  });
});

describe("formatMinutesSeconds", () => {
  it("formats a section limit exactly as the timer formats elapsed time at the limit", () => {
    for (const limit of [300, 600, 3600, 0, 3665, 6007]) {
      expect(formatMinutesSeconds(limit)).toBe(formatSectionTimer(limit, limit).text);
    }
    expect(formatMinutesSeconds(300)).toBe("05:00");
    expect(formatMinutesSeconds(3600)).toBe("60:00");
  });

  it("floors fractions and shows 00:00 for negative or non-finite input", () => {
    expect(formatMinutesSeconds(65.9)).toBe("01:05");
    expect(formatMinutesSeconds(-5)).toBe("00:00");
    expect(formatMinutesSeconds(Number.NaN)).toBe("00:00");
  });
});

describe("goalLabel", () => {
  it("renders each goal type with the contract's symbols", () => {
    expect(goalLabel({ type: "at_least", value: 10 })).toBe("≥ 10");
    expect(goalLabel({ type: "at_most", value: 3.0 })).toBe("≤ 3");
    expect(goalLabel({ type: "between", min: 2, max: 4 })).toBe("2–4");
    expect(goalLabel({ type: "exactly", value: 1 })).toBe("= 1");
    expect(goalLabel({ type: "at_least", value: 4.5 })).toBe("≥ 4.5");
  });
});

describe("numberLabel", () => {
  it("uses JavaScript's default number formatting", () => {
    expect(numberLabel(3.0)).toBe("3");
    expect(numberLabel(4.5)).toBe("4.5");
    expect(numberLabel(-0.25)).toBe("-0.25");
  });
});

describe("ratingLabel", () => {
  it("shows the server's one-decimal average with exactly one decimal, without re-rounding", () => {
    expect(ratingLabel(9)).toBe("9.0");
    expect(ratingLabel(8.5)).toBe("8.5");
    expect(ratingLabel(8.3)).toBe("8.3");
    expect(ratingLabel(10)).toBe("10.0");
    expect(ratingLabel(null)).toBe("No ratings yet");
  });
});

describe("instant labels (company time)", () => {
  it("shows the Chicago calendar day, including across the DST change", () => {
    expect(instantDateLabel("2026-11-11T15:00:00Z")).toBe("Nov 11");
    // t11: 2026-11-02T05:30Z is Sunday Nov 1, 23:30 CST.
    expect(instantDateLabel("2026-11-02T05:30:00Z")).toBe("Nov 1");
    // Before the DST change: 2026-10-26T04:59Z is Oct 25, 23:59 CDT.
    expect(instantDateLabel("2026-10-26T04:59:00Z")).toBe("Oct 25");
    expect(instantDateTimeLabel("2026-11-11T15:00:00Z")).toBe("Nov 11, 9:00 AM");
  });

  it("does not depend on the browser's time zone", () => {
    const saved = process.env.TZ;
    try {
      process.env.TZ = "Asia/Tokyo";
      expect(instantDateLabel("2026-11-12T05:30:00Z")).toBe("Nov 11");
    } finally {
      process.env.TZ = saved;
    }
  });

  it("rejects a zone-less timestamp", () => {
    expect(() => instantDateLabel("2026-11-11T15:00:00")).toThrow(RangeError);
  });
});

describe("addDays (plain dates, no time zone)", () => {
  it("moves across month, year and DST boundaries without shifting", () => {
    expect(addDays("2026-11-02", 7)).toBe("2026-11-09");
    expect(addDays("2026-10-26", 7)).toBe("2026-11-02"); // DST ends Nov 1 in Chicago
    expect(addDays("2026-12-28", 7)).toBe("2027-01-04");
    expect(addDays("2026-03-02", -1)).toBe("2026-03-01");
  });
  it("rejects a malformed date", () => {
    expect(() => addDays("2026-02-30", 1)).toThrow(RangeError);
  });
});
