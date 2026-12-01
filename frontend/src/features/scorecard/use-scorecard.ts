"use client";

import { mutationOptions, useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { useIssueHighlight } from "@/features/issues/issue-highlight";
import { staleCurrent } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Cell, Id, PlainDate, Scorecard } from "@/lib/api/types";

import { scoreWriteBody } from "./expected-score";

export function useScorecard(teamId: Id) {
  return useQuery({ queryKey: queryKeys.scorecard(teamId), queryFn: () => api.scorecard(teamId) });
}

export interface ScoreEdit {
  measurableId: Id;
  week: PlainDate;
  value: number | null;
  /**
   * The value the cell showed when the user started editing (null = empty), sent as `expected`.
   * Undefined if unknown: then no `expected` is sent.
   */
  seen?: number | null;
}

function replaceCell(scorecard: Scorecard, edit: { measurableId: Id; week: PlainDate }, update: (c: Cell) => Cell): Scorecard {
  return {
    ...scorecard,
    measurables: scorecard.measurables.map((m) =>
      m.id !== edit.measurableId
        ? m
        : { ...m, cells: m.cells.map((c) => (c.week_start === edit.week ? update(c) : c)) },
    ),
  };
}

/**
 * Save a score (SC-2). The typed value shows at once; the status stays the server's until the
 * response arrives with the recomputed one. A refusal restores the previous cell; a stale-write
 * 409 (someone else saved first, INT-21) shows the server's current cell instead, and the refetch
 * confirms it.
 *
 * `scope`: one client's score writes in a team run one at a time, in order. Each names the value
 * the user saw as `expected`, so a second quick save must not reach the server before the first
 * has landed, or it would be refused as stale against the user's own first save.
 */
export function updateScoreOptions(queryClient: QueryClient, teamId: Id) {
  const key = queryKeys.scorecard(teamId);
  return mutationOptions({
    scope: { id: `score-${teamId}` },
    mutationFn: (edit: ScoreEdit) =>
      api.putScore(teamId, edit.measurableId, edit.week, scoreWriteBody(edit.value, edit.seen)),
    onMutate: async (edit: ScoreEdit) => {
      await queryClient.cancelQueries({ queryKey: key });
      const previous = queryClient.getQueryData<Scorecard>(key);
      if (previous) queryClient.setQueryData<Scorecard>(key, replaceCell(previous, edit, (c) => ({ ...c, value: edit.value })));
      return { previous };
    },
    onError: (error, edit, context) => {
      if (context?.previous) queryClient.setQueryData(key, context.previous);
      const current = staleCurrent<Cell>(error);
      if (current) {
        queryClient.setQueryData<Scorecard>(key, (sc) => (sc ? replaceCell(sc, edit, () => current) : sc));
      }
    },
    onSuccess: (cell, edit) => {
      queryClient.setQueryData<Scorecard>(key, (current) => (current ? replaceCell(current, edit, () => cell) : current));
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: key }),
  });
}

export function useUpdateScore(teamId: Id) {
  const queryClient = useQueryClient();
  return useMutation(updateScoreOptions(queryClient, teamId));
}

/** Make it an Issue (SC-3): 201 creates, 200 returns the open Issue; either way it is highlighted. */
export function useMakeIssue(teamId: Id) {
  const queryClient = useQueryClient();
  const { setOutcome } = useIssueHighlight();
  return useMutation({
    mutationFn: ({ measurableId, week }: { measurableId: Id; week: PlainDate }) =>
      api.makeIssue(teamId, measurableId, week),
    onMutate: () => setOutcome(null),
    onSuccess: (outcome) => setOutcome(outcome),
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.resource(teamId, "issues") }),
  });
}
