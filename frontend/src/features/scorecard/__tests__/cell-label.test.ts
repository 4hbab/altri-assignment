/** Accessible names of a Scorecard cell (src/features/scorecard/cell-label.ts; contracts.md section 5). */
import { describe, expect, it } from "vitest";

import { editScoreButtonLabel, scoreEditorLabel } from "../cell-label";

describe("scoreEditorLabel", () => {
  it("is exactly the contract's textbox label", () => {
    expect(scoreEditorLabel("New deals closed", "2026-11-09")).toBe("Score for New deals closed, week of Nov 9");
  });
});

describe("editScoreButtonLabel", () => {
  it("names the value and the status, not only the colour", () => {
    expect(editScoreButtonLabel("New deals closed", "2026-11-02", 8, "off_track")).toBe(
      "Edit score for New deals closed, week of Nov 2: 8, off track",
    );
    expect(editScoreButtonLabel("Customer churn", "2026-11-02", 2.5, "on_track")).toBe(
      "Edit score for Customer churn, week of Nov 2: 2.5, on track",
    );
  });

  it("says when there is no score", () => {
    expect(editScoreButtonLabel("New deals closed", "2026-11-09", null, "pending")).toBe(
      "Edit score for New deals closed, week of Nov 9: no score, pending",
    );
  });
});
