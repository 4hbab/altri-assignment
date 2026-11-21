/** Shared MeetingState builder for the realtime unit tests (not a test file itself). */
import type { MeetingState } from "@/lib/api/types";

export const T = (seconds: number): string => new Date(Date.UTC(2026, 10, 11, 15, 0, seconds)).toISOString();

export function meetingState(overrides: Partial<MeetingState> & Pick<MeetingState, "id" | "server_now">): MeetingState {
  return {
    team_id: "team_lead",
    status: "active",
    facilitator: { id: "u3", name: "Casey Cho" },
    started_at: T(0),
    ended_at: null,
    section: "scorecard",
    section_started_at: T(0),
    section_limit_seconds: 300,
    section_elapsed_seconds: 0,
    over_time: false,
    agenda: [],
    attendees: [],
    ratings: [],
    average_rating: null,
    scorecard_week: "2026-11-02",
    issues_solved: [],
    todos_created: [],
    ...overrides,
  };
}
