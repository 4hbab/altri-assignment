"use client";

import Link from "next/link";

import { IssuesSection } from "@/features/issues/issues-section";
import { useActiveMeeting } from "@/features/meeting/use-meeting";
import { ConnectionStatus } from "@/features/realtime/connection-status";
import { RocksSection } from "@/features/rocks/rocks-section";
import { ScorecardSection } from "@/features/scorecard/scorecard-section";
import { TodosSection } from "@/features/todos/todos-section";

import { useTeamContext } from "./team-context";

/** `/teams/[teamId]`: Scorecard, Issues, To-Dos and Rocks, plus the way into the meeting. */
export function TeamPage() {
  const { teamId, team } = useTeamContext();
  const meeting = useActiveMeeting(teamId);
  const live = meeting.data?.status === "active";

  return (
    <main className="mx-auto flex max-w-7xl flex-col gap-6 px-4 py-6 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold tracking-widest text-muted-foreground uppercase">Team</p>
          <h1 className="text-2xl font-semibold tracking-tight">{team.name}</h1>
        </div>
        <div className="flex items-center gap-3">
          <ConnectionStatus />
          {live && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700">
              <span aria-hidden="true" className="size-2 animate-pulse rounded-full bg-rose-500" />
              Meeting in progress
            </span>
          )}
          <Link
            href={`/teams/${encodeURIComponent(teamId)}/meeting`}
            className="inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground shadow-xs hover:bg-primary/90 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            Meeting
          </Link>
        </div>
      </div>

      <ScorecardSection />
      <div className="grid gap-6 lg:grid-cols-2">
        <IssuesSection />
        <TodosSection />
      </div>
      <RocksSection />
    </main>
  );
}
