"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Id, Issue, IssueListStatus } from "@/lib/api/types";

/** Issues in the server's order: Issue order for unsolved (RULE-6), most recently solved first otherwise. */
export function useIssues(teamId: Id, status: IssueListStatus, enabled = true) {
  return useQuery({ queryKey: queryKeys.issues(teamId, status), queryFn: () => api.issues(teamId, status), enabled });
}

function useInvalidateIssues(teamId: Id) {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: queryKeys.resource(teamId, "issues") });
}

export function useCreateIssue(teamId: Id) {
  const invalidate = useInvalidateIssues(teamId);
  return useMutation({
    mutationFn: ({ title, priority }: { title: string; priority: number | null }) =>
      api.createIssue(teamId, title, priority),
    onSuccess: invalidate,
  });
}

/**
 * Change an Issue's priority (IS-4). The row's select shows the new value at once (usePendingValue
 * in the row, and the cached Issue here) and a refusal rolls both back; the list order always
 * comes from the server's refetch, never from the client. `expected` is the priority the row showed
 * when the user changed it: if someone else changed it meanwhile the server answers 409 (INT-21)
 * and the refetch shows their value.
 */
export function useSetPriority(teamId: Id) {
  const queryClient = useQueryClient();
  const key = queryKeys.issues(teamId, "unsolved");
  return useMutation({
    mutationFn: ({ issueId, priority, expected }: { issueId: Id; priority: number | null; expected: number | null }) =>
      api.setPriority(teamId, issueId, priority, expected),
    onMutate: async ({ issueId, priority }) => {
      await queryClient.cancelQueries({ queryKey: key });
      const previous = queryClient.getQueryData<Issue[]>(key);
      queryClient.setQueryData<Issue[]>(key, (list) => list?.map((i) => (i.id === issueId ? { ...i, priority } : i)));
      return { previous };
    },
    onError: (_error, _vars, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.resource(teamId, "issues") }),
  });
}

/** Solve (IS-5). Not optimistic: a 409 (already solved elsewhere) must not resurrect the row. */
export function useSolveIssue(teamId: Id) {
  const invalidate = useInvalidateIssues(teamId);
  return useMutation({
    mutationFn: ({ issueId, note }: { issueId: Id; note: string }) => api.solveIssue(teamId, issueId, note),
    onSettled: invalidate,
  });
}

/** Add a To-Do from an Issue (IS-6); due date and source link are set by the server. */
export function useAddTodo(teamId: Id) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ issueId, title, ownerId }: { issueId: Id; title: string; ownerId: Id }) =>
      api.addTodo(teamId, issueId, title, ownerId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.resource(teamId, "todos") }),
  });
}
