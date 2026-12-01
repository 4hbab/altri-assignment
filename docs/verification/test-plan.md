# Test plan

These are the test cases that prove `docs/requirements.md`. Each case has a stable ID.
- **Name the test after its ID**, e.g. `def test_RT_07_completion_exactly_90_meets_target` or `test('E2E-03 …')`, so `grep` connects the docs to the code.
- A case is **done** only when its test exists, passes in `scripts/verify.sh`, and its row below has a ✅.
- End-to-end cases are in [`e2e-spec-list.md`](e2e-spec-list.md).

Status legend: ⬜ not written · 🟨 written, failing or partial · ✅ passing in verify.

## 1. Rule tests (RT): pure functions plus seed-backed checks. TEST-1.

The rule functions take `now` and `tz` as parameters, so most cases are plain unit tests with synthetic data. The seed-backed cases (S) use the seeded database and must agree with the oracle.

| ID | Rule | Case | Expected | St |
|---|---|---|---|---|
| RT-01 | Week math | `week_of(local date)` for Mon 00:00:00 and Sun 23:59:59 local | Both map to the same Monday | ✅ |
| RT-02 | Week math, DST | UTC instant → week: `2026-11-02T05:30Z` (Sun Nov 1 23:30 CST), `2026-10-26T04:59Z` (Sun Oct 25 23:59 CDT), `2026-10-26T05:00Z` (Mon Oct 26 00:00 CDT) | Week Oct 26; week Oct 19; week Oct 26. A fixed UTC-6 offset fails the third; a fixed UTC-5 offset fails the first. | ✅ |
| RT-03 | Week math | 13-week window at default now; at `2026-11-16T06:00Z` | Aug 17..Nov 9; Aug 24..Nov 16 | ✅ |
| RT-04 | RULE-1 | Each goal type on the boundary (`at_least` = value, `at_most` = value, `between` = min, `between` = max, `exactly` = value) | on_track | ✅ |
| RT-05 | RULE-1 | Each goal type just outside its goal | off_track | ✅ |
| RT-06 | RULE-1 | No score: closed week, current week; score in the current week | off_track, pending, evaluated | ✅ |
| RT-07 | RULE-2 | 9 of 10 done (exact ratio 0.9) | rate 90, meets_target **true** | ✅ |
| RT-08 | RULE-2 | 8 of 9 (88.9%), 2 of 3 (66.67), 1 of 8 (12.5), **26 of 29 (89.66%)** | 89 false; 67 false; 13 false; **90 false** (rounded percent says 90, the exact ratio is below 0.9) | ✅ |
| RT-09 | RULE-2 | Done Sunday 23:59:59 local vs Monday 00:00:00 local of the next week | Counted; not counted | ✅ |
| RT-10 | RULE-2 | Done *before* its due week (t10 pattern: done Oct 26, due Oct 27) | Counted | ✅ |
| RT-11 | RULE-2 | Week with zero due | `null` | ✅ |
| RT-12 | RULE-3 | Due yesterday / today / tomorrow, not done; due yesterday and done | Overdue / no / no / no | ✅ |
| RT-13 | RULE-3 | `now` = `2026-11-11T05:59Z` (local Nov 10): To-Do due Nov 10 | Not overdue (today is Nov 10) | ✅ |
| RT-14 | RULE-4 | Unfinished Milestone due yesterday / today | off_track / on_track | ✅ |
| RT-15 | RULE-4 | Seeded complete with a past-due unfinished Milestone; seeded off_track with no Milestones | complete; off_track | ✅ |
| RT-16 | RULE-5 | 1/3, 1/8, 0 Milestones (on track), 0 Milestones (complete) | 33, 13, 0, 100 | ✅ |
| RT-17 | RULE-6 | Mixed priorities including null and equal priorities with different ages | 5→1, oldest first, null last | ✅ |
| RT-18 | RULE-6 | Equal priority and equal `created_at` | id order (INT-7) | ✅ |
| RT-19 | RULE-7 | Ratings [8,9,8,8] / [8,9,7] / [] / attendees who didn't rate | 8.3 / 8.0 / null / excluded | ✅ |
| RT-20 | Rounding | Helper: 12.5→13, 8.25→8.3, 0.5→1, 2.5→3 (not banker's) | Half up | ✅ |
| RT-21 | RULE-1..7 (S) | Full rules report at default now == `tests/fixtures/expected_rules_report.default.json` | Exact match | ✅ |
| RT-22 | RULE-1..7 (S) | Rules report == oracle at every date in `scripts/verify.sh` `REPORT_DATES` | Exact match | ✅ |
| RT-23 | Meeting summary (S) | `scorecard_week`, issues solved, To-Dos created for mt1 and mt2 (INT-1, INT-3) | Oct 19, [i7], [t20]; Oct 26, [i6], [t30] | ✅ |

## 2. API tests (API): FastAPI against a seeded test database. TEST-2, AUTH-*, MT-*.

**The three cases the brief requires are API-01, API-02 and API-03.** Principals (seed):
- `admin` = u1 (member of Leadership only).
- `tm_lead` = u3.
- `tm_sales` = u6.
- `tm_ops` = u8.
- `obs_lead` = u5.
- `obs_sales` = u7.

| ID | Case | Expected | St |
|---|---|---|---|
| **API-01** | `tm_sales` reads Leadership: team page data, scorecard, issues, to-dos, rocks, and meeting summaries for mt1 | 404 for every endpoint (INT-8) | ✅ |
| **API-02** | `obs_lead` performs each write: score, create/priority/solve Issue, Make it an Issue, add To-Do, done/undo, start meeting, rate | 403 for every write; database unchanged | ✅ |
| **API-03** | 20 concurrent Make it an Issue requests on (m6, Nov 2) from 2 users | All return the **same** issue id; exactly 1 row exists | ✅ |
| API-04 | Make it an Issue on (m1, Nov 2) | Returns existing **i5**, 200 not 201 | ✅ |
| API-05 | Make it an Issue on (m4, Oct 26), whose linked i6 is solved | Creates a new Issue titled `Payroll runs, week of Oct 26` | ✅ |
| API-06 | Make it an Issue on an on-track / pending / future / other-team cell | 422 / 422 / 422 / 404 | ✅ |
| API-07 | Guessed sub-resource ids across teams: `tm_ops` PATCHes To-Do t12, solves i1, reads meeting mt1 | 404, unchanged | ✅ |
| API-08 | Admin u1 (non-member) reads and writes Sales | Allowed | ✅ |
| API-08b | Admin u1 creates an Issue in Sales and uses Make it an Issue on (m6, Nov 2) (INT-6) | 201, owner u1 | ✅ |
| API-09 | Team switcher endpoint: u2 → [lead, sales]; u1 → all 3; u5 → [lead] | Exact lists | ✅ |
| API-10 | Unauthenticated request to every endpoint except the sign-in surface (`GET` user list for the switcher, session create) and `/api/health`, `/api/clock`, `/openapi.json`, `/docs` | 401 | ✅ |
| API-10e | A session older than 30 days (application clock) | 401; one second earlier 200; an open socket closes 4401 on its next ping | ✅ |
| API-10f | 22 sign-ins as one user | the 2 oldest cookies 401, 20 rows kept; other users untouched; 30 concurrent sign-ins also leave 20 (advisory lock) | ✅ |
| API-11 | Validation: Issue with empty or whitespace title; priority 0/6/"x"; solve without note; score non-numeric | 422, nothing written | ✅ |
| API-12 | Owner validation (INT-6): u5 (Observer) or u6 (Team Member not in Leadership) as To-Do owner in Leadership → 422; u1 (Admin, not in Sales) as To-Do owner in Sales → 201 | 422 / 201 | ✅ |
| API-13 | Add To-Do from Issue: due date = today + 7 (Nov 18); `source_issue_id` set | Exact values | ✅ |
| API-14 | Score edit: last write wins; editing a week outside the 13-week window or in the future (INT-9) | Second value persists; 422 | ✅ |
| API-15 | Start meeting as `tm_lead` → facilitator = u3; second start by another Team Member or Admin of the team | 201; 409 with active meeting id (INT-11). An Observer start is covered by API-18. | ✅ |
| API-16 | Concurrent start × 10 for the same team | Exactly one active meeting | ✅ |
| API-17 | Non-facilitator (u2, and admin u1) advances or ends | 403 | ✅ |
| API-18 | Observer starts a meeting or rates | 403 | ✅ |
| API-19 | Rating outside Conclude; rating 0/11; rating changed twice; rating after the meeting ended | 409; 422; last value kept; 409 | ✅ |
| API-19b | A Team Member of the team who has not joined the meeting submits a rating | 403 | ✅ |
| API-20 | Ended meeting summary for mt1 and mt2 | Equals the oracle's `meetings` block (plus names) | ✅ |
| API-21 | Timer: the state endpoint reports the section, `section_started_at`, and server now; after advancing the test clock past 5 min | `over_time: true`, section still Scorecard | ✅ |
| API-21b | Advance the clock, restart the API container, read the meeting state (INT-4) | Clock continues from where it was; elapsed is non-negative; `over_time` still true | ✅ |
| API-22 | Real-time channel: connecting without auth / to another team's meeting | Rejected | ✅ |
| API-23 | Real-time channel: a message from a non-facilitator claiming an advance | Ignored or rejected; state unchanged | ✅ |
| API-24 | Test-only clock endpoint when `APP_ENV != test` | 404 | ✅ |
| API-24b | API startup on a database whose company is in another time zone (INT-19) | refuses to start (RuntimeError); seeded Chicago company starts | ✅ |
| API-25 | OpenAPI document is served and lists every endpoint used by the frontend | Present | ✅ |
| API-25b | `/docs` loads one exact Swagger UI release with SRI hashes, under a CSP allowing only those assets and the inline init script (by hash) | as stated | ✅ |

## 3. Database constraint tests (DB): raw SQL that bypasses the app. PLAT-6.

| ID | Insert or update attempted directly in SQL | Expected | St |
|---|---|---|---|
| DB-01 | Second unsolved Issue with the same (measurable_id, week_start) | Unique violation | ✅ |
| DB-02 | Second unsolved linked Issue after the first is solved | Allowed | ✅ |
| DB-03 | Second active meeting for the same team | Unique violation | ✅ |
| DB-04 | Priority 0 or 6; rating 0 or 11 | Check violation | ✅ |
| DB-05 | Score with a `week_start` that is not a Monday; duplicate (measurable, week) score | Check / unique violation | ✅ |
| DB-06 | Issue with `solved_at` set but no note (and vice versa) | Check violation | ✅ |
| DB-07 | To-Do or Issue pointing at a non-existent team, user or issue | FK violation | ✅ |
| DB-08 | Unknown enum value for role, goal type or rock status | Rejected | ✅ |
| DB-09 | Seed script run twice | Same row counts and ids; no error | ✅ |
| DB-10 | To-Do in team_sales whose `source_issue_id` is i1 (team_lead); Issue in team_ops whose source measurable is m1 | FK violation (composite `(team_id, id)` FKs) | ✅ |
| DB-11 | Second rating row for the same (meeting, user) | Unique violation | ✅ |

### 2b. Functional API cases (added while writing the suite)

These prove every Team page and Meeting page requirement at the API level, not only through E2E.

| ID | Case | Proves | St |
|---|---|---|---|
| API-05b | `make_issue_title`: single- and double-digit days, several months (unit) | SC-3 | ✅ |
| API-26 | Session lifecycle: user list shape and order, cookie HttpOnly + SameSite=Lax, unknown user 422 without cookie, sign-out 204 then 401, public health/clock, clock follows the test clock | AUTH-1, PLAT-3 | ✅ |
| API-27 | `/api/me` for u1, u2, u5, u9 | AUTH-2 | ✅ |
| API-28 | Team detail members and `owner_candidates` (INT-6) for all three teams | AUTH-2, IS-6 | ✅ |
| API-29 | Scorecard payload: 13 weeks, current and last closed week, headers and goals, every cell of every team equal to the oracle and the seed | SC-1, RULE-1 | ✅ |
| API-30 | Setting and clearing scores (14 cases incl. boundaries, decimals, 0); Make it an Issue on a cleared pending cell → 422 | SC-2, RULE-1 | ✅ |
| API-31 | Unsolved Issues: full payloads in order i2, i1, i5, i3, i4; i5 source with `measurable_name`; Sales/Ops lists; unknown status filter → 422 | IS-1, RULE-6 | ✅ |
| API-32 | Solved Issues [i6, i7] with notes and times | IS-2 | ✅ |
| API-33 | Create Issue: owner is the caller, trimmed title, `created_at` from the server clock, position by priority | IS-3, RULE-6 | ✅ |
| API-34 | Priority set/clear and the resulting reorders | IS-4, RULE-6 | ✅ |
| API-35 | Solve: trimmed note, solved list order, second solve → 409 | IS-5 | ✅ |
| API-36 | To-Do on solved Issues (i7, i6, just-solved i2) | IS-6 | ✅ |
| API-37 | All To-Do payloads in contract order; overdue exactly t12, t31; `source_issue` only on t20, t30 | TD-1, RULE-3 | ✅ |
| API-38 | Last closed week completion: Leadership 9/10 90 true, Sales null, Ops 1/1 100 true | TD-2, RULE-2 | ✅ |
| API-39 | Done/undo: `done_at` from the server clock; undo t21 → 8/10 80 false; late redo still 8/10 | TD-3, RULE-2 | ✅ |
| API-40 | Rocks payloads with sorted milestones; empty at 2027-Q1 | RK-1, RULE-4/5, INT-12 | ✅ |
| API-41 | Team page values equal the oracle at 6 other pinned instants, for every team | SC-1, TD-1/2, RK-1, IS-1, INT-4 | ✅ |
| API-42 | `created_at` follows `advance_clock`; oldest-first follows | INT-2, INT-4, RULE-6 | ✅ |
| IS-4b | Priority on a solved Issue | 409, priority unchanged; an open Issue 200 | ✅ |
| API-43 | Full meeting lifecycle through REST, ending in a summary computed from what happened; post-end actions → 409 | MT-1..4, MT-8..10, INT-1, INT-3, RULE-7 | ✅ |
| API-43b | `GET /api/agenda` | the MeetingState agenda; anonymous 401 | ✅ |
| API-44 | Timer fields per section move with the clock; limits 300/3600/600; `over_time` flips; no auto-advance | MT-1, MT-5, INT-4 | ✅ |
| API-45 | Join: idempotent, Observer and Admin allowed, other team 404, ended 409 | MT-3, AUTH-3 | ✅ |
| API-46 | Seeded mt1/mt2 as `MeetingState` | MT-9, INT-1, INT-3, RULE-7 | ✅ |
| API-47 | Summary of active → 409; unrated → null; next meeting allowed and starts empty; earlier summary unchanged | MT-2, MT-9 | ✅ |
| API-48 | WebSocket hello snapshot: no meeting, matches REST, after reconnect, late joiner in Conclude | MT-7, INT-4 | ✅ |
| API-49 | `meeting` messages for every change within 1 s to every attendee; other teams silent | MT-6, AUTH-3 | ✅ |
| API-50 | `invalidate` messages for 8 kinds of data change within 1 s, team-scoped; refused writes broadcast nothing | MT-6, AUTH-3 | ✅ |
| API-51 | `time_sync` after clock changes; ping/pong | INT-4, MT-5 | ✅ |
| API-52 | Score with `expected` (`tests/api/test_lost_update.py`): matching → 200; stale → 409 `conflict`, `details.current` = the current Cell, message names its value, nothing changed; numeric comparison (`3` = `3.0` = `3.00000`); same value with matching expected → 200 | BONUS-2, SC-2, INT-21 | ✅ |
| API-52b | `expected: null` = empty cell: inserts into an empty cell; against a stored score (new or seeded) → 409; a number against an empty cell → 409 ("empty"); clearing an empty cell with `expected: null` → 200 | BONUS-2, INT-21 | ✅ |
| API-52c | Clear (`value: null`) with `expected`: matching deletes; stale → 409 and the score is kept; already cleared by someone else → 409 | BONUS-2, INT-21 | ✅ |
| API-52d | No `expected`: last write wins for set and clear (SC-2 unchanged) | SC-2, INT-21 | ✅ |
| API-52e | `expected` validated like `value` (string, boolean, 5 decimals, ≥10^12, NaN, list, missing `value`, unknown key → 422, nothing written); Observer still 403, other team still 404 (even with an invalid `expected`) | AUTH-5, AUTH-3, AUTH-4, INT-8 | ✅ |
| API-53 | Priority with `expected_priority`: matching → 200 (incl. `null` ↔ set, same value); stale or `null` vs set → 409 with `details.current` = the Issue; absent → last write wins; a solved Issue → INT-20's own 409 (`details: null`, "solved") whatever `expected_priority` says; 0/6/"3"/3.0/true/missing `priority`/unknown key → 422; Observer 403; other team 404 | BONUS-2, IS-4, INT-20, INT-21 | ✅ |
| API-54 | A stale (409) score or priority write broadcasts nothing; the next matching write broadcasts `invalidate`; clearing an empty cell with `expected: null` (applies, changes nothing) broadcasts nothing | MT-6, INT-21 | ✅ |
| API-25 (INT-21) | `ScoreIn.expected` and `PriorityIn.expected_priority` are optional, nullable, have a description and **no `default`** in `/openapi.json` (absent ≠ `null`); the score PUT and priority PATCH document their 409 | PLAT-5, INT-21 | ✅ |
| API-55 | Concurrent writers with the same `expected`: 2 and 10 score updates, 10 inserts into an empty cell, clears racing updates, 10 priority changes → exactly one 200, the rest 409 carrying the winner's value; a priority change racing a solve → 200 or INT-20's 409, never 500 | BONUS-2, INT-21 | ✅ |
| API-01b | Observer of another team: every write → 404 identical to a missing team (never 403); team check precedes validation and state | INT-8, AUTH-3 | ✅ |
| API-11b | Server-owned fields in request bodies (owner, due date, done_at, created_at, team, id, solved_at, user_id, meeting_id, measurable/week) → 422, nothing written | AUTH-5, IS-3, IS-6, TD-3, MT-8 | ✅ |
| API-11 (strict) | Scores: NaN, ±Infinity, ≥1e12, 5 decimals, strings, booleans → 422; To-Do title 201 chars, blank, non-string → 422; no coercion of `done`/`priority`; bounds positive control | AUTH-5, SC-2 | ✅ |
| API-11c | Every write as `text/plain` or form-urlencoded → 415 envelope, nothing written; the same as JSON succeeds | AUTH-5 (CSRF) | ✅ |
| API-16b..e | Concurrent identical advance (one 200, rest 409), same-user ratings (one row), same-user joins (one attendee), solves (one 200, winner's note kept); never 500 | MT-4, MT-8, IS-5, INT-10 | ✅ |
| API-22b | WebSocket with a valid session and no Origin is accepted | MT-6 | ✅ |
| API-26b..d | Replayed cookie after sign-out → 401/4401; random or tampered session ids → 401/4401; ms-precision clock and `server_now` | AUTH-1, INT-4 | ✅ |
| API-32b | Solved at the same second → id ascending | IS-2 | ✅ |
| API-47b | Meeting started at Sun 23:30 CST reviews Nov 2; at Mon 00:00 CST reviews Nov 9; summary statuses match | INT-3, MT-9 | ✅ |
| API-49b | In Conclude, a To-Do added and an Issue solved arrive as a `meeting` message within 1 s | MT-6, MT-10 | ✅ |
| API-49c | A socket killed without a close frame doesn't block delivery to the others | MT-6 | ✅ |
| API-50b | Every `invalidate` and `meeting` message is sent after commit (a GET on receipt sees the change) | MT-6 | ✅ |
| PLAT-1a | `docker-compose.yml`: every `APP_ENV` is exactly `production`; a `seed` service runs `--anchor-clock` and `api` waits for it | PLAT-1, INT-4 | ✅ |
| API-11d | Same-site cross-origin writes: `Origin` not in `allowed_origins`, or `Sec-Fetch-Site` other than same-origin/none, → 403 before routing (bodiless `DELETE /api/session` keeps the session); allowed origin works (INT-14) | AUTH-5 (CSRF) | ✅ |
| API-11e | An IntegrityError (constraint or role trigger) that the API checks missed | 409 `conflict` envelope; constraint name only in the log | ✅ |
| API-01b (pattern) | `tests/api/test_check_order.py`: an outsider's invalid body to another team's write gets 404, not 422; the documented body-parsing pattern keeps 401 → 404 → 403 → 422 → 409 | INT-8 | ✅ |

### 2c. Sub-cases

Sub-cases (`RT-04b`, `DB-07c`, …) sharpen a parent case. Each is named after its parent in the code, and its docstring says what it adds.
- **RT:** 01b–f, 02b–e, 03b–f, 04b–c, 06b–d, 08b, 09b–c, 10b, 11b–c, 13b–c, 14b, 16b, 17b–d, 19b–c, 20b–f, 21b, 22b–c, 23b.
- **DB:** 01b–d, 03b, 04b–f, 05b–c, 06b, 07b–c, 08b–d, 09b–d, 10b–c.
- **New DB cases:**
  - DB-12/12b: goal columns must match `goal_type`.
  - DB-13: issue source columns are both set or both null.
  - DB-14/14b: blank or null titles are rejected.
  - DB-15: `ended_at` ≥ `started_at`.
  - DB-16: `app_clock` holds a single row.
  - DB-17: email is unique.
  - DB-18: duplicate membership or attendee is rejected.
  - DB-19/19b: column types are timestamptz, date and numeric, and seed timestamps are UTC instants.
- **Review-driven cases:**
  - DB-09f: the plain seed never resurrects a deleted seeded row (INT-15).
  - DB-09g: the seed refuses a company in a time zone other than America/Chicago (INT-19).
  - RT-23e (unit): the seed links a seed record to the seeded meeting whose closed window contains it (same team, ended meetings only); summaries count only linked records (RT-23d).
  - DB-10d: an Issue's or To-Do's meeting must belong to the same team (composite FKs).
  - DB-16b: `advance(0)` never moves the clock backwards.
  - RT-04d, RT-11d, RT-15b, RT-17e, RT-19d, RT-20g, API-05c: input guards of the pure rules.
  - RT-23c: INT-3 at local midnight (Sun 23:30 CST, Mon 00:00 CST). RT-23d: INT-1 closed window and stored meeting links, created-at-now, active meeting excluded.
  - REP-01f: a naive `APP_NOW` is read as UTC.
  - `tests/unit/test_settings.py`: settings defaults (naive APP_NOW, allowed origins).
- **More DB cases:**
  - DB-09e: `--anchor-clock` re-anchors without touching data.
  - DB-20/20b: every listed column is NOT NULL (62 columns), and the nullable ones accept NULL.
  - DB-21: Alembic upgrade, downgrade and upgrade again, plus `alembic check` with no drift.
  - DB-21b: migration 0003 turns the seeded meetings' windows into links exactly as the old read-time rule did (same team, closed interval, ended meetings only; recorded and existing links untouched), and drops `links_recorded`.
  - DB-22: role invariants (migration 0002): a non-attendee's rating, an Observer's rating, an Observer facilitator, an Observer owner (Issue, To-Do, Rock, Measurable), a Team Member owning in a team they're not in, and reassigning an owner to an Observer are refused; each paired with an accepted control (an Admin owns in any team).
- **REP-01e:** the report reads the live database, not `seed.json`.
- **E2E:** 12b (over-long title refused visibly), 14b (concurrent solve conflict shown, first note kept), 25b (same-section sync on the meeting page), 26b (Conclude stays live).
- **REP:**
  - REP-01b: the CLI prints `build_report(APP_NOW)`.
  - REP-01c: the CLI defaults to the seed's now.
  - REP-01d: `--reseed` reports on a freshly seeded database even when the database is dirty.
  - REP-01f: `--reseed` leaves the database unchanged (dirty rows and the clock anchor survive).
  - REP-01g: `--reseed` waits out a lock held longer than its lock timeout (a running API's request) and still prints the fresh-seed report.
  - REP-03b: week keys are ascending.

### 2d. Frontend unit cases (FE): Vitest, `frontend/src/lib/__tests__/`

| IDs | Helper | Covers | St |
|---|---|---|---|
| FE-01..09 | `formatSectionTimer` | 00:00; padding; limit−1; exactly the limit is not over; +00:01; +01:00; no wrap at 60 minutes counting up or over; negative clamped | ✅ |
| FE-10..14 | `clockOffsetMs` | Zero, positive, negative and large offsets; UTC parsing on the DST night | ✅ |
| FE-15..22 | `sectionElapsedSeconds` | 0 at start; floors, never rounds; offsets in both directions; never negative; more than an hour; across DST; composed the way the meeting page uses it | ✅ |
| FE-23..27 | `weekLabel` | "Nov 2"; month, year and DST edges; no year or weekday; no date shift under 6 time zones from UTC−11 to UTC+14 | ✅ |
| FE-28..31 | `issueSourceLabel` | Contract format with a middle dot; no TZ shift; name kept verbatim | ✅ |
| FE-32..35 | `formatPercent` | 90/13/100 %; 0 is "0%"; null is "No To-Dos due"; server value shown as-is | ✅ |
| FE-36..39 | `scoreWriteBody`, `cellValue` (`src/features/scorecard/__tests__/expected-score.test.ts`) | `expected` always names the value seen, `null` for an empty cell; exact below 10^11; omitted (last write wins) at or above 10^11; the shown value of a cell | ✅ |
| FE-40..41 | `staleCurrent` (`src/lib/api/__tests__/client.test.ts`) | `details.current` of a stale-write 409; null for INT-20's 409, other 409s, other statuses, non-API errors | ✅ |
| FE-42..43 | `updateScoreOptions` (`src/features/scorecard/__tests__/score-mutation.test.ts`, through TanStack's `MutationObserver`) | scope `score-{team}`: a second quick save is sent only after the first settles; a stale 409 puts the server's current cell in the cache | ✅ |
| FE-44..46 | `setPriorityOptions` (`src/features/issues/__tests__/priority-mutation.test.ts`) | scope `priority-{team}`: a second quick change is sent only after the first settles; a stale 409 replaces the row with `details.current`; any other refusal (INT-20) rolls back | ✅ |
| FE-47 | `scoreWriteBody` with an unknown starting value | no `expected` key at all (never guessed from the cache) | ✅ |

## 4. Rules report checks (REP)

| ID | Check | St |
|---|---|---|
| REP-01 | `scripts/verify.sh report`: the app report on a freshly seeded database matches the oracle at all `REPORT_DATES`, and its `now` equals the requested `APP_NOW` (`--expect-now`) | ✅ |
| REP-02 | The committed `rules_report.json` was produced at the default now and matches the oracle | ✅ |
| REP-03 | Format: every team; every Measurable × 13 weeks; every week in `todo_completion`; sorted id lists; ratings as numbers with one decimal; `now` echoed as ISO UTC | ✅ |

## 5. Traceability: requirement → proving tests

| Req | Tests |
|---|---|
| PLAT-1 | PLAT-1a (default compose never sets `APP_ENV=test`; seed service re-anchors), API-24; the E2E suite runs against the same compose file plus the test override |
| PLAT-4 | DB-19, DB-19b |
| PLAT-7 | Structural: `scripts/verify.sh` stages (backend `uv`, frontend `npm`, e2e Playwright) fail if the stack's tooling is absent |
| PLAT-2 | DB-09, ids asserted throughout |
| PLAT-3 / INT-4 | RT-01..03, RT-13, API-21, API-21b, API-24, API-42, API-51, REP-01 |
| PLAT-5 | API-25 |
| PLAT-6 | DB-01..DB-22 |
| AUTH-1 | API-10, API-26, E2E-01 |
| AUTH-2 | API-09, API-27, API-28, E2E-02 |
| AUTH-3 | API-01, API-07, API-22, E2E-03 |
| AUTH-4 | API-02, API-08, API-08b, API-17, API-18, API-19b, API-23, E2E-04, E2E-24 |
| AUTH-5 | API-11, API-12, API-14, API-19 |
| SC-1 | RT-04..06, API-29, API-41, E2E-05, FE-23..27 (`weekLabel`) |
| SC-2 | API-14, API-30, API-52d, E2E-06, E2E-07 |
| BONUS-2 / INT-21 | API-52..55, API-25 (INT-21), FE-36..47, E2E-35, E2E-35b |
| SC-3 / RULE-8 | API-03..06, API-05b, DB-01, DB-02, E2E-08..10 |
| IS-1 / RULE-6 | RT-17, RT-18, API-31, API-34, E2E-11, FE-28..31 (`issueSourceLabel`) |
| IS-2..IS-5 | API-11, API-32..35, E2E-12..14 |
| IS-6 | API-12, API-13, API-36, E2E-15 |
| TD-1 / RULE-3 | RT-12, RT-13, API-37, E2E-16 |
| TD-2 / RULE-2 | RT-07..11, API-38, E2E-17, FE-32..35 (`formatPercent`) |
| TD-3 | API-39, E2E-18 |
| RK-1 / RULE-4,5 | RT-14..16, API-40, E2E-19 |
| MT-1, MT-2 | API-15, API-16, E2E-20, E2E-23 |
| MT-3 | API-45, E2E-21, E2E-24 |
| MT-4 | API-17, **E2E-22** |
| MT-5 | API-21, API-44, FE-01..22, E2E-27 |
| MT-6 | API-49, API-49b, API-49c, API-50, API-50b, E2E-22, E2E-25, E2E-25b, E2E-26, E2E-26b |
| MT-7 | API-48, E2E-28..30 |
| MT-8 / RULE-7 | RT-19, API-19, E2E-31 |
| MT-9 | RT-23, API-20, API-43, API-46, API-47, E2E-32 |
| MT-10 | E2E-25, E2E-26, E2E-31 |
| REP-1, REP-2 | RT-21, RT-22, REP-01..03 |
| TEST-1 | RT-* (RT-20: rounding helper used by RULE-2/5/7) |
| TEST-2 | API-01, API-02, API-03 |
| TEST-3 | **E2E-22** |
| TEST-4 | `scripts/verify.sh --strict` |
| TEST-5 | `docs/verification/README.md` (clock and fixtures) + committed trace from E2E-99 (`docs/verification/artifacts/e2e-99-trace.zip`) |
| INT-1 | RT-23, API-43, API-46, API-47 |
| INT-2 | RT-22, RT-23b, API-42, REP-01 (mid-meeting date) |
| INT-3 | RT-23, API-43, API-47b |
| INT-4 | API-21b, API-42, API-44, API-51, DB-09c..e, DB-16 |
| INT-5 | RT-16b |
| INT-6 | API-08b, API-12, API-28, E2E-15b |
| INT-7 | RT-18 |
| INT-8 | API-01, API-01b, API-07 |
| AUTH-5 (CSRF, strict bodies) | API-11, API-11b, API-11c |
| INT-9 | API-14 |
| INT-10 | API-19, API-16c, DB-11 |
| INT-11 | API-15, API-16, E2E-23 |
| INT-12 | RT-22 (2027-01-04: report lists every Rock), oracle self-test, API-40 (page: current quarter only) |
| INT-13 | RT-22 (2026-11-02T05:30Z, 2026-11-04T15:50Z) |
