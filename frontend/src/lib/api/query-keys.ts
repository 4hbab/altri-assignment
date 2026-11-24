/**
 * The single query-key factory. Every team resource lives under `["team", teamId, …]`, so a
 * real-time `invalidate` for a resource maps to exactly one key prefix.
 */
import type { Id, InvalidatableResource, IssueListStatus } from "./types";

export const queryKeys = {
  users: () => ["users"] as const,
  me: () => ["me"] as const,
  agenda: () => ["agenda"] as const,
  teamDetail: (t: Id) => ["team", t, "detail"] as const,
  resource: (t: Id, resource: InvalidatableResource) => ["team", t, resource] as const,
  scorecard: (t: Id) => ["team", t, "scorecard"] as const,
  issues: (t: Id, status: IssueListStatus) => ["team", t, "issues", status] as const,
  todos: (t: Id) => ["team", t, "todos"] as const,
  rocks: (t: Id) => ["team", t, "rocks"] as const,
  activeMeeting: (t: Id) => ["team", t, "meeting", "active"] as const,
  summary: (t: Id, mt: Id) => ["team", t, "meeting", mt, "summary"] as const,
  lastSummary: (t: Id) => ["team", t, "meeting", "last-summary"] as const,
};

export const INVALIDATABLE: readonly InvalidatableResource[] = ["scorecard", "issues", "todos", "rocks"];
