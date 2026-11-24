"use client";

import { Checkbox } from "@/components/ui/checkbox";
import { usePendingValue } from "@/hooks/use-pending-value";
import type { Todo } from "@/lib/api/types";
import { instantDateTimeLabel, weekLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

/** One To-Do (testid `todo-row-{id}`): done checkbox, title, owner, due date, overdue flag, source Issue. */
export function TodoRow({
  todo,
  canWrite,
  confirmUndo = false,
  onConfirmUndo,
  onToggle,
}: {
  todo: Todo;
  canWrite: boolean;
  /** Unchecking asks for confirmation (via `onConfirmUndo`) instead of saving straight away. */
  confirmUndo?: boolean;
  onConfirmUndo?: () => void;
  /** Save done/undo; `onSettled` runs when the request has finished either way. */
  onToggle: (done: boolean, onSettled: () => void) => void;
}) {
  const doneState = usePendingValue(todo.done_at !== null);
  const done = doneState.shown;
  const checkboxId = `todo-done-${todo.id}`;
  return (
    <li data-testid={`todo-row-${todo.id}`} className="flex items-start gap-3 px-3 py-2.5">
      {canWrite && (
        <Checkbox
          id={checkboxId}
          aria-label={`Done: ${todo.title}`}
          checked={done}
          disabled={doneState.isPending}
          onCheckedChange={(value) => {
            if (value !== true && confirmUndo && onConfirmUndo) {
              onConfirmUndo();
              return;
            }
            doneState.begin(value === true);
            onToggle(value === true, doneState.settle);
          }}
          className="mt-0.5"
        />
      )}
      <div className="min-w-0 flex-1">
        <p className={cn("text-sm font-medium break-words", done && "text-muted-foreground line-through")}>{todo.title}</p>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
          <span>{todo.owner.name}</span>
          <span>Due {weekLabel(todo.due_date)}</span>
          {todo.done_at && (
            <span className="text-emerald-700">
              Done <time dateTime={todo.done_at}>{instantDateTimeLabel(todo.done_at)}</time>
            </span>
          )}
          {todo.source_issue && <span className="truncate">From: {todo.source_issue.title}</span>}
        </div>
      </div>
      {todo.overdue && (
        <span
          data-testid="overdue-badge"
          className="shrink-0 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-800"
        >
          Overdue
        </span>
      )}
    </li>
  );
}
