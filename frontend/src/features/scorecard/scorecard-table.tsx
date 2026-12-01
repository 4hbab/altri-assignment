"use client";

import { useLayoutEffect, useRef } from "react";

import type { Measurable, PlainDate, Scorecard } from "@/lib/api/types";
import { goalLabel, weekLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

import { ScoreCell } from "./score-cell";

/**
 * The label columns stay put while the weeks scroll under them. Measurable has a fixed width (long
 * words wrap anywhere, so a name can't widen it) so Goal can be pinned right next to it (left-40 = its
 * width); otherwise scrolling slid Goal under Measurable.
 * Goal is pinned from `sm` up only: on a phone the two together would leave no room for the weeks.
 * The inset shadow is Goal's right edge (a collapsed border does not travel with a sticky cell).
 */
const MEASURABLE_COL = "sticky left-0 z-10 w-40 max-w-40 min-w-40";
const GOAL_COL = "min-w-20 sm:sticky sm:left-40 sm:z-10 sm:shadow-[inset_-1px_0_0_var(--color-border)]";

export interface CellKey {
  measurableId: string;
  week: PlainDate;
}

/**
 * The Scorecard grid (SC-1): a table with one column per week ("Aug 17" … "Nov 9") and one row
 * per Measurable with its owner, goal and unit. Statuses come from the server.
 * `highlightWeek` (the meeting's Scorecard week) marks that column with aria-current="date".
 */
export function ScorecardTable({
  scorecard,
  editable,
  highlightWeek,
  editing,
  pendingIssueKey,
  onStartEdit,
  onSave,
  onCancel,
  onMakeIssue,
}: {
  scorecard: Scorecard;
  editable: boolean;
  highlightWeek?: PlainDate;
  editing: CellKey | null;
  pendingIssueKey: CellKey | null;
  onStartEdit: (key: CellKey) => void;
  onSave: (key: CellKey, raw: string) => void;
  onCancel: () => void;
  onMakeIssue: (key: CellKey) => void;
}) {
  const same = (a: CellKey | null, m: Measurable, week: PlainDate) => a?.measurableId === m.id && a.week === week;

  // The weeks that matter (the last closed one and the current one) are the last two columns: when the
  // grid is wider than its box (below desktop width), open it scrolled to the right end so they are
  // visible without scrolling (the label columns are pinned). Again whenever the window moves to a new week.
  // The scroll padding (about the pinned columns' width) is where the browser lands a cell it scrolls into
  // view for focus; a cell still partly inside the box is not scrolled, so it can stay partly covered.
  const scroller = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el) el.scrollLeft = el.scrollWidth;
  }, [scorecard.current_week]);

  return (
    <div ref={scroller} className="scroll-pl-40 overflow-x-auto rounded-lg border sm:scroll-pl-64">
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">
          Scorecard: weekly scores for the last 13 weeks, with each Measurable&apos;s owner, goal and unit
        </caption>
        <thead className="bg-muted/60 text-xs text-muted-foreground">
          <tr>
            <th scope="col" className={cn(MEASURABLE_COL, "bg-muted px-3 py-2 text-left font-medium")}>
              Measurable
            </th>
            <th scope="col" className={cn(GOAL_COL, "bg-muted px-2 py-2 text-left font-medium")}>
              Goal
            </th>
            {scorecard.weeks.map((week) => {
              const isHighlight = week === highlightWeek;
              const isCurrent = week === scorecard.current_week;
              return (
                <th
                  key={week}
                  scope="col"
                  aria-current={isHighlight ? "date" : undefined}
                  className={cn(
                    "border-l px-1.5 py-2 text-right font-medium whitespace-nowrap",
                    isCurrent && "text-foreground",
                    isHighlight && "bg-amber-100 text-amber-900",
                  )}
                >
                  {weekLabel(week)}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {scorecard.measurables.map((m) => (
            <tr key={m.id} className="border-t">
              <th scope="row" className={cn(MEASURABLE_COL, "bg-card px-3 py-2 text-left font-normal [overflow-wrap:anywhere]")}>
                <span className="block font-medium text-foreground">{m.name}</span>
                <span className="block text-xs text-muted-foreground">{m.owner.name}</span>
              </th>
              <td className={cn(GOAL_COL, "bg-card px-2 py-2 whitespace-nowrap")}>
                <span data-testid={`measurable-goal-${m.id}`} className="font-medium tabular-nums">
                  {goalLabel(m.goal)}
                </span>{" "}
                <span className="text-xs text-muted-foreground">{m.unit}</span>
              </td>
              {m.cells.map((cell) => (
                <ScoreCell
                  key={cell.week_start}
                  cell={cell}
                  measurableName={m.name}
                  editable={editable}
                  editing={same(editing, m, cell.week_start)}
                  highlighted={cell.week_start === highlightWeek}
                  makeIssuePending={same(pendingIssueKey, m, cell.week_start)}
                  onStartEdit={() => onStartEdit({ measurableId: m.id, week: cell.week_start })}
                  onSave={(raw) => onSave({ measurableId: m.id, week: cell.week_start }, raw)}
                  onCancel={onCancel}
                  onMakeIssue={() => onMakeIssue({ measurableId: m.id, week: cell.week_start })}
                />
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
