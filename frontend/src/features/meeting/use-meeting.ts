"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useTeamRealtime } from "@/features/realtime/realtime-provider";
import { isApiError } from "@/lib/api/client";
import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Id, MeetingState, Section } from "@/lib/api/types";

/**
 * The team's meeting as this tab shows it: the active one, or the one that just ended (so its
 * summary stays on screen). The WebSocket snapshot and pushes write the same cache entry; see
 * MeetingSync for how out-of-order states are resolved.
 */
export function useActiveMeeting(teamId: Id) {
  const { sync } = useTeamRealtime();
  return useQuery({
    queryKey: queryKeys.activeMeeting(teamId),
    queryFn: async () => sync.reconcileSnapshot(await api.activeMeeting(teamId), false),
  });
}

export function useMeetingSummary(teamId: Id, meetingId: Id | undefined) {
  return useQuery({
    queryKey: queryKeys.summary(teamId, meetingId ?? ""),
    queryFn: () => api.summary(teamId, meetingId ?? ""),
    enabled: meetingId !== undefined,
  });
}

/** The Level 10 agenda (sections and minutes) from the server, for screens without a running meeting. */
export function useAgenda() {
  return useQuery({ queryKey: queryKeys.agenda(), queryFn: api.agenda, staleTime: Infinity });
}

/**
 * The summary of the team's most recently ended meeting (or null), so it stays reachable after a
 * refresh or by someone who arrives late. It also fills that meeting's summary cache entry.
 */
export function useLastSummary(teamId: Id) {
  const queryClient = useQueryClient();
  return useQuery({
    queryKey: queryKeys.lastSummary(teamId),
    queryFn: async () => {
      const summary = await api.lastSummary(teamId);
      if (summary) queryClient.setQueryData(queryKeys.summary(teamId, summary.meeting_id), summary);
      return summary;
    },
  });
}

function conflictMeetingId(error: unknown): Id | null {
  if (!isApiError(error) || error.status !== 409) return null;
  const details = error.details as { meeting_id?: unknown } | null;
  return typeof details?.meeting_id === "string" ? details.meeting_id : null;
}

/** Meeting commands (MT-2..4, MT-8). Each REST response is applied through MeetingSync. */
export function useMeetingActions(teamId: Id) {
  const { sync } = useTeamRealtime();
  const queryClient = useQueryClient();
  const apply = (state: MeetingState) => sync.apply(state);
  const refetch = () => sync.refetchIfActive();

  const start = useMutation({
    mutationFn: async () => {
      try {
        return await api.startMeeting(teamId);
      } catch (error) {
        // INT-11: someone else started first. Join their meeting instead of failing.
        const existing = conflictMeetingId(error);
        if (existing === null) throw error;
        return api.joinMeeting(teamId, existing);
      }
    },
    onSuccess: apply,
  });

  const join = useMutation({
    mutationFn: (meetingId: Id) => api.joinMeeting(teamId, meetingId),
    onSuccess: apply,
    onError: refetch,
  });

  const advance = useMutation({
    mutationFn: ({ meetingId, from }: { meetingId: Id; from: Section }) => api.advanceMeeting(teamId, meetingId, from),
    onSuccess: apply,
    onError: refetch,
  });

  const rate = useMutation({
    mutationFn: ({ meetingId, rating }: { meetingId: Id; rating: number }) => api.rateMeeting(teamId, meetingId, rating),
    onSuccess: apply,
    onError: refetch,
  });

  const end = useMutation({
    mutationFn: async (meetingId: Id) => {
      const summary = await api.endMeeting(teamId, meetingId);
      queryClient.setQueryData(queryKeys.summary(teamId, meetingId), summary);
      try {
        apply(await api.meeting(teamId, meetingId));
      } catch {
        // The meeting has ended either way; the `meeting` push (or a refetch) brings its state.
        void refetch();
      }
      return summary;
    },
    onError: refetch,
  });

  return { start, join, advance, rate, end };
}
