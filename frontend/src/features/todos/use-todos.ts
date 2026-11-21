"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Id, TodoList } from "@/lib/api/types";

export function useTodos(teamId: Id) {
  return useQuery({ queryKey: queryKeys.todos(teamId), queryFn: () => api.todos(teamId) });
}

/**
 * Mark a To-Do done or not done (TD-3). While the request is in flight the row's checkbox shows
 * the requested state (usePendingValue); the done time, overdue flag and completion rate are the
 * server's, from the response and the refetch. A refusal leaves the server's state in place.
 */
export function useSetTodoDone(teamId: Id) {
  const queryClient = useQueryClient();
  const key = queryKeys.todos(teamId);
  return useMutation({
    mutationFn: ({ todoId, done }: { todoId: Id; done: boolean }) => api.setTodoDone(teamId, todoId, done),
    onSuccess: (todo) => {
      queryClient.setQueryData<TodoList>(key, (list) =>
        list ? { ...list, todos: list.todos.map((t) => (t.id === todo.id ? todo : t)) } : list,
      );
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: key }),
  });
}
