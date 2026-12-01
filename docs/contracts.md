# Contracts

These are the interfaces the tests are written against. The app must implement them exactly; changing one means changing the tests in the same commit.
Requirement IDs refer to `docs/requirements.md`. Case IDs (RT, API, DB, E2E) refer to `docs/verification/`.

## 1. Conventions

- **Ids** are strings. Seed ids are kept (`u1`, `m1`, `t12`). New rows get server-generated ids that are unique and never collide with the seed (e.g. `i_<uuid>`). Clients must not assume a format.
- **Timestamps** in JSON are ISO 8601 UTC with a `Z` suffix, second precision: `2026-11-11T15:00:00Z`. Exception: `server_now` (in `MeetingState`, `hello`, `time_sync`) and `GET /api/clock` use **millisecond** precision (`2026-11-11T15:00:00.123Z`), so browsers can agree on timers to well under a second. The test-only clock endpoints echo `{"now"}` at second precision. Stored record timestamps (`created_at`, `solved_at`, `done_at`, `started_at`, …) are truncated to whole seconds when written, so ordering ties (API-32b) are decided by the documented tie-breaks. **Dates** are `YYYY-MM-DD` in company time.
- **Scores** are JSON numbers. The backend stores them as `numeric(16,4)`, and they round-trip without float noise (`3.0` → `3.0`, `4.5` → `4.5`). Input must be a finite JSON number (not a string, boolean, `NaN` or `Infinity`), with |value| < 10^12 and at most 4 decimal places, else 422 on `value` (whatever the exponent: `1e1000000` is a 422, never a 500). Trailing zeros past the 4th place are not precision and are accepted (`1.50000` is stored as 1.5).
- **Request bodies are strict**: unknown fields → 422 (Pydantic `extra="forbid"`), and no type coercion (`"12"` or `true` for a number → 422). Fields the server owns (`owner_id` on Issue create, `due_date`, `done_at`, `created_at`, `team_id`, `user_id`, `solved_at`) can never be set by a client.
- **Check order**: authentication (401), then team access (404, identical for "other team" and "doesn't exist"), then the resource inside the team (404), then role and position (403), then input (422), then state (409). So an Observer of another team gets 404, never 403 (INT-8).
- **Errors** always use one envelope:
  ```json
  {"error": {"code": "not_found", "message": "Team not found", "details": null}}
  ```

  | HTTP | `code` | When |
  |---|---|---|
  | 401 | `unauthenticated` | No or invalid session |
  | 403 | `forbidden` | The caller can see the team but this action isn't allowed for their role or position (Observer write, non-facilitator advance, non-attendee rating). Also a cross-origin write: a POST/PUT/PATCH/DELETE whose `Origin` is present and not in `allowed_origins`, or whose `Sec-Fetch-Site` is present and not `same-origin`/`none` (INT-14, API-11d), checked before authentication. |
  | 404 | `not_found` | The resource doesn't exist **or** is in a team the caller can't access (INT-8). The body is identical in both cases. |
  | 409 | `conflict` | State conflict (meeting already active, stale advance, rating outside Conclude, already solved, a stale `expected` score or priority: `details: {"current": …}`, INT-21) |
  | 415 | `unsupported_media_type` | A state-changing request (POST/PUT/PATCH/DELETE) with a `Content-Type` other than `application/json`, or with a body but no `Content-Type` (INT-14). A bodiless request with no `Content-Type` is accepted. Checked before authentication. |
  | 422 | `validation_error` | Invalid input. `details` is a list of `{field, message}` |

  Unmatched routes also return the envelope with `not_found` (a global 404 handler).

- **Concurrency**: every state change is safe under concurrent identical requests. Make it an Issue and meeting start: exactly one 201, the rest 200 or 409 (as specified). Advance with the same `from_section`: exactly one 200, the rest 409. Solve: exactly one 200, the rest 409, and the winner's note is kept. Rating: an upsert, one row per (meeting, user). Join: idempotent, one attendee row. Score or priority writes with the same `expected`/`expected_priority`: exactly one 200, the rest 409 (INT-21, API-55). None of these may return 500.

## 2. Domain functions (pure; unit-tested by RT-*)

Import paths are part of the contract. All functions are pure: no database, no clock. They take `now`, `today` and `tz` as arguments.

### `app/domain/time.py`
```python
COMPANY_TZ: ZoneInfo                       # ZoneInfo("America/Chicago")
def local_date(instant: datetime, tz: ZoneInfo = COMPANY_TZ) -> date        # naive datetime -> ValueError
    # (so do today / week_of / current_week / last_closed_week / scorecard_weeks)
def today(now: datetime, tz: ZoneInfo = COMPANY_TZ) -> date                  # == local_date(now)
def week_start_of(d: date) -> date                                           # Monday of d's week
def week_of(instant: datetime, tz: ZoneInfo = COMPANY_TZ) -> date            # week_start_of(local_date(instant))
def week_bounds(week_start: date, tz: ZoneInfo = COMPANY_TZ) -> tuple[datetime, datetime]
    # UTC-aware [start, end): local Monday 00:00 of week_start, local Monday 00:00 of the next week.
    # Non-Monday week_start -> ValueError
def current_week(now: datetime, tz: ZoneInfo = COMPANY_TZ) -> date
def last_closed_week(now: datetime, tz: ZoneInfo = COMPANY_TZ) -> date       # current_week - 7 days
def scorecard_weeks(now: datetime, tz: ZoneInfo = COMPANY_TZ, count: int = 13) -> list[date]  # ascending, ends with current week
def quarter_of(d: date) -> str                                               # "2026-Q4"
```

### `app/domain/rounding.py`
```python
def round_half_up(value: Decimal | int | str, places: int = 0) -> Decimal    # float input -> TypeError;
    # result is quantized to exactly `places` decimals: round_half_up(8, 1) == Decimal("8.0")
def percent(numerator: int, denominator: int) -> int                         # half up; denominator <= 0 -> ValueError
```

### `app/domain/rules.py`
```python
Status = Literal["on_track", "off_track", "pending"]
RockStatus = Literal["on_track", "off_track", "complete"]

@dataclass(frozen=True)
class Goal:
    type: Literal["at_least", "at_most", "between", "exactly"]
    value: Decimal | None = None      # at_least / at_most / exactly
    min: Decimal | None = None        # between
    max: Decimal | None = None        # between

def measurable_status(goal: Goal, score: Decimal | None, week: date, current_week: date) -> Status
    # score None: week < current_week -> off_track; week >= current_week -> pending
    # score set: compare (boundaries inclusive) regardless of week

@dataclass(frozen=True)
class TodoFacts:
    id: str
    due_date: date
    done_at: datetime | None          # UTC-aware; the caller has already applied as-of-now (INT-2)

@dataclass(frozen=True)
class Completion:
    due: int
    done: int
    rate_percent: int
    meets_target: bool                # exact ratio >= 0.9

def todo_completion(todos: Iterable[TodoFacts], week: date, tz: ZoneInfo = COMPANY_TZ) -> Completion | None
    # due in week = week <= due_date <= week + 6 days; done = done_at local date <= week's Sunday; none due -> None
def is_overdue(due_date: date, done_at: datetime | None, today: date) -> bool

@dataclass(frozen=True)
class MilestoneFacts:
    due_date: date
    done: bool

def rock_status(seeded_status: RockStatus, milestones: Sequence[MilestoneFacts], today: date) -> RockStatus
def rock_progress(status: RockStatus, milestones: Sequence[MilestoneFacts]) -> int
    # status is the value rock_status returned

@dataclass(frozen=True)
class IssueFacts:
    id: str
    priority: int | None
    created_at: datetime

def issue_order(issues: Iterable[IssueFacts]) -> list[IssueFacts]    # 5..1, then None; oldest first; id tie-break
def meeting_rating(ratings: Iterable[int]) -> Decimal | None           # quantized to one decimal, half up; empty -> None
def make_issue_title(measurable_name: str, week_start: date) -> str    # "New deals closed, week of Nov 2"
```

### `app/rules_report.py`
```python
def build_report(now: datetime) -> dict    # reads the configured database; README format; as-of-now (INT-2)
# CLI: `python -m app.rules_report` prints build_report(APP_NOW) as JSON (indent 2) to stdout.
#      `--reseed` reports on a freshly seeded database (the brief's wording): it reloads the seed and builds
#      the report in one transaction that is rolled back, so the database's data and clock are unchanged.
```

### `app/seed.py`
`python -m app.seed` loads `seed.json` into a database that does not hold it yet and otherwise changes nothing, so it is idempotent (DB-09) and never resurrects deleted rows (DB-09f); it leaves an existing clock anchor alone (DB-09d). `--anchor-clock` additionally re-anchors the clock to `APP_NOW` without touching data (DB-09e). `--reset` truncates and reloads (including `sessions`, so everyone signs in again), and also re-anchors (DB-09c). `docker-compose.yml` runs the seed as a one-shot `seed` service with `--anchor-clock`, and `api` declares `depends_on: seed: condition: service_completed_successfully`, so every `docker compose up` starts at `APP_NOW`, while `docker compose restart api` keeps the running clock (API-21b). See INT-4.

### `app/main.py`
`create_app(settings: Settings | None = None) -> FastAPI`, with `app.config.Settings` (pydantic-settings; fields include `app_env`, `database_url`, `app_now`, `session_secret`, `allowed_origins`). **`app_env` defaults to `"production"`**. Routes under `/api/__test__` are mounted only when `app_env == "test"` (API-24), and `docker-compose.yml` never sets `APP_ENV=test` (PLAT-1a).

`DATABASE_URL` is a libpq URL (`postgresql://…`). The app adds the SQLAlchemy driver itself (`postgresql+psycopg://`), so the same value works for psycopg in tests and SQLAlchemy in the app.

## 3. Database schema (names used by the DB-* tests)

Table and column names are fixed. Constraint names are free. **Every listed column is NOT NULL unless marked "null"** (DB-20). Columns not listed are allowed, but must be nullable or have a server default (the DB-* tests insert only the listed columns). The schema is created only by Alembic migrations, which must downgrade cleanly and have no autogenerate drift (DB-21).

| Table | Columns (constraints) |
|---|---|
| `companies` | `id` PK, `name`, `timezone` |
| `teams` | `id` PK, `company_id` FK, `name` |
| `users` | `id` PK, `name`, `email` unique, `role` ∈ {`admin`,`team_member`,`observer`} |
| `memberships` | `user_id` FK, `team_id` FK, PK(user_id, team_id) |
| `measurables` | `id` PK, `team_id` FK, `name`, `owner_id` FK users, `unit`, `goal_type` ∈ {`at_least`,`at_most`,`between`,`exactly`}, `goal_value` numeric null, `goal_min` numeric null, `goal_max` numeric null; check that the goal columns match `goal_type`; UNIQUE(team_id, id) |
| `scores` | `measurable_id` FK, `week_start` date (**check: ISO day-of-week = 1**), `value` numeric not null; PK(measurable_id, week_start) |
| `rocks` | `id` PK, `team_id` FK, `title`, `owner_id` FK, `quarter` text (`YYYY-Qn`), `status` ∈ {`on_track`,`off_track`,`complete`} |
| `milestones` | `id` PK, `rock_id` FK, `title`, `due_date` date, `done` bool |
| `issues` | `id` PK, `team_id` FK, `title` (non-blank), `owner_id` FK, `priority` int null **check 1..5**, `created_at` timestamptz, `solved_at` timestamptz null, `resolution_note` text null (**check: solved_at and non-blank note both null or both set**), `source_measurable_id` null, `source_week_start` date null (both or neither), `solved_in_meeting_id` null, **FK (team_id, solved_in_meeting_id) → meetings(team_id, id)**; UNIQUE(team_id, id); **FK (team_id, source_measurable_id) → measurables(team_id, id)**; **partial UNIQUE(source_measurable_id, source_week_start) WHERE solved_at IS NULL** |
| `todos` | `id` PK, `team_id` FK, `title` non-blank, `owner_id` FK, `due_date` date, `done_at` timestamptz null, `created_at` timestamptz, `source_issue_id` null, `created_in_meeting_id` null, **FK (team_id, created_in_meeting_id) → meetings(team_id, id)**; **FK (team_id, source_issue_id) → issues(team_id, id)** |
| `meetings` | `id` PK, `team_id` FK, `facilitator_id` FK, `started_at`, `ended_at` null, `section` ∈ {`scorecard`,`ids`,`conclude`}, `section_started_at`; check ended_at ≥ started_at; **partial UNIQUE(team_id) WHERE ended_at IS NULL**; UNIQUE(team_id, id). |
| `meeting_attendees` | `meeting_id` FK, `user_id` FK, `joined_at`; PK(meeting_id, user_id) |
| `meeting_ratings` | `meeting_id` FK, `user_id` FK, `rating` int **check 1..10**, `updated_at`; **PK(meeting_id, user_id)**; FK (meeting_id, user_id) → `meeting_attendees` (only attendees rate) |
| *role triggers* | Migration 0002: `measurables`, `rocks`, `issues`, `todos` owners, the `meetings` facilitator and the `meeting_ratings` rater must be an Admin or a Team Member of the row's team, else `check_violation` (DB-22). A missing user or team is left to the FKs. |
| `app_clock` | `id` PK check (id = 1), `base_instant` timestamptz, `wall_anchor` timestamptz (INT-4) |
| `sessions` | `id` PK (random, at least 128 bits, stored hashed or as is), `user_id` FK, `created_at`, `revoked_at` timestamptz null. `seq` bigint identity (sign-in order). The `l10_session` cookie carries the session id; sign-out revokes it, so replaying the old cookie gives 401. A session expires 30 days after sign-in (application clock); sign-in keeps each user's newest 20 sessions and deletes older and expired ones (API-10e/f). |

## 4. REST API

All routes are under `/api` and need a session unless marked *public*. `{t}` is a team id. Team-scoped routes resolve `{t}` and every sub-resource **within the caller's accessible teams** (Admins: all teams; others: their memberships). Anything else is 404.

### Session and identity
| Method and path | Body | Response |
|---|---|---|
| `GET /api/health` *public* | | `{"status":"ok"}` |
| `GET /api/clock` *public* | | `{"now": ts}` (server clock, INT-4) |
| `GET /api/users` *public* (user switcher) | | `[{"id","name","role"}]` sorted by id |
| `POST /api/session` *public* | `{"user_id"}` | 200 `{"id","name","role"}`, and sets an HttpOnly, SameSite=Lax cookie `l10_session`. Unknown user → 422, no cookie |
| `DELETE /api/session` | | 204, cookie cleared |
| `GET /api/agenda` | | `[{"section","title","minutes"}]`: the Level 10 agenda (the same list a MeetingState carries), for screens without a running meeting |
| `GET /api/me` | | `{"id","name","role","teams":[{"id","name"}]}` (teams sorted by name) |
| `GET /api/teams` | | `[{"id","name"}]` the caller can access, sorted by name (AUTH-2) |
| `GET /api/teams/{t}` | | `{"id","name","members":[{"id","name","role"}],"owner_candidates":[{"id","name"}]}`. `members` is sorted by id; `owner_candidates` follows INT-6 and is sorted by name. |

### Scorecard (SC)
| Method and path | Body | Response |
|---|---|---|
| `GET /api/teams/{t}/scorecard` | | `Scorecard` |
| `PUT /api/teams/{t}/measurables/{m}/scores/{week}` | `{"value": number \| null, "expected"?: number \| null}` | 200 `Cell`. `null` clears the score. The week must be a Monday within the 13-week window, else 422. `expected` (optional, INT-21): the score the client saw, same rules as `value`, `null` = empty cell. If present and the stored score differs (numeric comparison), **409** `conflict`, `details: {"current": Cell}`, nothing written. Absent: last write wins. |
| `POST /api/teams/{t}/measurables/{m}/scores/{week}/issue` | | **201** `Issue` (created) or **200** `Issue` (existing unsolved one). The week must be a Monday within the 13-week window and the cell must be off_track, else 422 (API-06). |

```
Scorecard = {"weeks": [date x13 ascending], "current_week": date, "last_closed_week": date,
             "measurables": [{"id","name","unit","owner":{"id","name"},
                              "goal":{"type","value"?,"min"?,"max"?},
                              "cells":[Cell x13, same order as weeks]}]}   # measurables sorted by id
Cell      = {"measurable_id","week_start": date, "value": number|null, "status": Status}
```

### Issues (IS)
| Method and path | Body | Response |
|---|---|---|
| `GET /api/teams/{t}/issues?status=unsolved` (default) | | `[Issue]` in **Issue order** (RULE-6) |
| `GET /api/teams/{t}/issues?status=solved` | | `[Issue]`, most recently solved first (ties: id ascending) |
| `POST /api/teams/{t}/issues` | `{"title", "priority"?: 1..5\|null}` | 201 `Issue`; the owner is the caller (any other field → 422) |
| `PATCH /api/teams/{t}/issues/{i}` | `{"priority": 1..5\|null, "expected_priority"?: 1..5\|null}` | 200 `Issue`. A solved Issue → 409 (its priority is history; `details: null`). `expected_priority` (optional, INT-21): the priority the client saw; if present and the stored one differs, **409** `conflict`, `details: {"current": Issue}`, nothing written. Absent: last write wins. |
| `POST /api/teams/{t}/issues/{i}/solve` | `{"note"}` (non-blank) | 200 `Issue`. Already solved → 409 |
| `POST /api/teams/{t}/issues/{i}/todos` | `{"title", "owner_id"}` | 201 `Todo`: due = today + 7, `source_issue` = this Issue. Allowed on solved Issues. |

```
Issue = {"id","team_id","title","owner":{"id","name"},"priority": int|null,"created_at": ts,
         "solved_at": ts|null,"resolution_note": str|null,
         "source": {"measurable_id","measurable_name","week_start": date} | null}
```
Titles and notes: trimmed, 1–200 and 1–2000 characters.

### To-Dos (TD)
| Method and path | Body | Response |
|---|---|---|
| `GET /api/teams/{t}/todos` | | `{"todos":[Todo], "last_closed_week": date, "completion": Completion\|null}`. The todos are sorted by due_date, then created_at, then id. |
| `PATCH /api/teams/{t}/todos/{id}` | `{"done": bool}` | 200 `Todo` (`done_at` = server now, or null) |

```
Todo       = {"id","team_id","title","owner":{"id","name"},"due_date": date,"done_at": ts|null,
              "created_at": ts,"overdue": bool,"source_issue": {"id","title"} | null}
Completion = {"due","done","rate_percent","meets_target"}
```

### Rocks (RK)
`GET /api/teams/{t}/rocks` → `[Rock]` for the current quarter, sorted by id.
```
Rock = {"id","title","owner":{"id","name"},"quarter","status": RockStatus,"progress_percent": int,
        "milestones":[{"id","title","due_date","done"}]}   # milestones sorted by due_date, id
```

### Meetings (MT)
| Method and path | Body | Response |
|---|---|---|
| `GET /api/teams/{t}/meetings/active` | | `{"meeting": MeetingState \| null}` |
| `GET /api/teams/{t}/meetings/last-summary` | | `{"summary": Summary \| null}`: the team's meeting with the latest `ended_at <= now` (ties: highest id), so the summary stays reachable after a refresh |
| `POST /api/teams/{t}/meetings` | | 201 `MeetingState`. The caller is facilitator and first attendee. If one is already active: 409 with `details: {"meeting_id"}`. Observer → 403. |
| `POST /api/teams/{t}/meetings/{mt}/join` | | 200 `MeetingState`. Idempotent; Observers allowed. Ended meeting → 409. |
| `POST /api/teams/{t}/meetings/{mt}/advance` | `{"from_section"}` | 200 `MeetingState`. Only the facilitator (else 403). `from_section` not a section name → 422; ≠ current → 409 (stale or replayed; API-23). From `conclude` → 409. |
| `PUT /api/teams/{t}/meetings/{mt}/rating` | `{"rating": 1..10}` | 200 `MeetingState`. Only attending Admins or Team Members (else 403). Only in Conclude, and only while active (else 409). |
| `POST /api/teams/{t}/meetings/{mt}/end` | | 200 `Summary`. Only the facilitator (else 403). Already ended → 409. |
| `GET /api/teams/{t}/meetings/{mt}` | | `MeetingState` (active or ended) |
| `GET /api/teams/{t}/meetings/{mt}/summary` | | `Summary` for an ended meeting (including seeded mt1/mt2). Active → 409. |

```
MeetingState = {"id","team_id","status": "active"|"ended","facilitator":{"id","name"},
  "started_at": ts,"ended_at": ts|null,"section": "scorecard"|"ids"|"conclude",
  "section_started_at": ts,"section_limit_seconds": int,
  "section_elapsed_seconds": int (>= 0),          # server now - section_started_at; for an ended meeting
                                                  # it stops at ended_at (INT-18)
  "over_time": bool,                              # section_elapsed_seconds > section_limit_seconds (equal is not over)
  "server_now": ts,
  "agenda":[{"section":"scorecard","title":"Scorecard","minutes":5},
            {"section":"ids","title":"IDS","minutes":60},
            {"section":"conclude","title":"Conclude","minutes":10}],
  "attendees":[{"id","name","role"}],            # sorted by id
  "ratings":[{"user_id","rating"}],               # sorted by user_id
  "average_rating": number|null,                  # one decimal (RULE-7)
  "scorecard_week": date,                         # last closed week at start (INT-3)
  "issues_solved":[Issue],"todos_created":[Todo]} # during this meeting (INT-1)
Summary = {"meeting_id","team_id","started_at","ended_at","scorecard_week",
  "measurable_status": {measurable_id: Status},   # same keys and values as the rules report
  "issues_solved":[issue_id],"todos_created":[todo_id],"attendee_ids":[user_id],  # sorted as plain strings
  "rating": number|null,
  "measurables":[{"id","name","status"}],"issues":[{"id","title"}],
  "todos":[{"id","title","owner":{"id","name"}}],"attendees":[{"id","name"}]}   # object lists sorted by id
```

### Real-time: `WS /api/teams/{t}/ws`
- **Handshake:**
  - The `l10_session` cookie is required. Without it the socket is closed with **4401**.
  - The team must be accessible. Otherwise it closes with **4404**.
  - An `Origin` that is present but not in `allowed_origins` (exact match, no prefix matching) closes with **4403**. A missing `Origin` is accepted: browsers always send it, so cross-site WebSocket hijacking needs a present, foreign Origin; a non-browser client has to hold a valid session cookie anyway.
  - A session revoked (sign-out, re-sign-in) or a test reset while the handshake was in flight closes with **4401**, like a revocation after connecting.
  - A session may hold at most **8** open sockets (across its teams); the next one closes with **4429** (try again after closing another tab). Client frames larger than 4 KiB are refused by the server (uvicorn `--ws-max-size 4096`).
- **Server → client:**
  - `{"type":"hello","server_now","meeting": MeetingState|null}` immediately on connect. This is the snapshot.
  - `{"type":"meeting","meeting": MeetingState}` after every committed meeting change, **and** after any data change that alters an active meeting's `issues_solved`, `todos_created` or `ratings` (so Conclude stays live, API-49b).
  - `{"type":"invalidate","resources":["scorecard"|"issues"|"todos"|"rocks", …]}` after every committed data change in the team.
  - `{"type":"time_sync","server_now"}` after a test clock change.
  - Every message is sent **after** the transaction commits: a client that refetches on receipt sees the change (API-50b). A dead or slow socket never blocks delivery to the others (API-49c).
- **Client → server:** only `{"type":"ping"}` (answered with `{"type":"pong"}`). Anything else gets `{"type":"error","code":"unsupported"}` and changes nothing. All actions go through REST, so all authorization lives in one place.

### Test-only (mounted only when `APP_ENV=test`)
| Method and path | Body | Response |
|---|---|---|
| `POST /api/__test__/reset` | `{"now"?: ts}` | 204. Reloads the seed (clearing sessions) and pins the clock to `now` (default `2026-11-11T15:00:00Z`). |
| `POST /api/__test__/clock` | `{"now": ts}` | 200 `{"now"}`, and broadcasts `time_sync` |
| `POST /api/__test__/clock/advance` | `{"seconds": int >= 0}` | 200 `{"now"}`, and broadcasts `time_sync` |

## 5. Frontend

### Routes
| Route | Page |
|---|---|
| `/` | Sign in: heading **"Sign in"**, one button per seeded user, named by the user's name. After sign-in, it redirects to the first team's page. |
| `/teams/[teamId]` | Team page: four sections with headings **Scorecard, Issues, To-Dos, Rocks**, and a link **"Meeting"** |
| `/teams/[teamId]/meeting` | Meeting page |
| No access or unknown team | Page with heading **"Team not found"** and no team data |

The header is a `banner` landmark and shows the signed-in user's name, `team-switcher` (a native `<select>` labelled **"Team"**, one option per accessible team) and a **"Sign out"** button. The browser calls the API on the same origin (`/api/*` is proxied to FastAPI).

### Accessible names (used by E2E-*; the `data-testid` list is in `docs/verification/e2e-spec-list.md`)
| Control | Accessible name / text |
|---|---|
| Goal | `measurable-goal-{id}` with text exactly **"≥ {value}"**, **"≤ {value}"**, **"{min}–{max}"** (en dash) or **"= {value}"**. Numbers use JavaScript's default formatting (`3.0` shows as `3`). |
| Make it an Issue result | A `role="status"` message: **"Issue created: {title}"** for a new Issue, or **"Existing Issue: {title}"** when the open one is returned. That row also gets `data-highlighted="true"`. |
| Errors | A server refusal (409/422/403) is shown in a `role="alert"` element with the server's message, and any optimistic change is rolled back. A stale score or priority (409, INT-21) then shows the server's current value (E2E-35, E2E-35b). |
| Scorecard grid | A `table`: one `columnheader` per week named **"{Mon D}"** (e.g. "Aug 17" … "Nov 9"), one `row` per Measurable showing name, owner, goal and unit. In the meeting Scorecard section, the last closed week's column header has `aria-current="date"`. |
| Dates | Displayed as **"{Mon D}"** (e.g. due "Nov 18"); year and time of day are optional extras. |
| Connection | `connection-status` is rendered on both the team page and the meeting page. |
| Score cell editor | Activated by clicking anywhere in the cell except the Make it an Issue button. A textbox labelled **"Score for {Measurable name}, week of {Mon D}"**. Enter saves, Escape cancels. A save sends the value the cell showed when editing started as `expected` (INT-21). |
| Make it an Issue | A button in or next to an off-track cell, testid `make-issue-{m}-{week}`, named **"Make it an Issue: {Measurable name}, week of {Mon D}"** (starts with "Make it an Issue") |
| Create Issue | Textbox **"Issue title"**, select **"Priority"** (options "None", 1–5), button **"Add issue"**. Empty title shows **"Title is required"**. Inputs never truncate (no `maxlength` below the server limit); an over-long title shows a message containing **"200 characters"**. |
| Issue priority | Per row, a select labelled **"Priority"** (options "None", 1–5). A change sends the priority shown before it as `expected_priority` (INT-21). |
| Solve | Row button **"Solve"** opens a dialog with textbox **"Resolution note"** and button **"Solve issue"**. An empty note shows **"A note is required"**. An open dialog stays open (with its text) even if a real-time update removes the row; submitting then shows the server's 409 message in `role="alert"` (E2E-14b). |
| Solved view | Button **"Solved issues"** shows `solved-issues-list`; its rows reuse `issue-row-{id}` and follow the API order (most recently solved first) |
| Add To-Do | Row button **"Add To-Do"** opens a dialog with textbox **"To-Do title"**, select **"Owner"** (one option per owner candidate, labelled by name), and button **"Create To-Do"** |
| To-Do done | Checkbox **"Done: {To-Do title}"** |
| Overdue | Text **"Overdue"** in the row, testid `overdue-badge` |
| Completion widget | `todo-completion` shows **"{n}%"** with `data-meets-target="true\|false"`, or **"No To-Dos due"** |
| Rock | `rock-row-{id}` shows status text (**"On track" / "Off track" / "Complete"**, with `data-status`) and **"{n}%"**. Button **"Show milestones"** expands to `milestone-{id}` rows. |
| Attendees | `attendee-{userId}` chips; the facilitator's chip contains the word **"Facilitator"** |
| Meeting | Buttons **"Start meeting"** (`start-meeting`), **"Join meeting"** (`join-meeting`), **"Next section"** (`advance-section`), **"End meeting"** (`end-meeting`). Rating: a select labelled **"Your rating"** (`rating-input`, options 1–10). |
| Summary | `meeting-summary` contains `summary-scorecard-week`, `summary-measurable-{id}` (`data-status`), `summary-issue-{id}`, `summary-todo` rows, `summary-attendee-{userId}` and `summary-rating`, plus a link **"Back to team"** |

### Timers and CSRF
- The meeting timer and `data-elapsed-ms` re-render at least 4 times a second, so two browsers agree within 1 s (E2E-21, E2E-30).
- CSRF defence (INT-14): the session cookie is `SameSite=Lax`; every state-changing request whose `Origin` is present and not in `allowed_origins`, or whose `Sec-Fetch-Site` is present and not `same-origin`/`none`, → 403 (closes bodiless no-cors POST/DELETE from another localhost port, which is same-site); and every state-changing request with a body must have `Content-Type: application/json`; any other type → 415, even with an empty body. Same-origin requests need no extra header (the browser's own `Origin`/`Sec-Fetch-Site` pass).

### Test hook (only when built with `NEXT_PUBLIC_APP_ENV=test`)
`window.__l10Test = { dropRealtime(): void }` closes the open WebSocket as if the network dropped. The client must then reconnect and resnapshot exactly as it would after a real drop (used by E2E-30).

### Unit-tested helpers (`frontend/src/lib/`, Vitest; must run in the default `forks` pool, because FE-27/FE-30 change `process.env.TZ` at runtime)
```ts
// timer.ts
export function formatSectionTimer(elapsedSeconds: number, limitSeconds: number): { text: string; overTime: boolean }
//   elapsed <= limit -> "mm:ss" counting up (minutes may exceed 59: "61:05"), overTime false
//   elapsed >  limit -> "+mm:ss" of (elapsed - limit), overTime true
export function clockOffsetMs(serverNowIso: string, clientReceivedAtMs: number): number      // server - client
export function sectionElapsedSeconds(sectionStartedAtIso: string, offsetMs: number, clientNowMs: number): number
//   floor((clientNowMs + offsetMs - start) / 1000), never negative
// format.ts
export function weekLabel(weekStart: string): string                     // "2026-11-02" -> "Nov 2" (no TZ shift)
export function issueSourceLabel(source: { measurable_name: string; week_start: string }): string
//   "New deals closed · week of Nov 2"
export function formatPercent(rate: number | null): string               // 90 -> "90%", null -> "No To-Dos due"
```

## 6. Test harness environment

| Variable | Used by | Default |
|---|---|---|
| `API_URL` | Backend API tests (black-box over HTTP) | `http://localhost:8001` (test stack) |
| `DATABASE_URL` | DB tests, `build_report`, seed subprocess | `postgresql://l10:l10@localhost:5433/l10_test` (test stack) |
| `RESTART_API_CMD` | API-21b | `docker compose -p l10-verify -f docker-compose.yml -f docker-compose.test.yml restart api` |
| `WEB_URL` | Playwright `baseURL` | `http://localhost:3001` (test stack) |
| `WEB_ORIGIN` | WS origin checks (API-22) | `WEB_URL` |
