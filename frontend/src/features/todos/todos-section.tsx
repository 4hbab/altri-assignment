"use client";

import { ErrorAlert } from "@/components/common/error-alert";
import { SectionCard } from "@/components/common/section-card";
import { useTeamContext } from "@/features/team/team-context";
import { errorMessage } from "@/lib/api/client";

import { CompletionWidget } from "./completion-widget";
import { TodoRow } from "./todo-row";
import { useSetTodoDone, useTodos } from "./use-todos";

/** The To-Dos section (TD-1..3), in the server's order (due date, then created). */
export function TodosSection() {
  const { teamId, canWrite } = useTeamContext();
  const todos = useTodos(teamId);
  const setDone = useSetTodoDone(teamId);

  return (
    <SectionCard
      title="To-Dos"
      description="Seven-day commitments. Completion is for the last closed week."
      actions={todos.data && <CompletionWidget completion={todos.data.completion} week={todos.data.last_closed_week} />}
    >
      <div className="flex flex-col gap-3">
        {setDone.isError && <ErrorAlert message={errorMessage(setDone.error)} onDismiss={() => setDone.reset()} />}
        {todos.isPending && <p className="text-sm text-muted-foreground">Loading To-Dos…</p>}
        {todos.isError && <ErrorAlert message={errorMessage(todos.error)} />}
        {todos.data && (
          <ul data-testid="todos-list" aria-label="To-Dos" className="max-h-[36rem] divide-y overflow-y-auto rounded-lg border">
            {todos.data.todos.length === 0 && (
              <li className="px-3 py-6 text-center text-sm text-muted-foreground">No To-Dos yet.</li>
            )}
            {todos.data.todos.map((todo) => (
              <TodoRow
                key={todo.id}
                todo={todo}
                canWrite={canWrite}
                onToggle={(done, onSettled) => {
                  // mutateAsync settles every call (mutate's own callbacks only fire for the latest one).
                  setDone.mutateAsync({ todoId: todo.id, done }).catch(() => undefined).finally(onSettled);
                }}
              />
            ))}
          </ul>
        )}
      </div>
    </SectionCard>
  );
}
