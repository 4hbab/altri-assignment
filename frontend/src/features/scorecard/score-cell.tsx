"use client";

import { STATUS_CELL_CLASSES, STATUS_GLYPHS, STATUS_LABELS } from "@/components/common/status";
import type { Cell } from "@/lib/api/types";
import { numberLabel, weekLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

import { editScoreButtonLabel, scoreEditorLabel } from "./cell-label";
import { ScoreEditor } from "./score-editor";

/**
 * One Scorecard cell (testid `score-cell-{m}-{week}`, `data-status` from the server). Clicking
 * anywhere in it except the Make it an Issue button opens the editor (when editable).
 * The status is shown as a glyph (the legend's ✓ / ✕ / …) as well as by colour, and named in
 * the edit button's accessible name (or in screen-reader text when the cell is read-only).
 */
export function ScoreCell({
  cell,
  measurableName,
  editable,
  editing,
  highlighted,
  makeIssuePending,
  onStartEdit,
  onSave,
  onCancel,
  onMakeIssue,
}: {
  cell: Cell;
  measurableName: string;
  editable: boolean;
  editing: boolean;
  highlighted: boolean;
  makeIssuePending: boolean;
  onStartEdit: () => void;
  onSave: (raw: string) => void;
  onCancel: () => void;
  onMakeIssue: () => void;
}) {
  const editorLabel = scoreEditorLabel(measurableName, cell.week_start);
  const valueText = cell.value === null ? null : numberLabel(cell.value);
  const offerIssue = editable && cell.status === "off_track";

  return (
    <td
      data-testid={`score-cell-${cell.measurable_id}-${cell.week_start}`}
      data-status={cell.status}
      onClick={editable && !editing ? onStartEdit : undefined}
      className={cn(
        "relative h-11 min-w-[3.9rem] border-l px-1 text-right align-middle tabular-nums",
        STATUS_CELL_CLASSES[cell.status],
        cell.status === "off_track" && "font-semibold",
        editable && !editing && "cursor-pointer hover:ring-2 hover:ring-ring/40 hover:ring-inset",
        highlighted && "outline-2 -outline-offset-2 outline-amber-400",
      )}
    >
      {editing ? (
        <ScoreEditor label={editorLabel} initialValue={valueText ?? ""} onSave={onSave} onCancel={onCancel} />
      ) : (
        <span className="flex items-center justify-end gap-0.5">
          {offerIssue && (
            <button
              type="button"
              data-testid={`make-issue-${cell.measurable_id}-${cell.week_start}`}
              aria-label={`Make it an Issue: ${measurableName}, week of ${weekLabel(cell.week_start)}`}
              title="Make it an Issue"
              disabled={makeIssuePending}
              onClick={(e) => {
                e.stopPropagation();
                onMakeIssue();
              }}
              className="mr-auto grid size-5 place-items-center rounded border border-rose-300 bg-background text-rose-700 shadow-xs transition-colors hover:bg-rose-100 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:opacity-50"
            >
              <svg viewBox="0 0 16 16" aria-hidden="true" className="size-3" fill="none" stroke="currentColor" strokeWidth="1.8">
                <path d="M3 14V2.5M3 3h8l-1.5 3L11 9H3" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          )}
          {editable ? (
            <button
              type="button"
              aria-label={editScoreButtonLabel(measurableName, cell.week_start, cell.value, cell.status)}
              onClick={(e) => {
                e.stopPropagation();
                onStartEdit();
              }}
              className="min-w-6 rounded px-0.5 text-right focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
            >
              {valueText ?? <span className="text-muted-foreground/50">–</span>}
            </button>
          ) : (
            <span>{valueText ?? <span className="text-muted-foreground/50">–</span>}</span>
          )}
          <span aria-hidden="true" className="w-3 text-center text-[11px] leading-none opacity-80">
            {STATUS_GLYPHS[cell.status]}
          </span>
          {!editable && <span className="sr-only">{STATUS_LABELS[cell.status]}</span>}
        </span>
      )}
    </td>
  );
}
