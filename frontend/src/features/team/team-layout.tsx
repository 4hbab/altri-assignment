"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, type ReactNode } from "react";

import { ErrorAlert } from "@/components/common/error-alert";
import { useMe } from "@/features/auth/use-session";
import { IssueHighlightProvider } from "@/features/issues/issue-highlight";
import { TeamRealtimeProvider } from "@/features/realtime/realtime-provider";
import { errorMessage, isNotFound, isUnauthenticated } from "@/lib/api/client";

import { AppHeader } from "./app-header";
import { canWrite } from "./permissions";
import { TeamContext, type TeamContextValue } from "./team-context";
import { TeamNotFound } from "./team-not-found";
import { useTeamDetail } from "./use-team";

/**
 * Gate for every `/teams/[teamId]/*` page: resolves the signed-in user and the team on the
 * server first. A 404 (other team or unknown id) renders "Team not found" and nothing else; only
 * after the team resolves are the real-time channel and the page mounted.
 */
export function TeamLayout({ teamId, children }: { teamId: string; children: ReactNode }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const me = useMe();
  const team = useTeamDetail(teamId, me.isSuccess);

  const unauthenticated = isUnauthenticated(me.error) || isUnauthenticated(team.error);
  const redirected = useRef(false);
  useEffect(() => {
    if (!unauthenticated || redirected.current) return;
    // The session is gone: drop every cached team resource before leaving, so nothing from it
    // outlives the session in this tab. Once per mount, so the refetch after clear() cannot loop.
    redirected.current = true;
    queryClient.clear();
    router.replace("/");
  }, [unauthenticated, router, queryClient]);

  const value = useMemo<TeamContextValue | null>(
    () =>
      me.data && team.data ? { teamId, team: team.data, me: me.data, canWrite: canWrite(me.data.role) } : null,
    [me.data, team.data, teamId],
  );

  let body: ReactNode;
  if (unauthenticated) {
    body = <PageMessage text="Redirecting to sign in…" />;
  } else if (me.isError) {
    body = <PageError message={errorMessage(me.error)} />;
  } else if (team.isError) {
    body = isNotFound(team.error) ? (
      <TeamNotFound firstTeamId={me.data?.teams[0]?.id} />
    ) : (
      <PageError message={errorMessage(team.error)} />
    );
  } else if (!value) {
    body = <PageMessage text="Loading…" />;
  } else {
    body = (
      <TeamContext.Provider key={teamId} value={value}>
        <TeamRealtimeProvider teamId={teamId}>
          <IssueHighlightProvider>{children}</IssueHighlightProvider>
        </TeamRealtimeProvider>
      </TeamContext.Provider>
    );
  }

  return (
    <div className="min-h-screen bg-muted/30">
      {me.data && <AppHeader me={me.data} teamId={teamId} />}
      {body}
      <footer className="mx-auto max-w-7xl px-4 pb-8 text-xs text-muted-foreground sm:px-6">
        Dates and times are in the company&apos;s time zone, Central Time (America/Chicago).
      </footer>
    </div>
  );
}

function PageMessage({ text }: { text: string }) {
  return <p className="mx-auto max-w-7xl px-4 py-10 text-sm text-muted-foreground sm:px-6">{text}</p>;
}

function PageError({ message }: { message: string }) {
  return (
    <div className="mx-auto max-w-7xl px-4 py-10 sm:px-6">
      <ErrorAlert message={message} />
    </div>
  );
}
