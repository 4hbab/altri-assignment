"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { ErrorAlert } from "@/components/common/error-alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { IssuesSection } from "@/features/issues/issues-section";
import { ConnectionStatus } from "@/features/realtime/connection-status";
import { usePendingValue } from "@/hooks/use-pending-value";
import { ScorecardSection } from "@/features/scorecard/scorecard-section";
import { canRate, canStartMeeting, isAttendee, isFacilitator } from "@/features/team/permissions";
import { useTeamContext } from "@/features/team/team-context";
import { TodosSection } from "@/features/todos/todos-section";
import { errorMessage } from "@/lib/api/client";
import type { MeetingState } from "@/lib/api/types";
import { instantDateTimeLabel, ratingLabel } from "@/lib/format";

import { Agenda } from "./agenda";
import { Attendees } from "./attendees";
import { ConcludePanel } from "./conclude-panel";
import { MeetingSummary } from "./meeting-summary";
import { SectionTimer } from "./section-timer";
import { useActiveMeeting, useAgenda, useLastSummary, useMeetingActions } from "./use-meeting";

/** `/teams/[teamId]/meeting`: the live Level 10 Meeting (MT-1..10). The server owns its state. */
export function MeetingPage() {
  const { teamId, team } = useTeamContext();
  const meeting = useActiveMeeting(teamId);
  const actions = useMeetingActions(teamId);
  const { start, join, advance, rate, end } = actions;
  const failed = [start, join, advance, rate, end].filter((m) => m.isError);
  const actionError = failed[0];

  // A refusal is about the state it was made in. Once the meeting moves on (another section, it
  // ends, or a new one starts), the banner would describe the past, so it is cleared.
  const phase = meeting.data ? `${meeting.data.id}:${meeting.data.status}:${meeting.data.section}` : "none";
  const shownPhase = useRef(phase);
  useEffect(() => {
    if (shownPhase.current === phase) return;
    shownPhase.current = phase;
    for (const mutation of [start, join, advance, rate, end]) if (mutation.isError) mutation.reset();
  }, [phase, start, join, advance, rate, end]);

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
          <NoMeeting teamId={teamId} actions={actions} />
        ) : meeting.data.status === "ended" ? (
          <MeetingSummary teamId={teamId} meetingId={meeting.data.id} />
        ) : (
          <LiveMeeting meeting={meeting.data} actions={actions} />
        ))}
    </main>
  );
}

type MeetingActions = ReturnType<typeof useMeetingActions>;

function NoMeeting({ teamId, actions: { start } }: { teamId: string; actions: MeetingActions }) {
  const { me } = useTeamContext();
  return (
    <div className="flex flex-col gap-5">
      <StartMeetingCard canStart={canStartMeeting(me.role)} starting={start.isPending} onStart={() => start.mutate()} />
      <LastMeeting teamId={teamId} />
    </div>
  );
}

function StartMeetingCard({ canStart, starting, onStart }: { canStart: boolean; starting: boolean; onStart: () => void }) {
  const agenda = useAgenda();
  const sections = agenda.data
    ?.map((a, i, all) => `${i > 0 && i === all.length - 1 ? "and " : ""}${a.title} (${a.minutes} min)`)
    .join(agenda.data.length > 2 ? ", " : " ");
  return (
    <div className="flex flex-col items-start gap-4 rounded-xl border bg-card p-8 shadow-sm">
      <div>
        <h2 className="text-lg font-semibold">No meeting in progress</h2>
        <p className="mt-1 max-w-prose text-sm text-muted-foreground">
          The Level 10 Meeting runs {sections ?? "its agenda"}. Whoever starts it
          facilitates: only they can move to the next section or end it.
        </p>
      </div>
      {canStart ? (
        <Button size="lg" data-testid="start-meeting" disabled={starting} onClick={onStart}>
          Start meeting
        </Button>
      ) : (
        <p className="text-sm font-medium">Waiting for a Team Member or Admin to start the meeting.</p>
      )}
    </div>
  );
}

/**
 * The most recently ended meeting (MT-9), collapsed to one line until opened, so its summary is
 * still there after a refresh or for someone who arrives after the end.
 */
function LastMeeting({ teamId }: { teamId: string }) {
  const last = useLastSummary(teamId);
  const [open, setOpen] = useState(false);
  if (last.isError) return <ErrorAlert message={errorMessage(last.error)} />;
  if (!last.data) return null;
  const s = last.data;
  return (
    <section aria-labelledby="last-meeting-heading" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-card px-5 py-4 shadow-sm">
        <div>
          <h2 id="last-meeting-heading" className="text-sm font-semibold">
            Last meeting
          </h2>
          <p className="text-sm text-muted-foreground">
            Ended {instantDateTimeLabel(s.ended_at)} · Rating {s.rating === null ? "none" : ratingLabel(s.rating)}
          </p>
        </div>
        <Button
          variant="outline"
          data-testid="toggle-last-summary"
          aria-expanded={open}
          aria-controls="last-meeting-summary"
          onClick={() => setOpen(!open)}
        >
          {open ? "Hide summary" : "View summary"}
        </Button>
      </div>
      <div id="last-meeting-summary">{open && <MeetingSummary teamId={teamId} meetingId={s.meeting_id} />}</div>
    </section>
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
  const [confirmingEnd, setConfirmingEnd] = useState(false);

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
                  onClick={() => setConfirmingEnd(true)}
                >
                  End meeting
                </Button>
                <EndMeetingDialog
                  open={confirmingEnd}
                  section={current?.title ?? meeting.section}
                  onCancel={() => setConfirmingEnd(false)}
                  onConfirm={() => {
                    setConfirmingEnd(false);
                    end.mutate(meeting.id);
                  }}
                />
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

/** Ending is final (MT-4), and the button sits next to "Next section": confirm it first. */
function EndMeetingDialog({
  open,
  section,
  onCancel,
  onConfirm,
}: {
  open: boolean;
  section: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onCancel()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>End the meeting?</DialogTitle>
          <DialogDescription>
            You are in {section}. Everyone moves to the summary and the meeting can&apos;t be reopened.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={onCancel}>
            Keep going
          </Button>
          <Button data-testid="confirm-end-meeting" onClick={onConfirm}>
            End meeting
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
