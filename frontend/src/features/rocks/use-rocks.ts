"use client";

import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Id } from "@/lib/api/types";

/** This quarter's Rocks with server-computed status and progress (RK-1). Read-only. */
export function useRocks(teamId: Id) {
  return useQuery({ queryKey: queryKeys.rocks(teamId), queryFn: () => api.rocks(teamId) });
}
