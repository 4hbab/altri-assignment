"use client";

import { useLayoutEffect, useRef } from "react";

import type { Measurable, PlainDate, Scorecard } from "@/lib/api/types";
import { goalLabel, weekLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

import { ScoreCell } from "./score-cell";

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
  // grid is wider than its box, open it scrolled to the right end so they are visible without scrolling
  // (the Measurable column is sticky). Again whenever the window moves to a new week.
  const scroller = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el) el.scrollLeft = el.scrollWidth;
  }, [scorecard.current_week]);

  return (
    <div ref={scroller} className="overflow-x-auto rounded-lg border">
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">
          Scorecard: weekly scores for the last 13 weeks, with each Measurable&apos;s owner, goal and unit
        </caption>
        <thead className="bg-muted/60 text-xs text-muted-foreground">
          <tr>
            <th scope="col" className="sticky left-0 z-10 min-w-44 bg-muted px-3 py-2 text-left font-medium">
              Measurable
            </th>
            <th scope="col" className="min-w-20 px-2 py-2 text-left font-medium">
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
              <th scope="row" className="sticky left-0 z-10 bg-card px-3 py-2 text-left font-normal">
                <span className="block font-medium text-foreground">{m.name}</span>
                <span className="block text-xs text-muted-foreground">{m.owner.name}</span>
              </th>
              <td className="px-2 py-2 whitespace-nowrap">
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
