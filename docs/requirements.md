# Requirements

This is the source of truth for **what** to build. It is distilled from the original assessment brief and its starter README (the rules report format), neither of which is in this repository, and from `seed.json`.
Every requirement has an ID. Tests, commits and reviews refer to these IDs. `docs/verification/test-plan.md` maps each ID to the tests that prove it.
Where the brief is silent or ambiguous, we make a call and record it as an **INT-*** interpretation below. Interpretations are listed in the final README as assumptions.

## 1. Domain in one paragraph

This is a Ninety (EOS edition) style tool for a leadership team's weekly loop: **Measure → Commit → Resolve**.
- **Measurables** are weekly numbers with a goal. Each has one **Score** per week, and the grid of them is the **Scorecard**.
- An off-track Score becomes an **Issue** through "Make it an Issue". Issues have priority 1–5.
- Solving an Issue produces **To-Dos**, which are due 7 days later and count toward the weekly completion rate.
- **Rocks** are quarterly goals with **Milestones**. They are seeded and read-only.
- The **Level 10 Meeting** runs Scorecard (5 min), then IDS (Identify, Discuss, Solve; 60 min), then Conclude (10 min), and ends with a rating and a summary.

Each user has one company-wide role (Admin, Team Member or Observer) and belongs to one or more teams. The team is the boundary for all data.

## 2. Time model (applies everywhere)

| Concept | Definition |
|---|---|
| now | `APP_NOW` env (ISO 8601 UTC), default `2026-11-11T15:00:00Z`. Never read the system clock in business logic. |
| company TZ | `America/Chicago`. **DST ends 2026-11-01**: Monday 00:00 local is 05:00Z before and 06:00Z after. Never use a fixed offset. |
| today | Date of `now` in company TZ (default 2026-11-11). |
| week | Monday 00:00:00 to Sunday 23:59:59 local, named by its Monday (`week_start`). |
| current week / last closed week | Week containing today (default Nov 9) / the full week before it (default Nov 2). |
| 13-week window | 12 weeks before the current week, plus the current week (default Aug 17 to Nov 9). |
| quarter | Calendar quarter of today (default 2026-Q4). |
| due dates | Calendar dates in company TZ (no time). |
| storage | All timestamps stored in UTC (`timestamptz`). |
| rounding | Half up: 12.5% → 13, 8.25 → 8.3. Use `Decimal` with `ROUND_HALF_UP`. Python `round()` is banker's rounding and is wrong here. |

## 3. Requirements

### Platform (PLAT)
| ID | Requirement |
|---|---|
| PLAT-1 | `docker compose up` starts the whole stack (Postgres, FastAPI, Next.js) with seed data loaded. |
| PLAT-2 | The seed script loads `seed.json`, is safe to rerun, and keeps the seed ids (`u1`, `m1`, `t12`, …). |
| PLAT-3 | One injectable clock reads `APP_NOW` with the default above. Tests use a fixed clock. |
| PLAT-4 | Timestamps are stored in UTC. |
| PLAT-5 | A documented REST API (OpenAPI) serves everything in the Team and Meeting page requirements. |
| PLAT-6 | Postgres schema is managed by migrations. **Database constraints reject invalid data**: FKs, enums, priority 1–5, rating 1–10, `week_start` is a Monday, solved ⇔ note present, one score per (measurable, week), **one unsolved Issue per (measurable, week)**, **one active meeting per team**, one rating per (meeting, user), and cross-team consistency: a To-Do's source Issue, an Issue's source Measurable, a Score's Measurable, and the meeting an Issue was solved in or a To-Do was created in belong to the same team (composite FKs on `(team_id, id)`). |
| PLAT-7 | Stack: Next.js + TypeScript + shadcn/ui + Tailwind; FastAPI; Postgres. |

### Identity and authorization (AUTH)
| ID | Requirement |
|---|---|
| AUTH-1 | Sign in through a seeded user switcher or a simple login (no sign-up). |
| AUTH-2 | The header team switcher lists the user's teams. Admins see every team. |
| AUTH-3 | A team the user can't access returns an error, **even by guessed id**. This includes sub-resource ids (issue, to-do, measurable, meeting) and the real-time channel. |
| AUTH-4 | Role rules are enforced **on the server**. **Admin**: everything, in every team. **Team Member**: read and write in own teams; start, facilitate and rate meetings; can own items. **Observer**: read own teams and join meetings; cannot write, facilitate, rate, or own anything. |
| AUTH-5 | All inputs are validated at the API (types, lengths, enums, ranges, and ids that belong to the team). |

### Team page: Scorecard (SC)
| ID | Requirement |
|---|---|
| SC-1 | Grid of Measurables × 13 weeks (including the current week). Each cell shows the score and status (on track / off track / pending). Names, owners, goals and units come from the seed. |
| SC-2 | Edit a score inline. Last save wins (lost-update protection is a bonus). |
| SC-3 | **Make it an Issue** on an off-track cell creates an Issue titled `"<Measurable name>, week of <Mon D>"` (seed format, e.g. `New deals closed, week of Nov 2`), owned by the clicking user and linked to (measurable, week). If an unsolved linked Issue already exists, it is returned instead. This must hold under concurrent clicks (RULE-8). |

### Team page: Issues (IS)
| ID | Requirement |
|---|---|
| IS-1 | Unsolved Issues in Issue order (RULE-6), showing title, owner, priority, created time, and source Measurable and week. |
| IS-2 | Solved Issues can be viewed separately, with solved time and note. |
| IS-3 | Create: title is required, priority is optional, and the owner is the creator. |
| IS-4 | Set priority (1–5, or clear it). |
| IS-5 | Solve with a required note. |
| IS-6 | Add a To-Do from an Issue: title, owner chosen from the team's Admins and Team Members (INT-6: plus any Admin), due today + 7 days, linked to the Issue. This must also work on a just-solved Issue (seed: t20 was created after i7 was solved). |

### Team page: To-Dos (TD) and Rocks (RK)
| ID | Requirement |
|---|---|
| TD-1 | Show title, owner, due date, done time and source Issue. Overdue To-Dos are flagged (RULE-3). |
| TD-2 | Show the last closed week's completion rate (RULE-2). |
| TD-3 | Mark done, or undo. |
| RK-1 | Current quarter's Rocks with owner, status (RULE-4) and progress (RULE-5). Each Rock expands to list its Milestones (due date, done or not). Read-only. |

### Meeting page (MT)
| ID | Requirement |
|---|---|
| MT-1 | Layout: agenda (Scorecard 5 min, IDS 60 min, Conclude 10 min), section timer, attendees. |
| MT-2 | An Admin or Team Member starts the meeting and becomes the facilitator. **One active meeting per team.** |
| MT-3 | Anyone who can read the team can join, including Observers. |
| MT-4 | Only the facilitator advances or ends the meeting, at any time. No facilitator handoff. |
| MT-5 | The **server owns the timer**. An overrun section shows as over time and does **not** auto-advance. |
| MT-6 | Every attendee sees the same section and timer. Changes (section, attendees, ratings, scores, Issues, To-Dos) reach all attendees within about 1 second. |
| MT-7 | Late joins, refreshes and reconnects (facilitator included) get the current state. |
| MT-8 | In Conclude, each attending Admin or Team Member rates 1–10 and can change the rating until the meeting ends. |
| MT-9 | When the meeting ends, attendees see the summary: Measurable statuses for the last closed week, Issues solved and To-Dos created during the meeting, attendees, and rating (RULE-7). The API returns any ended meeting's summary, including the 2 seeded ones. Past summaries must stay unchanged after later edits (only needs describing; see DOC-2). |
| MT-10 | Scorecard and IDS reuse the Team page sections with all their actions. Conclude shows the meeting's new To-Dos and the ratings. |

### Business rules (RULE). These have exact answers and are checked against an answer key.
| ID | Rule | Edge cases |
|---|---|---|
| RULE-1 | Measurable status: compare the score with the goal (`at_least`, `at_most`, `between` [min, max], `exactly`). | Boundaries are on track. A closed week with no score is off track. The current week with no score is pending. The current week *with* a score is evaluated. |
| RULE-2 | To-Do completion for week W = (due in W and done by the end of W) ÷ (due in W). Target is 90%. | Exactly 90% meets the target (compare the exact ratio). Done after the due week counts as not done. Zero due → `null`. The "end of W" is a local-time boundary (DST!). |
| RULE-3 | Overdue: not done and due date < today. | Due today is not overdue. |
| RULE-4 | Rock status: `complete` if seeded complete; `off_track` if seeded off-track or any unfinished Milestone is past due; otherwise `on_track`. | A Milestone due today is not past due. No Milestones → seeded status only. |
| RULE-5 | Rock progress = done Milestones ÷ all Milestones, as a whole percent, half up. | No Milestones → 0%, or 100% if complete. |
| RULE-6 | Issue order: priority 5 → 1, then oldest first. | No priority comes last. Ties → id (INT-7). |
| RULE-7 | Meeting rating = average of submitted ratings, one decimal, half up. | Non-raters are excluded. No ratings → `null`. |
| RULE-8 | Make it an Issue never creates a duplicate unsolved Issue for a (measurable, week). | Two simultaneous clicks → one Issue. A solved linked Issue does not block a new one. |

### Rules report (REP)
| ID | Requirement |
|---|---|
| REP-1 | One documented command prints the README-format JSON for the current `APP_NOW` on a freshly seeded database. Every value is computed from data, because it will be run at other dates. It includes every team; every Measurable × the 13 weeks; every week in `todo_completion` (`null` if nothing is due); id lists sorted as plain strings except `issue_order`; ended meetings only. |
| REP-2 | Its output is committed as `rules_report.json`. |

### Tests (TEST)
| ID | Requirement |
|---|---|
| TEST-1 | Rule tests: every RULE, with at least one boundary case each. |
| TEST-2 | API tests: a Team Member reading another team is refused; an Observer write is refused; concurrent Make it an Issue returns one Issue. |
| TEST-3 | End-to-end: one Playwright test with two browsers, where the facilitator advances the agenda and the second browser follows. |
| TEST-4 | The whole suite runs unattended from one documented command, against the seed data and a fixed clock. |
| TEST-5 | A short note on fixture and clock strategy, plus one committed failure artifact (for example a Playwright trace). |

### Documentation and delivery (DOC)
| ID | Requirement |
|---|---|
| DOC-1 | README of **2 pages or less**: setup, test command, assumptions (INT-*), known limitations, and which AI tools were used and where. |
| DOC-2 | A **one-page** decision record covering: the data model including Issue/To-Do source links; API design; real-time transport and how meeting state is owned and recovered; how Make it an Issue stays duplicate-free; how past summaries stay unchanged. |
| DOC-3 | A video of up to 7 minutes: the core journey with two browsers in one meeting, plus the main decisions. |
| DOC-4 | Public repo; every link opens without requesting access. |

### Bonus (only once the core is green)
| ID | Requirement |
|---|---|
| BONUS-1 | Make it an Issue from an off-track Rock or an overdue To-Do, with the same no-duplicates rule. |
| BONUS-2 | Lost-update protection for scores and Issue priority. |
| BONUS-3 | Audit trail. |
| BONUS-4 | A note on supporting 1,000 companies. |

**Out of scope:** sign-up, email, billing, integrations, Private To-Dos, Long-Term Issues, CRUD of teams/users/Measurables/Rocks, meeting history page, dashed-link features other than BONUS-1.

## 4. Interpretations (INT). Our calls where the brief is silent.

| ID | Decision | Why |
|---|---|---|
| INT-1 | "During the meeting" means **the records linked to the meeting**, for every meeting. An Issue solved or a To-Do created while the team has an active meeting stores that meeting's id (`solved_in_meeting_id` / `created_in_meeting_id`), written after locking the meeting row `FOR SHARE` and only then reading the clock. seed.json has no links, only timestamps, so the seed stores them for the seeded meetings: a seed record of the same team timestamped in an ended seeded meeting's `[started_at, ended_at]` (closed) is linked to it (RT-23e). A record linked to another meeting, or to none, never counts. | Links are the only definition that is right for meetings the app runs (back-to-back meetings in the same second must not share records; a solve that loses the race with `end` must not appear in a later `GET …/summary` but not in the `end` response). Deriving the seeded meetings' links from their windows reproduces the seeded summaries exactly, without a second rule. (Until migration 0003 the seeded meetings used the window at read time behind a `links_recorded` flag.) |
| INT-2 | Report at other dates is "as of now": records created after `now` don't exist; `done_at` or `solved_at` after `now` count as not done or not solved; only meetings with `ended_at <= now` are included. Milestone `done` and scores have no timestamps, so they are used as-is. | Values must be computable at any date; this is the only consistent reading. |
| INT-3 | `scorecard_week` of a meeting = the week before the week containing `started_at` (local). | Matches "last closed week" at meeting time. |
| INT-4 | The live clock: now = `base_instant` + (wall time − `wall_anchor`). The anchor is **one database row**, shared by every API process. Every `docker compose up` re-anchors it to `APP_NOW` (the one-shot seed service runs `--anchor-clock`), so a fresh launch always starts at the seed's now; an API restart alone keeps it, so a meeting in progress survives. Tests and the rules report pin it exactly. The test-only endpoints (only when `APP_ENV=test`) reset or advance it and broadcast a time-sync so clients recompute their offset. | A frozen clock would freeze timers and give every new record the same timestamp. A per-process clock would rewind on restart (making `section_started_at` lie in the future and breaking "oldest first") and drift between workers. |
| INT-5 | A Complete Rock *with* Milestones gets its progress from the Milestones; the 100% case applies only to Rocks with no Milestones. | Literal reading of RULE-5. The seed has no counter-example. |
| INT-6 | Allowed owners of a team's To-Dos and Issues = that team's members with role Admin or Team Member, **plus any Admin**. Observers and members of other teams are never owners. The To-Do owner picker lists the team's Admin/Team Member members plus any Admins. | Brief 2.4: an Admin can do "everything a Team Member can, in every team", including owning, and an Issue's owner is its creator. u1 is a member of Leadership only but must be able to create an Issue in Sales. |
| INT-7 | Issue order ties (same priority and `created_at`) break by id. | Deterministic. |
| INT-8 | Inaccessible team or resource → **404** (does not reveal existence). A known resource with a forbidden action → **403**. | Standard IDOR hygiene. |
| INT-9 | Scores can be edited for any of the 13 shown weeks, but not future weeks. | Supports catching up on missed weeks. |
| INT-10 | Only one rating per (meeting, user). Rating is accepted only while the meeting is in Conclude. | "In Conclude … can change it until the end." |
| INT-11 | Starting a meeting while one is active for the team returns the active meeting (409, with its id), and the client then joins it. | One active meeting per team. |
| INT-12 | The rules report's `rocks` lists **every Rock of the team, whatever its quarter**, judged at today. The Team page (RK-1) still shows only the current quarter's Rocks. At a 2027-Q1 date the report still lists r1..r7. | The starter README's report format puts no quarter limit on `rocks` (it limits only the Scorecard to 13 weeks) and asks for "every computed value"; 2.5's "current quarter's Rocks" describes the Team page. An answer key that lists every Rock loses nothing to a report that lists them all, but everything to `{}`. (Changed from "current quarter only" on review.) |
| INT-13 | The rules report is **as of now** (INT-2) rather than "seed as-is". The two readings differ only for an `APP_NOW` earlier than a record's timestamp (e.g. at 2026-11-02T05:30Z: mt2 and i5). An independent blind derivation chose "as-is" by default, so treat this as our most uncertain call. | Later dates are unaffected; earlier dates would otherwise report meetings that haven't happened. |
| INT-14 | CSRF rules for every POST/PUT/PATCH/DELETE, checked in middleware before authentication (so a refused write gets its 403/415, not 401, and writes nothing): **(a) origin:** refused with **403 `forbidden`** when an `Origin` header is present and is not exactly one of `allowed_origins` (no prefix/suffix matching; `null` is never allowed), or when a `Sec-Fetch-Site` header is present and is not `same-origin` or `none`. A request with neither header (curl, tests, server-to-server) passes this rule. **(b) media type:** refused with **415** when it carries a `Content-Type` other than `application/json`, or a body without any `Content-Type`. A request with **neither** a body nor a `Content-Type` (e.g. `POST …/meetings`, `…/join`, `…/end`) passes this rule. `allowed_origins` defaults to `http://localhost:3000`, `http://127.0.0.1:3000` (the compose stack); the test and native stacks set `http://localhost:3001`, `http://127.0.0.1:3001` through `ALLOWED_ORIGINS`, so the default never trusts the test port. | SameSite=Lax treats every port of `localhost` as the same site, so a page on `http://localhost:4444` gets the cookie attached to a credentialed no-cors request, and a *bodiless* POST/DELETE passes (b); (a) closes that (API-11d). Browsers always send `Origin` on cross-origin POST/PUT/PATCH/DELETE and `Sec-Fetch-Site` on every request, so a browser-borne forgery always carries one of them. (b) stays as defence in depth: every cross-site form or no-cors request with a body has a non-JSON type (API-11c). Refusing before authentication reveals nothing. |
| INT-15 | Seed modes: plain `python -m app.seed` loads the seed only into a database that does not hold it yet (otherwise it leaves every data row alone, so it never overwrites edits and never resurrects rows a user deleted, e.g. a cleared score, DB-09f) and creates the clock anchor only if there is none; `--anchor-clock` does the same load-if-empty but always re-anchors the clock to `APP_NOW`; `--reset` truncates and reloads. Seeded meetings are stored ended, with `section = conclude` and `section_started_at = min(started_at + 65 min, ended_at)`; attendees' `joined_at` = `started_at`; ratings' `updated_at` = `ended_at`; `solved_in_meeting_id`/`created_in_meeting_id` are set from the seeded meetings' windows (INT-1). | DB-09/09d/09e/09f: rerunning must be safe and must not undo user changes and `--anchor-clock` must not touch data, while a fresh compose volume still needs data. The seed has no section or join times, so these are the least surprising values. |
| INT-16 | `PATCH …/todos/{id} {"done": true}` on a To-Do that is already done keeps its `done_at` (idempotent); only `{"done": false}` clears it, and a later `true` stamps the new server time. | The brief says only "mark done, or undo". Re-stamping on a repeated click (double click, retry, two attendees) could move an on-time completion past its due week and silently lower RULE-2's rate. |
| INT-17 | Writes assume the clock does not move backwards past stored timestamps. In production the clock only moves forward (INT-4); only the test clock can be set backwards, and then a write may disagree with the as-of-now reads (e.g. solve of an Issue whose stored solved_at is after now → 409). Reads and the rules report are always as of now. | The live clock is anchored in the database and only moves forward; making every write as-of-now aware would add complexity for a test-only situation. |
| INT-18 | A meeting's section timer stops when the meeting ends: for an ended meeting `section_elapsed_seconds` = `ended_at` − `section_started_at` (floored, never negative), and `over_time` compares that with the limit. For an active meeting it is the server clock's now − `section_started_at`. Seeded meetings therefore read mt1 Conclude 600 s (not over), mt2 Conclude 900 s (over). | The contract defines the timer only for the running meeting; a timer that keeps counting after the end would be meaningless and would make an ended meeting's state change over time. |
| INT-19 | The company time zone is one constant, **America/Chicago** (`COMPANY_TZ`), used by every week, day and quarter rule. `companies.timezone` is stored as seeded; the seed refuses a company in another zone and the API refuses to start on such a database (DB-09g, API-24b). | The product has one company. Threading a zone through every rule and the UI buys nothing for one company, while a silent mismatch between the stored zone and the code would make every week wrong; failing fast keeps them in step. |
| INT-20 | Priority can change only on an **unsolved** Issue; on a solved one `PATCH …/issues/{i}` is 409 (IS-4b). To-Dos can still be added to a solved Issue. | Priority orders the open list (RULE-6); a solved Issue has left it, so its priority is history. Follow-up To-Dos after solving are normal (the seed's t30 comes from solved i6). |
| INT-21 | Lost-update protection (BONUS-2) is **opt-in optimistic concurrency by expected previous value**. `PUT …/scores/{week}` takes an optional `expected` (same rules as `value`; `null` = "I saw an empty cell") and `PATCH …/issues/{i}` an optional `expected_priority` (1..5 or `null`). When the key is present the write applies only if the stored value still equals it (numeric comparison: `3` = `3.0`), checked by the write statement itself (`UPDATE/DELETE … WHERE value = :expected`, `INSERT … ON CONFLICT DO NOTHING` for an empty cell, `UPDATE … WHERE priority IS NOT DISTINCT FROM :expected AND solved_at IS NULL`), else **409 `conflict`** with the current Cell / Issue in `details.current`; nothing is written or broadcast. A write that applies but changes nothing (an empty cell cleared with `expected: null`) is not broadcast either. Without the key, last write wins as before (SC-2); the OpenAPI schema therefore gives both fields no `default`. A solved Issue keeps INT-20's 409 (its own message, `details: null`), whatever `expected_priority` says. The web client always sends the value the user was looking at when they started editing, except for a score of 10^11 or more, which a JS number cannot carry exactly (16 significant digits), where it falls back to last write wins. It sends one user's writes of a kind (scores, priorities) one at a time per team (a TanStack mutation scope), so a quick second edit, whose `expected` is the first edit's value, is not refused against the user's own first edit. | The brief makes this a bonus and SC-2 says "last save wins", so absent the field behaviour is unchanged (existing clients, the answer key). An expected value needs no version column and no migration, and it says exactly what the user saw; a compare-and-set in one statement leaves no window between the check and the write (API-55). Refusing rather than merging is right for a single number: the user decides with the current value on screen. |

## 5. Seed facts and planted traps

These are pinned by `tests/oracle/test_oracle.py`, and the full answer key is in `tests/fixtures/expected_rules_report.default.json`.

- **Users and teams**
  - u1 is the only Admin and is a member of Leadership only.
  - Observers: u5 (Leadership) and u7 (Sales).
  - u2 is on Leadership and Sales; u4 is on Leadership and Ops.
  - Sales has u2, u6 and u7; Ops has u4, u8 and u9.
- **t11** was done at `2026-11-02T05:30Z`. That is Sunday Nov 1, 23:30 CST, so it counts as done in week Oct 26. A fixed −5 offset or UTC dates get this wrong.
- **t28** was done at `11-09T05:59Z`, which is Sunday 23:59 local, so it counts as done on time. **t29** was done at `11-09T06:01Z`, which is Monday 00:01 local, so it counts as late. Together they put **week Nov 2 at exactly 9/10 = 90% (meets target)**.
- **r2** progress is 1/8 = 12.5% → **13**. **mt2** rating is 33/4 = 8.25 → **8.3**.
- **ms2** is due today and not done, so r1 stays on track. **ms5** was due yesterday and is not done, so r2 is off track despite its seeded status of on track.
- Boundary scores are on track: m2 = 3.0 (at most 3), m3 = 2.0 and 4 (between 2 and 4), m5 = 500 (at least 500). m5 has no score for Oct 19 or Nov 2 (both off track) but does have one for the current week Nov 9 (evaluated, so on track).
- **i5** is the open linked Issue for (m1, Nov 2), so Make it an Issue returns it. **i6** is the *solved* linked Issue for (m4, Oct 26), so a new Issue is created.
- **i4** has no priority, so it is last. The default Issue order is `i2, i1, i5, i3, i4`.
- Overdue To-Dos at the default now: `t12, t31` (t30 is due today, so it is not overdue).
- Meetings: mt1 has i7 solved and t20 created, rating 8.0. mt2 has i6 solved and t30 created, rating 8.3. Observer u5 attended both meetings and did not rate.
