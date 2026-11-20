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
| RT-01 | Week math | `week_of(local date)` for Mon 00:00:00 and Sun 23:59:59 local | Both map to the same Monday | ⬜ |
| RT-02 | Week math, DST | UTC instant → week: `2026-11-02T05:30Z` (Sun Nov 1 23:30 CST), `2026-10-26T04:59Z` (Sun Oct 25 23:59 CDT), `2026-10-26T05:00Z` (Mon Oct 26 00:00 CDT) | Week Oct 26; week Oct 19; week Oct 26. A fixed UTC-6 offset fails the third; a fixed UTC-5 offset fails the first. | ⬜ |
| RT-03 | Week math | 13-week window at default now; at `2026-11-16T06:00Z` | Aug 17..Nov 9; Aug 24..Nov 16 | ⬜ |
| RT-04 | RULE-1 | Each goal type on the boundary (`at_least` = value, `at_most` = value, `between` = min, `between` = max, `exactly` = value) | on_track | ⬜ |
| RT-05 | RULE-1 | Each goal type just outside its goal | off_track | ⬜ |
| RT-06 | RULE-1 | No score: closed week, current week; score in the current week | off_track, pending, evaluated | ⬜ |
| RT-07 | RULE-2 | 9 of 10 done (exact ratio 0.9) | rate 90, meets_target **true** | ⬜ |
| RT-08 | RULE-2 | 8 of 9 (88.9%), 2 of 3 (66.67), 1 of 8 (12.5), **26 of 29 (89.66%)** | 89 false; 67 false; 13 false; **90 false** (rounded percent says 90, the exact ratio is below 0.9) | ⬜ |
| RT-09 | RULE-2 | Done Sunday 23:59:59 local vs Monday 00:00:00 local of the next week | Counted; not counted | ⬜ |
| RT-10 | RULE-2 | Done *before* its due week (t10 pattern: done Oct 26, due Oct 27) | Counted | ⬜ |
| RT-11 | RULE-2 | Week with zero due | `null` | ⬜ |
| RT-12 | RULE-3 | Due yesterday / today / tomorrow, not done; due yesterday and done | Overdue / no / no / no | ⬜ |
| RT-13 | RULE-3 | `now` = `2026-11-11T05:59Z` (local Nov 10): To-Do due Nov 10 | Not overdue (today is Nov 10) | ⬜ |
| RT-14 | RULE-4 | Unfinished Milestone due yesterday / today | off_track / on_track | ⬜ |
| RT-15 | RULE-4 | Seeded complete with a past-due unfinished Milestone; seeded off_track with no Milestones | complete; off_track | ⬜ |
| RT-16 | RULE-5 | 1/3, 1/8, 0 Milestones (on track), 0 Milestones (complete) | 33, 13, 0, 100 | ⬜ |
| RT-17 | RULE-6 | Mixed priorities including null and equal priorities with different ages | 5→1, oldest first, null last | ⬜ |
| RT-18 | RULE-6 | Equal priority and equal `created_at` | id order (INT-7) | ⬜ |
| RT-19 | RULE-7 | Ratings [8,9,8,8] / [8,9,7] / [] / attendees who didn't rate | 8.3 / 8.0 / null / excluded | ⬜ |
| RT-20 | Rounding | Helper: 12.5→13, 8.25→8.3, 0.5→1, 2.5→3 (not banker's) | Half up | ⬜ |
| RT-21 | RULE-1..7 (S) | Full rules report at default now == `tests/fixtures/expected_rules_report.default.json` | Exact match | ⬜ |
| RT-22 | RULE-1..7 (S) | Rules report == oracle at every date in `scripts/verify.sh` `REPORT_DATES` | Exact match | ⬜ |
| RT-23 | Meeting summary (S) | `scorecard_week`, issues solved, To-Dos created for mt1 and mt2 (INT-1, INT-3) | Oct 19, [i7], [t20]; Oct 26, [i6], [t30] | ⬜ |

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
| **API-01** | `tm_sales` reads Leadership: team page data, scorecard, issues, to-dos, rocks, and meeting summaries for mt1 | 404 for every endpoint (INT-8) | ⬜ |
| **API-02** | `obs_lead` performs each write: score, create/priority/solve Issue, Make it an Issue, add To-Do, done/undo, start meeting, rate | 403 for every write; database unchanged | ⬜ |
| **API-03** | 20 concurrent Make it an Issue requests on (m6, Nov 2) from 2 users | All return the **same** issue id; exactly 1 row exists | ⬜ |
| API-04 | Make it an Issue on (m1, Nov 2) | Returns existing **i5**, 200 not 201 | ⬜ |
| API-05 | Make it an Issue on (m4, Oct 26), whose linked i6 is solved | Creates a new Issue titled `Payroll runs, week of Oct 26` | ⬜ |
| API-06 | Make it an Issue on an on-track / pending / future / other-team cell | 422 / 422 / 422 / 404 | ⬜ |
| API-07 | Guessed sub-resource ids across teams: `tm_ops` PATCHes To-Do t12, solves i1, reads meeting mt1 | 404, unchanged | ⬜ |
| API-08 | Admin u1 (non-member) reads and writes Sales | Allowed | ⬜ |
| API-08b | Admin u1 creates an Issue in Sales and uses Make it an Issue on (m6, Nov 2) (INT-6) | 201, owner u1 | ⬜ |
| API-09 | Team switcher endpoint: u2 → [lead, sales]; u1 → all 3; u5 → [lead] | Exact lists | ⬜ |
| API-10 | Unauthenticated request to every endpoint except the sign-in surface (`GET` user list for the switcher, session create) and `/api/health`, `/openapi.json`, `/docs` | 401 | ⬜ |
| API-11 | Validation: Issue with empty or whitespace title; priority 0/6/"x"; solve without note; score non-numeric | 422, nothing written | ⬜ |
| API-12 | Owner validation (INT-6): u5 (Observer) or u6 (Team Member not in Leadership) as To-Do owner in Leadership → 422; u1 (Admin, not in Sales) as To-Do owner in Sales → 201 | 422 / 201 | ⬜ |
| API-13 | Add To-Do from Issue: due date = today + 7 (Nov 18); `source_issue_id` set | Exact values | ⬜ |
| API-14 | Score edit: last write wins; editing a week outside the 13-week window or in the future (INT-9) | Second value persists; 422 | ⬜ |
| API-15 | Start meeting as `tm_lead` → facilitator = u3; second start by another Team Member or Admin of the team | 201; 409 with active meeting id (INT-11). An Observer start is covered by API-18. | ⬜ |
| API-16 | Concurrent start × 10 for the same team | Exactly one active meeting | ⬜ |
| API-17 | Non-facilitator (u2, and admin u1) advances or ends | 403 | ⬜ |
| API-18 | Observer starts a meeting or rates | 403 | ⬜ |
| API-19 | Rating outside Conclude; rating 0/11; rating changed twice; rating after the meeting ended | 409; 422; last value kept; 409 | ⬜ |
| API-19b | A Team Member of the team who has not joined the meeting submits a rating | 403 | ⬜ |
| API-20 | Ended meeting summary for mt1 and mt2 | Equals the oracle's `meetings` block (plus names) | ⬜ |
| API-21 | Timer: the state endpoint reports the section, `section_started_at`, and server now; after advancing the test clock past 5 min | `over_time: true`, section still Scorecard | ⬜ |
| API-21b | Advance the clock, restart the API container, read the meeting state (INT-4) | Clock continues from where it was; elapsed is non-negative; `over_time` still true | ⬜ |
| API-22 | Real-time channel: connecting without auth / to another team's meeting | Rejected | ⬜ |
| API-23 | Real-time channel: a message from a non-facilitator claiming an advance | Ignored or rejected; state unchanged | ⬜ |
| API-24 | Test-only clock endpoint when `APP_ENV != test` | 404 | ⬜ |
| API-25 | OpenAPI document is served and lists every endpoint used by the frontend | Present | ⬜ |

## 3. Database constraint tests (DB): raw SQL that bypasses the app. PLAT-6.

| ID | Insert or update attempted directly in SQL | Expected | St |
|---|---|---|---|
| DB-01 | Second unsolved Issue with the same (measurable_id, week_start) | Unique violation | ⬜ |
| DB-02 | Second unsolved linked Issue after the first is solved | Allowed | ⬜ |
| DB-03 | Second active meeting for the same team | Unique violation | ⬜ |
| DB-04 | Priority 0 or 6; rating 0 or 11 | Check violation | ⬜ |
| DB-05 | Score with a `week_start` that is not a Monday; duplicate (measurable, week) score | Check / unique violation | ⬜ |
| DB-06 | Issue with `solved_at` set but no note (and vice versa) | Check violation | ⬜ |
| DB-07 | To-Do or Issue pointing at a non-existent team, user or issue | FK violation | ⬜ |
| DB-08 | Unknown enum value for role, goal type or rock status | Rejected | ⬜ |
| DB-09 | Seed script run twice | Same row counts and ids; no error | ⬜ |
| DB-10 | To-Do in team_sales whose `source_issue_id` is i1 (team_lead); Issue in team_ops whose source measurable is m1 | FK violation (composite `(team_id, id)` FKs) | ⬜ |
| DB-11 | Second rating row for the same (meeting, user) | Unique violation | ⬜ |

## 4. Rules report checks (REP)

| ID | Check | St |
|---|---|---|
| REP-01 | `scripts/verify.sh report`: the app report on a freshly seeded database matches the oracle at all `REPORT_DATES`, and its `now` equals the requested `APP_NOW` (`--expect-now`) | ⬜ |
| REP-02 | The committed `rules_report.json` was produced at the default now and matches the oracle | ⬜ |
| REP-03 | Format: every team; every Measurable × 13 weeks; every week in `todo_completion`; sorted id lists; ratings as numbers with one decimal; `now` echoed as ISO UTC | ⬜ |

## 5. Traceability: requirement → proving tests

| Req | Tests |
|---|---|
| PLAT-1 | E2E suite runs against `docker compose up` |
| PLAT-2 | DB-09, ids asserted throughout |
| PLAT-3 / INT-4 | RT-01..03, RT-13, API-21, API-21b, API-24, REP-01 |
| PLAT-5 | API-25 |
| PLAT-6 | DB-01..DB-11 |
| AUTH-1 | API-10, E2E-01 |
| AUTH-2 | API-09, E2E-02 |
| AUTH-3 | API-01, API-07, API-22, E2E-03 |
| AUTH-4 | API-02, API-08, API-08b, API-17, API-18, API-19b, API-23, E2E-04, E2E-24 |
| AUTH-5 | API-11, API-12, API-14, API-19 |
| SC-1 | RT-04..06, E2E-05 |
| SC-2 | API-14, E2E-06, E2E-07 |
| SC-3 / RULE-8 | API-03..06, DB-01, DB-02, E2E-08..10 |
| IS-1 / RULE-6 | RT-17, RT-18, E2E-11 |
| IS-2..IS-5 | API-11, E2E-12..14 |
| IS-6 | API-12, API-13, E2E-15 |
| TD-1 / RULE-3 | RT-12, RT-13, E2E-16 |
| TD-2 / RULE-2 | RT-07..11, E2E-17 |
| TD-3 | E2E-18 |
| RK-1 / RULE-4,5 | RT-14..16, E2E-19 |
| MT-1, MT-2 | API-15, API-16, E2E-20, E2E-23 |
| MT-3 | E2E-21, E2E-24 |
| MT-4 | API-17, **E2E-22** |
| MT-5 | API-21, E2E-27 |
| MT-6 | E2E-22, E2E-25, E2E-26 |
| MT-7 | E2E-28..30 |
| MT-8 / RULE-7 | RT-19, API-19, E2E-31 |
| MT-9 | RT-23, API-20, E2E-32 |
| MT-10 | E2E-25, E2E-26, E2E-31 |
| REP-1, REP-2 | RT-21, RT-22, REP-01..03 |
| TEST-1 | RT-* (RT-20: rounding helper used by RULE-2/5/7) |
| TEST-2 | API-01, API-02, API-03 |
| TEST-3 | **E2E-22** |
| TEST-4 | `scripts/verify.sh --strict` |
| TEST-5 | `docs/verification/README.md` (clock and fixtures) + committed trace from E2E-99 |
