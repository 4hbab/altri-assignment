"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Id } from "@/lib/api/types";

export function useTeamDetail(teamId: Id, enabled: boolean) {
  return useQuery({ queryKey: queryKeys.teamDetail(teamId), queryFn: () => api.team(teamId), enabled });
}
