"use client";

import { useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";
import { usePendingValue } from "@/hooks/use-pending-value";
import type { Issue } from "@/lib/api/types";
import { instantDateTimeLabel, issueSourceLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

import { PrioritySelect } from "./priority-select";

/**
 * One Issue (testid `issue-row-{id}`): title, source Measurable and week, owner, created (or
 * solved) time, priority, and the row actions the user may take.
 */
export function IssueRow({
  issue,
  canWrite,
  highlighted,
  onPriority,
  onSolve,
  onAddTodo,
}: {
  issue: Issue;
  canWrite: boolean;
  highlighted: boolean;
  /** Save a priority, naming the one the user saw (INT-21); returns when the request has finished either way. */
  onPriority: (priority: number | null, expected: number | null) => Promise<unknown>;
  onSolve: () => void;
  onAddTodo: () => void;
}) {
  const ref = useRef<HTMLLIElement>(null);
  const priority = usePendingValue(issue.priority);
  const solved = issue.solved_at !== null;

  useEffect(() => {
    if (highlighted) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [highlighted]);

  return (
    <li
      ref={ref}
      data-testid={`issue-row-${issue.id}`}
      data-highlighted={highlighted ? "true" : undefined}
      className={cn(
        "flex flex-wrap items-start gap-3 px-3 py-3 transition-colors",
        highlighted && "bg-amber-50 ring-2 ring-amber-300 ring-inset",
      )}
    >
      {!solved && (
        <div className="w-[5.5rem] shrink-0">
          {canWrite ? (
            <PrioritySelect
              ariaLabel="Priority"
              value={priority.shown}
              onChange={(value) => {
                const seen = priority.shown;
                priority.begin(value);
                void onPriority(value, seen).finally(priority.settle);
              }}
              className="h-8 w-[5.5rem] px-2 pr-6"
            />
          ) : (
            <PriorityChip priority={issue.priority} />
          )}
        </div>
      )}
      <div className="min-w-0 flex-1">
        <p className="font-medium break-words">{issue.title}</p>
        {issue.source && (
          <p className="mt-0.5 text-xs font-medium text-rose-700">{issueSourceLabel(issue.source)}</p>
        )}
        <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
          <span>Owner: {issue.owner.name}</span>
          {solved && issue.solved_at ? (
            <span>
              Solved <time dateTime={issue.solved_at}>{instantDateTimeLabel(issue.solved_at)}</time>
            </span>
          ) : (
            <span>
              Opened <time dateTime={issue.created_at}>{instantDateTimeLabel(issue.created_at)}</time>
            </span>
          )}
        </div>
        {solved && issue.resolution_note && (
          <p className="mt-2 rounded-md bg-muted/60 px-2.5 py-1.5 text-sm break-words whitespace-pre-line">
            {issue.resolution_note}
          </p>
        )}
      </div>
      {canWrite && (
        <div className="flex shrink-0 gap-2">
          <Button variant="outline" size="sm" onClick={onAddTodo}>
            Add To-Do
          </Button>
          {!solved && (
            <Button size="sm" onClick={onSolve}>
              Solve
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

function PriorityChip({ priority }: { priority: number | null }) {
  return (
    <span className="inline-flex h-8 items-center rounded-md border px-2 text-xs text-muted-foreground">
      {priority === null ? "No priority" : `P${priority}`}
    </span>
  );
}
