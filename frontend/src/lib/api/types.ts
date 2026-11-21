/**
 * Wire types for the REST and WebSocket API, mirroring docs/contracts.md section 4 exactly.
 *
 * Conventions (contracts section 1): ids are opaque strings, timestamps (`Instant`) are ISO 8601
 * UTC with a `Z` suffix, and dates (`PlainDate`) are `YYYY-MM-DD` in company time. Every status,
 * rate, order and average here is computed by the server; the UI renders it as-is.
 */

export type Id = string;
/** ISO 8601 UTC instant, e.g. "2026-11-11T15:00:00Z" ("…00.123Z" for server_now). */
export type Instant = string;
/** Company-time calendar date, "YYYY-MM-DD". Never parse with `new Date(…)`. */
export type PlainDate = string;

export type Role = "admin" | "team_member" | "observer";

export interface UserRef {
  id: Id;
  name: string;
}

export interface UserSummary extends UserRef {
  role: Role;
}

export interface TeamRef {
  id: Id;
  name: string;
}

export interface Me extends UserSummary {
  teams: TeamRef[];
}

export interface TeamDetail extends TeamRef {
  members: UserSummary[];
  owner_candidates: UserRef[];
}

// ------------------------------------------------------------------ Scorecard

export type Status = "on_track" | "off_track" | "pending";
export type GoalType = "at_least" | "at_most" | "between" | "exactly";

export interface Goal {
  type: GoalType;
  value?: number;
  min?: number;
  max?: number;
}

export interface Cell {
  measurable_id: Id;
  week_start: PlainDate;
  value: number | null;
  status: Status;
}

export interface Measurable {
  id: Id;
  name: string;
  unit: string;
  owner: UserRef;
  goal: Goal;
  /** 13 cells, in the same order as `Scorecard.weeks`. */
  cells: Cell[];
}

export interface Scorecard {
  weeks: PlainDate[];
  current_week: PlainDate;
  last_closed_week: PlainDate;
  measurables: Measurable[];
}

// --------------------------------------------------------------------- Issues

export interface IssueSource {
  measurable_id: Id;
  measurable_name: string;
  week_start: PlainDate;
}

export interface Issue {
  id: Id;
  team_id: Id;
  title: string;
  owner: UserRef;
  priority: number | null;
  created_at: Instant;
  solved_at: Instant | null;
  resolution_note: string | null;
  source: IssueSource | null;
}

export type IssueListStatus = "unsolved" | "solved";

// --------------------------------------------------------------------- To-Dos

export interface Todo {
  id: Id;
  team_id: Id;
  title: string;
  owner: UserRef;
  due_date: PlainDate;
  done_at: Instant | null;
  created_at: Instant;
  overdue: boolean;
  source_issue: { id: Id; title: string } | null;
}

export interface Completion {
  due: number;
  done: number;
  rate_percent: number;
  meets_target: boolean;
}

export interface TodoList {
  todos: Todo[];
  last_closed_week: PlainDate;
  completion: Completion | null;
}

// ---------------------------------------------------------------------- Rocks

export type RockStatus = "on_track" | "off_track" | "complete";

export interface Milestone {
  id: Id;
  title: string;
  due_date: PlainDate;
  done: boolean;
}

export interface Rock {
  id: Id;
  title: string;
  owner: UserRef;
  quarter: string;
  status: RockStatus;
  progress_percent: number;
  milestones: Milestone[];
}

// ------------------------------------------------------------------- Meetings

export type Section = "scorecard" | "ids" | "conclude";

export interface AgendaItem {
  section: Section;
  title: string;
  minutes: number;
}

export interface MeetingState {
  id: Id;
  team_id: Id;
  status: "active" | "ended";
  facilitator: UserRef;
  started_at: Instant;
  ended_at: Instant | null;
  section: Section;
  section_started_at: Instant;
  section_limit_seconds: number;
  section_elapsed_seconds: number;
  over_time: boolean;
  server_now: Instant;
  agenda: AgendaItem[];
  attendees: UserSummary[];
  ratings: { user_id: Id; rating: number }[];
  /** One decimal, computed by the server (RULE-7). */
  average_rating: number | null;
  scorecard_week: PlainDate;
  issues_solved: Issue[];
  todos_created: Todo[];
}

export interface Summary {
  meeting_id: Id;
  team_id: Id;
  started_at: Instant;
  ended_at: Instant;
  scorecard_week: PlainDate;
  measurable_status: Record<Id, Status>;
  issues_solved: Id[];
  todos_created: Id[];
  attendee_ids: Id[];
  rating: number | null;
  measurables: { id: Id; name: string; status: Status }[];
  issues: { id: Id; title: string }[];
  todos: { id: Id; title: string; owner: UserRef }[];
  attendees: UserRef[];
}

// ------------------------------------------------------------------ Real time

export type InvalidatableResource = "scorecard" | "issues" | "todos" | "rocks";

export type ServerMessage =
  | { type: "hello"; server_now: Instant; meeting: MeetingState | null }
  | { type: "meeting"; meeting: MeetingState }
  | { type: "invalidate"; resources: InvalidatableResource[] }
  | { type: "time_sync"; server_now: Instant }
  | { type: "pong" }
  | { type: "error"; code: string };

// --------------------------------------------------------------------- Errors

export interface FieldError {
  field: string;
  message: string;
}

export interface ErrorEnvelope {
  error: { code: string; message: string; details: unknown };
}
