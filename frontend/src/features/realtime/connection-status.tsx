"use client";

import { cn } from "@/lib/utils";

import { useTeamRealtime, type ConnectionState } from "./realtime-provider";

const LABELS: Record<ConnectionState, string> = {
  connected: "Live",
  reconnecting: "Reconnecting…",
  disconnected: "Offline",
};

const DOT: Record<ConnectionState, string> = {
  connected: "bg-emerald-500",
  reconnecting: "bg-amber-500 animate-pulse",
  disconnected: "bg-slate-400",
};

/** Real-time indicator (testid `connection-status`, `data-state`), shown on the team and meeting pages. */
export function ConnectionStatus({ className }: { className?: string }) {
  const { state, neverConnected } = useTeamRealtime();
  const label = state === "disconnected" && neverConnected ? "Connecting…" : LABELS[state];
  return (
    <span
      data-testid="connection-status"
      data-state={state}
      role="status"
      aria-live="polite"
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border bg-background px-2.5 py-1 text-xs font-medium text-muted-foreground",
        className,
      )}
    >
      <span aria-hidden="true" className={cn("size-2 rounded-full", DOT[state])} />
      {label}
    </span>
  );
}
