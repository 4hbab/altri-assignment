/** Client-side input checks (src/features/issues/validation.ts; contracts.md section 5, "Create Issue"/"Solve"). */
import { describe, expect, it } from "vitest";

import { NOTE_MAX, TITLE_MAX, noteError, titleError } from "../validation";

describe("titleError", () => {
  it("requires a title after trimming", () => {
    expect(titleError("")).toBe("Title is required");
    expect(titleError("   \n\t")).toBe("Title is required");
  });

  it("accepts 1..200 characters and mentions 200 characters beyond that", () => {
    expect(titleError("x")).toBeNull();
    expect(titleError("x".repeat(TITLE_MAX))).toBeNull();
    expect(titleError(`  ${"x".repeat(TITLE_MAX)}  `)).toBeNull(); // trimmed first, like the server
    expect(titleError("x".repeat(TITLE_MAX + 1))).toContain("200 characters");
  });

  it("counts code points, not UTF-16 units", () => {
    const emoji = "😀"; // one code point, two UTF-16 units
    expect(emoji.length).toBe(2);
    expect(titleError(emoji.repeat(TITLE_MAX))).toBeNull();
    expect(titleError(emoji.repeat(TITLE_MAX + 1))).toContain("200 characters");
  });
});

describe("noteError", () => {
  it("requires a note after trimming", () => {
    expect(noteError("")).toBe("A note is required");
    expect(noteError("  ")).toBe("A note is required");
  });

  it("accepts up to 2000 code points", () => {
    expect(noteError("😀".repeat(NOTE_MAX))).toBeNull();
    expect(noteError("a".repeat(NOTE_MAX + 1))).toContain("2000 characters");
  });
});
