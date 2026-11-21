"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";

import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Id } from "@/lib/api/types";

export function useUsers() {
  return useQuery({ queryKey: queryKeys.users(), queryFn: api.users });
}

export function useMe() {
  return useQuery({ queryKey: queryKeys.me(), queryFn: api.me });
}

/** Sign in as a seeded user, then go to the first team (teams are sorted by name by the server). */
export function useSignIn() {
  const queryClient = useQueryClient();
  const router = useRouter();
  return useMutation({
    mutationFn: async (userId: Id) => {
      await api.signIn(userId);
      queryClient.clear();
      const me = await api.me();
      queryClient.setQueryData(queryKeys.me(), me);
      return me;
    },
    onSuccess: (me) => {
      const first = me.teams[0];
      if (first) router.push(`/teams/${encodeURIComponent(first.id)}`);
    },
  });
}

export function useSignOut() {
  const queryClient = useQueryClient();
  const router = useRouter();
  return useMutation({
    mutationFn: api.signOut,
    onSettled: () => {
      queryClient.clear();
      router.push("/");
    },
  });
}
