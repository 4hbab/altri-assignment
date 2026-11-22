"use client";

import { useEffect, useState } from "react";

import { useTeamRealtime } from "@/features/realtime/realtime-provider";
import type { MeetingState } from "@/lib/api/types";
import { formatMinutesSeconds, formatSectionTimer, sectionElapsedMs, sectionElapsedSeconds } from "@/lib/timer";
import { cn } from "@/lib/utils";

/** Re-render interval: at least 4 times a second (contracts.md section 5), so browsers agree within 1 s. */
const TICK_MS = 200;

/**
 * The big section timer (MT-5). Elapsed time is derived from the server's `section_started_at`
 * and the server clock offset, never from a client-side stopwatch, so every attendee sees the
 * same value. Over time it shows "+mm:ss" and `data-over-time="true"`; it never advances.
 * Before the server clock offset is known it shows "--:--" with no `data-elapsed-ms`.
 */
export function SectionTimer({ meeting }: { meeting: MeetingState }) {
  const { sync } = useTeamRealtime();
  const [clientNow, setClientNow] = useState(() => Date.now());

  useEffect(() => {
    const id = setInterval(() => setClientNow(Date.now()), TICK_MS);
    return () => clearInterval(id);
  }, []);

  const offsetMs = sync.getOffsetMs();
  // Until the first server_now arrives the server clock is unknown: show a placeholder rather
  // than a value computed from the client's own clock.
  const elapsedMs = offsetMs === null ? null : sectionElapsedMs(meeting.section_started_at, offsetMs, clientNow);
  const limit = formatMinutesSeconds(meeting.section_limit_seconds);
  const { text, overTime } =
    offsetMs === null
      ? { text: "--:--", overTime: false }
      : formatSectionTimer(
          sectionElapsedSeconds(meeting.section_started_at, offsetMs, clientNow),
          meeting.section_limit_seconds,
        );
  const label =
    elapsedMs === null ? "Syncing the timer" : overTime ? `Over time by ${text.slice(1)}` : `Elapsed ${text} of ${limit}`;

  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-xl border px-6 py-3 text-center transition-colors",
        overTime ? "border-rose-300 bg-rose-600 text-white" : "bg-background",
      )}
    >
      <span className={cn("text-xs font-semibold tracking-widest uppercase", overTime ? "text-rose-100" : "text-muted-foreground")}>
        {overTime ? "Over time" : "Section time"}
      </span>
      <span
        data-testid="section-timer"
        data-elapsed-ms={elapsedMs ?? undefined}
        data-over-time={overTime ? "true" : "false"}
        role="timer"
        aria-label={label}
        className="font-mono text-5xl leading-tight font-bold tabular-nums sm:text-6xl"
      >
        {text}
      </span>
      <span className={cn("text-xs", overTime ? "text-rose-100" : "text-muted-foreground")}>Limit {limit}</span>
    </div>
  );
}
