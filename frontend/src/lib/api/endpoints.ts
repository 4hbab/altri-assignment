/**
 * One typed function per route in docs/contracts.md section 4. Components never call fetch
 * directly; hooks in `src/features/*` wrap these with TanStack Query.
 */
import { apiPath as p, apiRequest } from "./client";
import type { AgendaItem, Cell, Id, Issue, IssueListStatus, Me, MeetingState, PlainDate, Rock, Scorecard, Section, Summary, TeamDetail, TeamRef, Todo, TodoList, UserSummary } from "./types";

const get = async <T>(path: string): Promise<T> => (await apiRequest<T>("GET", path)).data;

export const api = {
  // Session and identity
  users: () => get<UserSummary[]>("/api/users"),
  signIn: async (userId: Id) => (await apiRequest<UserSummary>("POST", "/api/session", { user_id: userId })).data,
  signOut: async () => {
    await apiRequest<void>("DELETE", "/api/session");
  },
  me: () => get<Me>("/api/me"),
  teams: () => get<TeamRef[]>("/api/teams"),
  team: (t: Id) => get<TeamDetail>(p`/api/teams/${t}`),

  // Scorecard
  scorecard: (t: Id) => get<Scorecard>(p`/api/teams/${t}/scorecard`),
  /** `expected` (optional): the score the user was looking at; a different stored score is a 409 (INT-21). */
  putScore: async (t: Id, m: Id, week: PlainDate, body: { value: number | null; expected?: number | null }) =>
    (await apiRequest<Cell>("PUT", p`/api/teams/${t}/measurables/${m}/scores/${week}`, body)).data,
  /** 201 = a new Issue was created, 200 = the existing unsolved Issue was returned. */
  makeIssue: async (t: Id, m: Id, week: PlainDate) => {
    const res = await apiRequest<Issue>("POST", p`/api/teams/${t}/measurables/${m}/scores/${week}/issue`);
    return { issue: res.data, created: res.status === 201 };
  },

  // Issues
  issues: (t: Id, status: IssueListStatus) => get<Issue[]>(p`/api/teams/${t}/issues?status=` + status),
  createIssue: async (t: Id, title: string, priority: number | null) =>
    (await apiRequest<Issue>("POST", p`/api/teams/${t}/issues`, { title, priority })).data,
  /** `expected`: the priority the user was looking at; a different stored priority is a 409 (INT-21). */
  setPriority: async (t: Id, i: Id, priority: number | null, expected: number | null) =>
    (await apiRequest<Issue>("PATCH", p`/api/teams/${t}/issues/${i}`, { priority, expected_priority: expected })).data,
  solveIssue: async (t: Id, i: Id, note: string) =>
    (await apiRequest<Issue>("POST", p`/api/teams/${t}/issues/${i}/solve`, { note })).data,
  addTodo: async (t: Id, i: Id, title: string, ownerId: Id) =>
    (await apiRequest<Todo>("POST", p`/api/teams/${t}/issues/${i}/todos`, { title, owner_id: ownerId })).data,

  // To-Dos
  todos: (t: Id) => get<TodoList>(p`/api/teams/${t}/todos`),
  setTodoDone: async (t: Id, id: Id, done: boolean) =>
    (await apiRequest<Todo>("PATCH", p`/api/teams/${t}/todos/${id}`, { done })).data,

  // Rocks
  rocks: (t: Id) => get<Rock[]>(p`/api/teams/${t}/rocks`),

  // Meetings
  agenda: () => get<AgendaItem[]>("/api/agenda"),
  activeMeeting: async (t: Id) => (await get<{ meeting: MeetingState | null }>(p`/api/teams/${t}/meetings/active`)).meeting,
  meeting: (t: Id, mt: Id) => get<MeetingState>(p`/api/teams/${t}/meetings/${mt}`),
  startMeeting: async (t: Id) => (await apiRequest<MeetingState>("POST", p`/api/teams/${t}/meetings`)).data,
  joinMeeting: async (t: Id, mt: Id) =>
    (await apiRequest<MeetingState>("POST", p`/api/teams/${t}/meetings/${mt}/join`)).data,
  advanceMeeting: async (t: Id, mt: Id, fromSection: Section) =>
    (await apiRequest<MeetingState>("POST", p`/api/teams/${t}/meetings/${mt}/advance`, { from_section: fromSection }))
      .data,
  rateMeeting: async (t: Id, mt: Id, rating: number) =>
    (await apiRequest<MeetingState>("PUT", p`/api/teams/${t}/meetings/${mt}/rating`, { rating })).data,
  endMeeting: async (t: Id, mt: Id) => (await apiRequest<Summary>("POST", p`/api/teams/${t}/meetings/${mt}/end`)).data,
  summary: (t: Id, mt: Id) => get<Summary>(p`/api/teams/${t}/meetings/${mt}/summary`),
  lastSummary: async (t: Id) =>
    (await get<{ summary: Summary | null }>(p`/api/teams/${t}/meetings/last-summary`)).summary,
};
