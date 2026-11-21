"use client";

import { createContext, useContext } from "react";

import type { Me, TeamDetail } from "@/lib/api/types";

export interface TeamContextValue {
  teamId: string;
  team: TeamDetail;
  me: Me;
  /** Whether write controls are rendered for this user (see permissions.ts). */
  canWrite: boolean;
}

export const TeamContext = createContext<TeamContextValue | null>(null);

/** The resolved team and signed-in user. Only rendered after the server confirmed access. */
export function useTeamContext(): TeamContextValue {
  const value = useContext(TeamContext);
  if (!value) throw new Error("useTeamContext must be used inside the team layout");
  return value;
}
