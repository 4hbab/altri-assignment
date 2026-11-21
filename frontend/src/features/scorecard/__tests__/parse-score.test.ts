/** parseScoreInput (src/features/scorecard/parse-score.ts): what the score editor accepts (SC-2). */
import { describe, expect, it } from "vitest";

import { parseScoreInput } from "../parse-score";

describe("parseScoreInput", () => {
  it("treats empty or blank text as clearing the score", () => {
    expect(parseScoreInput("")).toEqual({ ok: true, value: null });
    expect(parseScoreInput("   ")).toEqual({ ok: true, value: null });
  });

  it("accepts plain decimals", () => {
    const cases: Array<[string, number]> = [
      ["12", 12],
      [" 9 ", 9],
      ["0", 0],
      ["-3", -3],
      ["+2", 2],
      ["4.5", 4.5],
      ["98.25", 98.25],
      [".5", 0.5],
      ["-.5", -0.5],
      ["5.", 5],
    ];
    for (const [text, value] of cases) expect(parseScoreInput(text), text).toEqual({ ok: true, value });
  });

  it("refuses exponents, NaN, Infinity, hex, separators and junk", () => {
    for (const text of ["1e3", "1E3", "NaN", "Infinity", "-Infinity", "0x10", "1,000", "1 000", "abc", ".", "-", "1.2.3", "--1"]) {
      expect(parseScoreInput(text), text).toEqual({ ok: false });
    }
  });
});
