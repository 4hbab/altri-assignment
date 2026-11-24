"use client";

import { useState } from "react";

import { ErrorAlert } from "@/components/common/error-alert";
import { SectionCard } from "@/components/common/section-card";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useTeamContext } from "@/features/team/team-context";
import { errorMessage } from "@/lib/api/client";
import type { Todo } from "@/lib/api/types";
import { addDays, instantDateLabel, weekLabel } from "@/lib/format";

import { CompletionWidget } from "./completion-widget";
import { TodoRow } from "./todo-row";
import { useSetTodoDone, useTodos } from "./use-todos";

/**
 * The To-Dos section (TD-1..3). Open To-Dos (overdue ones included) come first and done ones after,
 * each group in the server's order (due date, then created), so what needs attention is never below
 * months of finished work.
 */
export function TodosSection() {
  const { teamId, canWrite } = useTeamContext();
  const todos = useTodos(teamId);
  const setDone = useSetTodoDone(teamId);
  const [undoTarget, setUndoTarget] = useState<Todo | null>(null);

  const save = (todoId: string, done: boolean, onSettled?: () => void) => {
    // mutateAsync settles every call (mutate's own callbacks only fire for the latest one).
    setDone.mutateAsync({ todoId, done }).catch(() => undefined).finally(onSettled);
  };

  const list = todos.data;
  // The first day after the last closed week: a To-Do due before it belongs to a closed week.
  const currentWeek = list ? addDays(list.last_closed_week, 7) : null;
  const open = list?.todos.filter((t) => t.done_at === null) ?? [];
  const done = list?.todos.filter((t) => t.done_at !== null) ?? [];
  const row = (todo: Todo) => (
    <TodoRow
      key={todo.id}
      todo={todo}
      canWrite={canWrite}
      // Undoing a To-Do of a closed week can lower that week's completion for good: marking it done
      // again later stamps the new time, which counts as late. Ask first.
      confirmUndo={todo.done_at !== null && currentWeek !== null && todo.due_date < currentWeek}
      onConfirmUndo={() => setUndoTarget(todo)}
      onToggle={(value, onSettled) => save(todo.id, value, onSettled)}
    />
  );

  return (
    <SectionCard
      title="To-Dos"
      description="Seven-day commitments. Completion is for the last closed week."
      actions={list && <CompletionWidget completion={list.completion} week={list.last_closed_week} />}
    >
      <div className="flex flex-col gap-3">
        {setDone.isError && <ErrorAlert message={errorMessage(setDone.error)} onDismiss={() => setDone.reset()} />}
        {todos.isPending && <p className="text-sm text-muted-foreground">Loading To-Dos…</p>}
        {todos.isError && <ErrorAlert message={errorMessage(todos.error)} />}
        {list && (
          <ul data-testid="todos-list" aria-label="To-Dos" className="max-h-[36rem] divide-y overflow-y-auto rounded-lg border">
            {list.todos.length === 0 && (
              <li className="px-3 py-6 text-center text-sm text-muted-foreground">No To-Dos yet.</li>
            )}
            {open.map(row)}
            {done.length > 0 && (
              <li
                aria-hidden="true"
                className="bg-muted/40 px-3 py-1.5 text-xs font-medium tracking-wide text-muted-foreground uppercase"
              >
                Done
              </li>
            )}
            {done.map(row)}
          </ul>
        )}
      </div>
      <UndoPastCompletionDialog
        todo={undoTarget}
        onCancel={() => setUndoTarget(null)}
        onConfirm={(todo) => {
          setUndoTarget(null);
          save(todo.id, false);
        }}
      />
    </SectionCard>
  );
}

function UndoPastCompletionDialog({
  todo,
  onCancel,
  onConfirm,
}: {
  todo: Todo | null;
  onCancel: () => void;
  onConfirm: (todo: Todo) => void;
}) {
  return (
    <Dialog open={todo !== null} onOpenChange={(next) => !next && onCancel()}>
      {todo && (
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Undo a past completion?</DialogTitle>
            <DialogDescription>
              &ldquo;{todo.title}&rdquo; was due {weekLabel(todo.due_date)}
              {todo.done_at && <> and done {instantDateLabel(todo.done_at)}</>}, in a week that is closed. If it
              was done on time, undoing it lowers that week&apos;s completion rate, and marking it done again
              later counts as late.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={onCancel}>
              Keep it done
            </Button>
            <Button data-testid="confirm-undo-todo" onClick={() => onConfirm(todo)}>
              Undo
            </Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  );
}
