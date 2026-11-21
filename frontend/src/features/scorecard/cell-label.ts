/**
 * Accessible names for a Scorecard cell (contracts.md section 5, "Score cell editor").
 * The editor's textbox label is fixed by the contract; the edit button's name also carries the
 * value and the status, so neither is conveyed by colour alone.
 */
import { STATUS_LABELS } from "@/components/common/status";
import type { Status } from "@/lib/api/types";
import { numberLabel, weekLabel } from "@/lib/format";

/** "Score for {Measurable name}, week of {Mon D}" (exact; E2E-06 locates the textbox by it). */
export function scoreEditorLabel(measurableName: string, weekStart: string): string {
  return `Score for ${measurableName}, week of ${weekLabel(weekStart)}`;
}

/** "Edit score for New deals closed, week of Nov 2: 8, off track" ("no score" when empty). */
export function editScoreButtonLabel(
  measurableName: string,
  weekStart: string,
  value: number | null,
  status: Status,
): string {
  const shown = value === null ? "no score" : numberLabel(value);
  return `Edit score for ${measurableName}, week of ${weekLabel(weekStart)}: ${shown}, ${STATUS_LABELS[status].toLowerCase()}`;
}
