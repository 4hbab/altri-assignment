"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";

import { ErrorAlert } from "@/components/common/error-alert";
import { Button } from "@/components/ui/button";
import { IssuesSection } from "@/features/issues/issues-section";
import { ConnectionStatus } from "@/features/realtime/connection-status";
import { usePendingValue } from "@/hooks/use-pending-value";
import { ScorecardSection } from "@/features/scorecard/scorecard-section";
import { canRate, canStartMeeting, isAttendee, isFacilitator } from "@/features/team/permissions";
import { useTeamContext } from "@/features/team/team-context";
import { TodosSection } from "@/features/todos/todos-section";
import { errorMessage } from "@/lib/api/client";
import type { MeetingState } from "@/lib/api/types";

import { Agenda } from "./agenda";
import { Attendees } from "./attendees";
import { ConcludePanel } from "./conclude-panel";
import { MeetingSummary } from "./meeting-summary";
import { SectionTimer } from "./section-timer";
import { useActiveMeeting, useMeetingActions } from "./use-meeting";

/** `/teams/[teamId]/meeting`: the live Level 10 Meeting (MT-1..10). The server owns its state. */
export function MeetingPage() {
  const { teamId, team } = useTeamContext();
  const meeting = useActiveMeeting(teamId);
  const actions = useMeetingActions(teamId);
  const failed = [actions.start, actions.join, actions.advance, actions.rate, actions.end].filter((m) => m.isError);
  const actionError = failed[0];

  // A refusal is about the state it was made in. Once the meeting moves on (another section, it
  // ends, or a new one starts), the banner would describe the past, so it is cleared.
  const phase = meeting.data ? `${meeting.data.id}:${meeting.data.status}:${meeting.data.section}` : "none";
  const shownPhase = useRef(phase);
  useEffect(() => {
    if (shownPhase.current === phase) return;
    shownPhase.current = phase;
    for (const mutation of failed) mutation.reset();
  });

  return (
    <main className="mx-auto flex max-w-7xl flex-col gap-5 px-4 py-6 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <nav aria-label="Breadcrumb" className="text-sm text-muted-foreground">
            <Link href={`/teams/${encodeURIComponent(teamId)}`} className="hover:text-foreground hover:underline">
              {team.name}
            </Link>
            <span aria-hidden="true"> / </span>
            <span>Meeting</span>
          </nav>
          <h1 className="text-2xl font-semibold tracking-tight">Level 10 Meeting</h1>
        </div>
        <ConnectionStatus />
      </div>

      {actionError && (
        <ErrorAlert message={errorMessage(actionError.error)} onDismiss={() => actionError.reset()} />
      )}

      {meeting.isPending && <p className="text-sm text-muted-foreground">Loading the meeting…</p>}
      {meeting.isError && <ErrorAlert message={errorMessage(meeting.error)} />}
      {meeting.isSuccess &&
        (meeting.data === null ? (
          <NoMeeting actions={actions} />
        ) : meeting.data.status === "ended" ? (
          <MeetingSummary teamId={teamId} meetingId={meeting.data.id} />
        ) : (
          <LiveMeeting meeting={meeting.data} actions={actions} />
        ))}
    </main>
  );
}

type MeetingActions = ReturnType<typeof useMeetingActions>;

function NoMeeting({ actions: { start } }: { actions: MeetingActions }) {
  const { me } = useTeamContext();
  return (
    <div className="flex flex-col items-start gap-4 rounded-xl border bg-card p-8 shadow-sm">
      <div>
        <h2 className="text-lg font-semibold">No meeting in progress</h2>
        <p className="mt-1 max-w-prose text-sm text-muted-foreground">
          The Level 10 Meeting runs Scorecard (5 min), IDS (60 min) and Conclude (10 min). Whoever starts it
          facilitates: only they can move to the next section or end it.
        </p>
      </div>
      {canStartMeeting(me.role) ? (
        <Button size="lg" data-testid="start-meeting" disabled={start.isPending} onClick={() => start.mutate()}>
          Start meeting
        </Button>
      ) : (
        <p className="text-sm font-medium">Waiting for a Team Member or Admin to start the meeting.</p>
      )}
    </div>
  );
}

function LiveMeeting({ meeting, actions }: { meeting: MeetingState; actions: MeetingActions }) {
  const { me } = useTeamContext();
  const { join, advance, rate, end } = actions;
  const facilitator = isFacilitator(meeting, me);
  const attending = isAttendee(meeting, me);
  const current = meeting.agenda.find((a) => a.section === meeting.section);
  const myRating = usePendingValue(meeting.ratings.find((r) => r.user_id === me.id)?.rating ?? null);
  const busy = advance.isPending || end.isPending;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-4 rounded-xl border bg-card p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-stretch gap-4">
          <div className="flex min-w-56 flex-1 flex-col justify-center gap-1">
            <p className="text-xs font-semibold tracking-widest text-muted-foreground uppercase">Now</p>
            <h2 className="text-3xl font-bold tracking-tight">{current?.title ?? meeting.section}</h2>
            <p className="text-sm text-muted-foreground">Facilitated by {meeting.facilitator.name}</p>
          </div>
          <SectionTimer meeting={meeting} />
          <div className="flex min-w-48 flex-col justify-center gap-2">
            {facilitator ? (
              <>
                {meeting.section !== "conclude" && (
                  <Button
                    size="lg"
                    data-testid="advance-section"
                    disabled={busy}
                    onClick={() => advance.mutate({ meetingId: meeting.id, from: meeting.section })}
                  >
                    Next section
                    <span aria-hidden="true">→</span>
                  </Button>
                )}
                <Button
                  size="lg"
                  variant={meeting.section === "conclude" ? "default" : "outline"}
                  data-testid="end-meeting"
                  disabled={busy}
                  onClick={() => end.mutate(meeting.id)}
                >
                  End meeting
                </Button>
              </>
            ) : attending ? (
              <p className="text-sm text-muted-foreground">You&apos;re in. {meeting.facilitator.name} moves the agenda.</p>
            ) : (
              <Button size="lg" data-testid="join-meeting" disabled={join.isPending} onClick={() => join.mutate(meeting.id)}>
                Join meeting
              </Button>
            )}
          </div>
        </div>
        <Agenda meeting={meeting} />
        <Attendees meeting={meeting} meId={me.id} />
      </div>

      {meeting.section === "scorecard" && <ScorecardSection highlightWeek={meeting.scorecard_week} />}
      {meeting.section === "ids" && (
        <div className="grid gap-6 lg:grid-cols-2">
          <IssuesSection />
          <TodosSection />
        </div>
      )}
      {meeting.section === "conclude" && (
        <ConcludePanel
          meeting={meeting}
          canRate={canRate(meeting, me)}
          myRating={myRating.shown}
          ratingPending={myRating.isPending}
          onRate={(rating) => {
            myRating.begin(rating);
            rate.mutateAsync({ meetingId: meeting.id, rating }).catch(() => undefined).finally(myRating.settle);
          }}
        />
      )}
    </div>
  );
}
