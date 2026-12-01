import type { Id, PlainDate, Scorecard } from "@/lib/api/types";

/**
 * Lost-update protection for scores (BONUS-2, INT-21). The editor sends the value it was looking at
 * as `expected`; the server saves only if the cell still holds it, else answers 409 with the current
 * cell.
 *
 * A score has at most 4 decimals, so below 10^11 it has at most 15 significant digits, and any such
 * decimal survives a trip through a JS double unchanged: the number we send is the one the server
 * stored. A larger score (up to 16 digits) may not, and an inexact `expected` would be refused on
 * every save, so for those the editor falls back to last write wins (no `expected`), as SC-2 allows.
 */
export const EXACT_SCORE_LIMIT = 1e11;

export interface ScoreWriteBody {
  value: number | null;
  expected?: number | null;
}

/** `seen` undefined = the editor's starting value is unknown: no `expected` (never guessed from the cache). */
export function scoreWriteBody(value: number | null, seen: number | null | undefined): ScoreWriteBody {
  if (seen === undefined) return { value };
  if (seen !== null && Math.abs(seen) >= EXACT_SCORE_LIMIT) return { value };
  return { value, expected: seen };
}

/** The value a cell shows now (null for an empty or unknown cell). */
export function cellValue(scorecard: Scorecard | undefined, key: { measurableId: Id; week: PlainDate }): number | null {
  const measurable = scorecard?.measurables.find((m) => m.id === key.measurableId);
  return measurable?.cells.find((c) => c.week_start === key.week)?.value ?? null;
}
