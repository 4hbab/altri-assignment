"use client";

import Link from "next/link";

import { ErrorAlert } from "@/components/common/error-alert";
import { SectionCard } from "@/components/common/section-card";
import { StatusBadge } from "@/components/common/status";
import { errorMessage } from "@/lib/api/client";
import { instantDateTimeLabel, ratingLabel, weekLabel } from "@/lib/format";

import { useMeetingSummary } from "./use-meeting";

/** The end-of-meeting summary (MT-9), exactly as the server's Summary reports it. */
export function MeetingSummary({ teamId, meetingId }: { teamId: string; meetingId: string }) {
  const summary = useMeetingSummary(teamId, meetingId);
  const backLink = (
    <Link
      href={`/teams/${encodeURIComponent(teamId)}`}
      className="inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground shadow-xs hover:bg-primary/90 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      Back to team
    </Link>
  );

  if (summary.isPending) return <p className="text-sm text-muted-foreground">Loading the summary…</p>;
  if (summary.isError) return <ErrorAlert message={errorMessage(summary.error)} />;
  const s = summary.data;

  return (
    <div data-testid="meeting-summary" className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4 rounded-xl border bg-card p-5 shadow-sm">
        <div>
          <p className="text-xs font-semibold tracking-widest text-muted-foreground uppercase">Meeting ended</p>
          <h2 className="text-xl font-semibold tracking-tight">Summary</h2>
          <p className="text-sm text-muted-foreground">
            {instantDateTimeLabel(s.started_at)} to {instantDateTimeLabel(s.ended_at)}
          </p>
        </div>
        <div className="text-right">
          <p className="text-xs text-muted-foreground">Rating</p>
          <p data-testid="summary-rating" className="text-3xl font-bold tabular-nums">
            {s.rating === null ? "No ratings" : ratingLabel(s.rating)}
          </p>
        </div>
        {backLink}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <SectionCard
          title="Scorecard"
          description={<span data-testid="summary-scorecard-week">Week of {weekLabel(s.scorecard_week)}</span>}
        >
          <ul className="divide-y rounded-lg border">
            {s.measurables.map((m) => (
              <li
                key={m.id}
                data-testid={`summary-measurable-${m.id}`}
                data-status={m.status}
                className="flex items-center justify-between gap-3 px-3 py-2 text-sm"
              >
                <span>{m.name}</span>
                <StatusBadge status={m.status} />
              </li>
            ))}
          </ul>
        </SectionCard>

        <div className="flex flex-col gap-6">
          <SectionCard title="Issues solved">
            {s.issues.length === 0 ? (
              <p className="text-sm text-muted-foreground">None.</p>
            ) : (
              <ul className="divide-y rounded-lg border">
                {s.issues.map((i) => (
                  <li key={i.id} data-testid={`summary-issue-${i.id}`} className="px-3 py-2 text-sm">
                    {i.title}
                  </li>
                ))}
              </ul>
            )}
          </SectionCard>
          <SectionCard title="To-Dos created">
            {s.todos.length === 0 ? (
              <p className="text-sm text-muted-foreground">None.</p>
            ) : (
              <ul className="divide-y rounded-lg border">
                {s.todos.map((t) => (
                  <li key={t.id} data-testid="summary-todo" className="flex justify-between gap-3 px-3 py-2 text-sm">
                    <span>{t.title}</span>
                    <span className="text-muted-foreground">{t.owner.name}</span>
                  </li>
                ))}
              </ul>
            )}
          </SectionCard>
          <SectionCard title="Attendees">
            <ul className="flex flex-wrap gap-2">
              {s.attendees.map((a) => (
                <li
                  key={a.id}
                  data-testid={`summary-attendee-${a.id}`}
                  className="rounded-full border bg-background px-2.5 py-1 text-sm"
                >
                  {a.name}
                </li>
              ))}
            </ul>
          </SectionCard>
        </div>
      </div>
    </div>
  );
}
