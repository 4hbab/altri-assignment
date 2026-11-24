# Handoff: L10 meeting app, from verification setup to implementation

Last updated at commit `1bf539d` on branch `ccr-d341c8c9-5tjwje`, repo `4hbab/altri-assignment`.

You are picking up a take-home assessment that is fully specified and fully tested, with **no application code yet**. Your job is to build the app until the existing test suite is green, then produce the remaining deliverables. Read this document top to bottom before touching code. It tells you what exists, what is decided, what is left, in what order, and the traps.

---

## 1. The assignment in one screen

- **What:** a "Senior AI-First Software Engineer" take-home. Build a working product modeled on **Ninety (EOS edition)**: one place per leadership team to track weekly numbers (**Measurables / Scorecard**), quarterly goals (**Rocks** with **Milestones**), tasks (**To-Dos**) and problems (**Issues**), and to run the weekly **Level 10 Meeting** live across browsers.
- **Effort budget in the brief:** 10–14 hours. "A solid core beats a wide, shaky one." Design and the ability to explain it are most of the grade.
- **Mandated stack:**
  - Next.js + TypeScript + shadcn/ui + Tailwind;
  - FastAPI;
  - Postgres with migrations;
  - `docker compose up` starts everything, with seed data loaded.
- **Grading weights:**

  | Area | Weight |
  |---|---|
  | Data model and API | 20% |
  | Real-time sync, concurrency, rule correctness (a **hidden answer key** checks the rules report) | 20% |
  | Usability | 15% |
  | Security | 15% |
  | Testing | 15% |
  | Frontend code quality | 10% |
  | Docs and video | 5% |

- **Deliverables** (the brief, Part 3). The candidate replies to an email with links:
  1. A public Git repo with a README of **2 pages or less**: setup, test command, assumptions, known limitations, which AI tools were used and where.
  2. The working app via `docker compose up`.
  3. A **rules report**: one documented command printing every computed value for a freshly seeded database as JSON, in the starter README's format. Its output is committed as `rules_report.json`. It will also be run at other dates.
  4. A **one-page decision record** covering: the data model including Issue/To-Do source links; API design; real-time transport and how meeting state is owned and recovered; how Make it an Issue stays duplicate-free under concurrency; how past meeting summaries would stay unchanged after later edits (describing is enough).
  5. A video of up to 7 minutes: the core journey with two browsers in one meeting, plus the main decisions. **The human records this, not you.**
  6. Tests run unattended from one documented command. Minimums:
     - rule tests for every rule with a boundary case;
     - API tests: cross-team read refused, Observer write refused, concurrent Make it an Issue returns one Issue;
     - one Playwright test with two browsers;
     - a note on fixture and clock strategy;
     - one committed failure artifact (a Playwright trace).
- **Original materials:** `docs/brief/` holds the brief exactly as received (`assessment-brief.docx`), a Markdown conversion (`assessment-brief.md`), the section 2.2 diagram, and the starter README with the report format (`starter-README.md`). **They win over every derived doc.** The user chose to commit them, knowing the repo will be public.

## 2. Status

| Area | State |
|---|---|
| Requirements analysis | ✅ `docs/requirements.md`: every requirement has an ID; 13 interpretations (INT-*); the seed traps |
| Interface contract | ✅ `docs/contracts.md`: domain function signatures, DB schema names, REST and WS API, error envelope, UI accessible names and testids, frontend helpers, env vars |
| Rules oracle and answer key | ✅ `tests/oracle/` plus `tests/fixtures/expected_rules_report.default.json`. Independently re-derived by a blind agent: identical at 10 dates |
| Test suites | ✅ written and **red by design** (no app yet). Counts in section 7. |
| Verification gate | ✅ `scripts/verify.sh` (stages oracle, backend, frontend, report, e2e) |
| Review agents | ✅ `.claude/agents/{implementor,code-reviewer,security-reviewer}.md`; vendored Cloudflare security-audit skill |
| Backend app (`backend/app/`) | ✅ steps 0–6 built, every slice reviewed (code + security) and fixed |
| Frontend app (`frontend/`) | ✅ step 7 built, reviewed and fixed |
| docker-compose.yml, docker-compose.test.yml, Dockerfiles, nginx | ✅ `docker compose up --wait` verified from a clean volume (all services healthy, both migrations, two-browser smoke on :3000, report via `exec`); `scripts/native-stack.sh` runs the same stack natively |
| rules_report.json, decision record, README, E2E-99 trace | ✅ committed |

**Running `scripts/verify.sh --strict` today** (native stack exports, see `scripts/native-stack.sh`): every stage PASS — oracle 11/11; backend ruff + mypy + 1114 pytest; frontend lint + typecheck + Vitest 108 + build; report at 12 dates + committed `rules_report.json`; e2e 40/40 (after the review-fix pass: backend 1133 pytest, Vitest 110). Full security audit run-1: 0 confirmed findings (report in the git-ignored `.security-audit/run-1/`). After the ai-slop-cleaner pass (`.claude/skills/ai-slop-cleaner/`, commits d16b094..085825b), `--strict` is green again. One deferred item: the "no meeting in progress" screen still hard-codes the agenda minutes, because `/meetings/active` returns no agenda when no meeting is active.

## 3. Decisions already made (do not reopen without the user)

**From the user:**
- **The brief is committed** in `docs/brief/`.
- **INT-13, report "as of now".** A record timestamped after `APP_NOW` counts as not having happened yet. The user accepted this; it is the most uncertain call, and it only matters for report dates earlier than the seed's now.
- **INT-12, the report lists every Rock, whatever its quarter.** Changed on review (the user chose it): the Team page still shows the current quarter only.

**Design decisions** (full detail in `docs/requirements.md` section 4 and `docs/contracts.md`):
- **Clock (INT-4):**
  - now = `base_instant` + (wall − `wall_anchor`). The anchor is one DB row (`app_clock`).
  - Every `docker compose up` re-anchors it to `APP_NOW` (a one-shot `seed` service runs `python -m app.seed --anchor-clock`, and `api` depends on it completing). An API restart alone keeps it.
  - The rules report uses `APP_NOW` exactly, not the live clock.
- **Errors:** the envelope is `{"error":{"code","message","details"}}`. Codes: 401 `unauthenticated`, 403 `forbidden`, 404 `not_found`, 409 `conflict`, 415 `unsupported_media_type`, 422 `validation_error`. Unmatched routes also return the envelope.
- **Check order:** 401, then team access (404, identical for "other team" and "missing"), then resource-in-team (404), then role/position (403), then input (422), then state (409). So an Observer of another team gets 404, never 403 (INT-8).
- **Owners (INT-6):** a team's Admin/Team Member members, plus **any Admin**.
- **Sessions:** server-side (`sessions` table). The `l10_session` cookie is HttpOnly and SameSite=Lax. Sign-out revokes, so a replayed cookie gives 401. Sign-in is a seeded user switcher (`POST /api/session {"user_id"}`).
- **CSRF:** SameSite=Lax, plus any non-JSON `Content-Type` (or a body without one) on a state-changing request → 415; bodiless requests with no type are accepted (INT-14).
- **Request bodies:** strict (`extra="forbid"`, no coercion). Server-owned fields can never be set by a client.
- **Real-time:**
  - One WebSocket per team, `WS /api/teams/{t}/ws`, server → client only. All actions go through REST.
  - Messages: `hello` (snapshot), `meeting`, `invalidate`, `time_sync`, `pong`/`error`.
  - Broadcast **after commit**. A dead socket must not block others.
  - Data changes during an active meeting that touch `issues_solved`, `todos_created` or `ratings` also emit `meeting`.
- **Concurrency comes from the DB:**
  - a partial unique index for one unsolved Issue per (measurable, week);
  - a partial unique index for one active meeting per team;
  - `INSERT … ON CONFLICT`;
  - conditional updates (`advance` takes `from_section`; a stale or replayed one gets 409).
- **Timestamps:**
  - JSON uses second precision with a `Z` suffix. `server_now` and `/api/clock` use **millisecond** precision.
  - Stored record timestamps are truncated to whole seconds.
- **Test-only endpoints** (`/api/__test__/reset`, `/clock`, `/clock/advance`) are mounted only when `APP_ENV=test`. `Settings.app_env` defaults to `"production"`. `docker-compose.yml` must never set `APP_ENV=test` (a test checks this, PLAT-1a).

## 4. Domain facts you must have in your head

- **Loop:** an off-track Score becomes an Issue via **Make it an Issue**. Solving an Issue produces To-Dos (due today + 7). The **Level 10 Meeting** runs Scorecard (5 min), then IDS (60 min), then Conclude (10 min, with a 1–10 rating).
- **Roles (company-wide):**
  - **Admin** can do everything in every team.
  - **Team Member** can read and write in own teams, start, facilitate and rate meetings, and own items.
  - **Observer** can read own teams and join meetings, but cannot write, facilitate, rate or own.
- **Time:**
  - Company TZ is **America/Chicago**. **DST ends 2026-11-01**, so Monday 00:00 local is 05:00Z before that and 06:00Z after.
  - Weeks run Monday to Sunday local, named by their Monday.
  - At the default now (`2026-11-11T15:00:00Z`, Wed 9:00 CST): today is Nov 11, the current week is Nov 9, the **last closed week is Nov 2**, the 13-week window is **Aug 17 … Nov 9**, and the quarter is 2026-Q4.
- **Rounding:** half up (12.5 → 13, 8.25 → 8.3). **Never use Python `round()`**, which is banker's rounding; use `Decimal.quantize(ROUND_HALF_UP)`.
- **Rules (RULE-1..8):** see `docs/requirements.md` section 3. In short:
  - goal boundaries are on track;
  - a closed week with no score is off track; the current week with no score is pending;
  - completion = done by the end of the due week ÷ due that week, ≥ 0.9 exact ratio meets target, zero due → null;
  - overdue = not done and due < today;
  - a Rock is off track if seeded off-track or an unfinished Milestone is due < today;
  - progress = done/total Milestones (0 or 100 if none);
  - Issue order: priority 5→1, then null; oldest first; id tie-break;
  - rating = mean of submitted ratings to one decimal.
- **Seed traps:** these are pinned by tests, so if one breaks, the code is wrong.
  - t11 was done at `11-02T05:30Z`, which is Sun 23:30 CST, so it is on time (week Oct 26 is 2/3 = 67).
  - t28 (Sun 23:59 local) and t29 (Mon 00:01 local) make week Nov 2 exactly 9/10 = 90%, which meets target.
  - r2 progress is 1/8 = 13. The mt2 rating is 8.25 → **8.3**.
  - ms2 is due today, so not past due (r1 on track). ms5 is past due, so r2 is off track.
  - i5 is the open Issue linked to (m1, Nov 2), so Make it an Issue returns it. i6 is solved for (m4, Oct 26), so a new Issue is created.
  - Issue order is i2, i1, i5, i3, i4. Overdue To-Dos are t12 and t31 (t30 is due today).
- **Seed principals for tests:**
  - u1: the Admin, a member of Leadership only.
  - u2: Leadership and Sales. u3: Leadership. u4: Leadership and Ops.
  - u5: Observer, Leadership. u6: Sales. u7: Observer, Sales. u8 and u9: Ops.

## 5. Repository map

```
CLAUDE.md                      Agent instructions: hard rules, layout, workflow (read it)
README.md                      Placeholder; replace with the ≤2-page submission README (DOC-1)
seed.json                      Seed data (keep ids). The app's seed script loads it.
docs/
  HANDOFF.md                   This file
  brief/                       Original brief (.docx + .md), diagram, starter README (report format)
  requirements.md              Requirement IDs, INT-1..13 interpretations, seed traps
  contracts.md                 THE interface spec the tests are written against (sections 1–6)
  verification/
    README.md                  Verification strategy, gates, fixture and clock note (copy into final README)
    test-plan.md               RT/API/DB/REP/FE cases with expected values + requirement → test traceability
    e2e-spec-list.md           E2E-01..32 (+12b, 14b, 25b, 26b, 99), harness rules, data-testid contract
tests/
  oracle/expected_report.py    Independent rules oracle (reads seed.json). NEVER edit to match the app.
  oracle/test_oracle.py        Its self-test (11 tests, mutation-checked)
  fixtures/expected_rules_report.default.json   Answer key at the default now. NEVER edit to match the app.
scripts/
  verify.sh                    The gate. CONFIG block at the top (commands, env, report dates). bash 3.2-safe, locked.
  compare_rules_report.py      Diff an app report against the oracle: always pass --expect-now
backend/
  pyproject.toml               Deps + dev group; pytest config (markers, pythonpath=["."], timeout 60); ruff; mypy strict
  tests/conftest.py            Shared harness: reset_stack, set_clock, advance_clock, as_user, anon, error_code, principals
  tests/unit/                  RT-* pure domain tests (import app.domain.*)
  tests/db/                    DB-* raw-SQL constraint tests (psycopg; refuses unless the DB name ends in _test)
  tests/report/                RT-21..23, REP-* (reseeds via `python -m app.seed --reset`, calls build_report)
  tests/api/                   API-* black-box HTTP + WebSocket tests against API_URL; helpers.py has shared plumbing
frontend/src/lib/__tests__/    timer.test.ts, format.test.ts (FE-01..35, Vitest). The only frontend files so far.
e2e/                           Playwright 1.63.0 (pinned): playwright.config.ts, fixtures.ts, tests/*.spec.ts, README.md
.claude/agents/                implementor, code-reviewer, security-reviewer subagent definitions
.claude/skills/security-audit/ Vendored cloudflare/security-audit-skill @c1c8a8c (MIT). See UPSTREAM.md.
```

Planned additions (don't invent other top-level dirs):
- `backend/app/`, `backend/alembic/`, `backend/alembic.ini`, `backend/Dockerfile`
- `frontend/` (Next.js app), `frontend/Dockerfile`
- `docker-compose.yml`, `docker-compose.test.yml`
- `rules_report.json`, `docs/decision-record.md`, `docs/verification/artifacts/` (E2E-99 trace)

## 6. Environment facts for this cloud container (verified)

- **Docker:** the daemon isn't running by default, but `dockerd &` works in this container (overlayfs, compose v5). Image builds need the sandbox proxy's CA and can't reach ghcr.io blobs, so local builds use copies of the Dockerfiles that add `/root/.ccr/ca-bundle.crt` and install the same uv from PyPI (the committed Dockerfiles stay as graders need them). Docker Hub may answer 429; retry after a minute. You must still *write* `docker-compose.yml` and `docker-compose.test.yml`, because they are deliverables and PLAT-1a parses the default one. To *run* the test stack here, you need a native stack (section 9, step 0).
- **Postgres 16 binaries** are in `/usr/lib/postgresql/16/bin` (`initdb`, `pg_ctl`, …); `psql` is on PATH.
  - `initdb` refuses to run as root. Run it as the `postgres` user (`runuser -u postgres -- …`) with a data dir the postgres user can reach.
  - `/tmp/claude-0/…` gets reset to mode 0700, so **don't put the data dir in the scratchpad**. A previous agent used `/var/lib/postgresql/<name>` successfully.
- **Python:** `uv` 0.11 is at `/root/.local/bin/uv`; system Python is 3.13. PyPI and the npm registry are reachable.
- **Node 22**, npm and npx are available. **Playwright 1.63.0 browsers are preinstalled** (`/opt/pw-browsers`); `e2e/package.json` pins `@playwright/test` to 1.63.0 to match. Don't run `playwright install`.
- **Git:**
  - Develop on `ccr-d341c8c9-5tjwje`; push with `git push -u origin ccr-d341c8c9-5tjwje` (retry on network errors).
  - **Don't open a PR** unless the user asks.
  - Commit messages end with the attribution lines the session gives you. They reference requirement and case IDs.
  - Never put model names in commits or files.
- A stop hook nags about uncommitted or unpushed changes. Commit and push finished work regularly.

## 7. The test suite (what "done" means)

All suites are written against `docs/contracts.md`. Names start with the case ID. Counts are approximate.

| Suite | Location | How it runs | What it needs |
|---|---|---|---|
| Oracle self-test | `tests/oracle/test_oracle.py` | `python3 tests/oracle/test_oracle.py` | nothing (passes now) |
| Unit RT-01..20 (+ sub-cases), API-05b | `backend/tests/unit` | `cd backend && uv run pytest tests/unit` | `app.domain.{time,rounding,rules}` only. No services. |
| DB-01..21 | `backend/tests/db` | `uv run pytest tests/db` | Postgres at `DATABASE_URL` (DB name ending `_test`) with migrations applied; `app.seed`; Alembic for DB-21 |
| Report RT-21..23, REP-* | `backend/tests/report` | `uv run pytest tests/report` | Postgres + `app.seed` + `app.rules_report` |
| API-01..51 (+ b/c/d variants), PLAT-1a | `backend/tests/api` | `uv run pytest tests/api` | The running API at `API_URL` with `APP_ENV=test`; WS; `RESTART_API_CMD` for API-21b; `docker-compose.yml` for PLAT-1a; in-process `create_app` for API-24 |
| FE-01..35 | `frontend/src/lib/__tests__` | `cd frontend && npm test` (Vitest, **forks pool**) | `frontend/src/lib/{timer,format}.ts` |
| E2E-01..32, 12b, 14b, 25b, 26b | `e2e/tests` | `cd e2e && npm ci && npx --no-install playwright test` | The full stack: web at `WEB_URL` with `/api` + WS proxied to the API, `APP_ENV=test`, web built with `NEXT_PUBLIC_APP_ENV=test` |
| E2E-99 (artifact) | `e2e/tests/artifact.spec.ts` | `E2E_ARTIFACT=1 npx --no-install playwright test --grep @artifact` | Same; fails on purpose; commit its `trace.zip` |

Collection today:
- backend: 645 tests, with 4 expected `import app` errors;
- e2e: 38;
- FE: 35.

**Test-stack defaults** (contracts section 6; `verify.sh` exports them):

| Variable | Default |
|---|---|
| `API_URL` | `http://localhost:8001` |
| `WEB_URL` | `http://localhost:3001` |
| `WEB_ORIGIN` | `WEB_URL` |
| `DATABASE_URL` | `postgresql://l10:l10@localhost:5433/l10_test` (a libpq URL; the app adds `+psycopg` itself) |
| `RESTART_API_CMD` | the docker compose restart command; override it for a native stack |

**The rules of the suite:**
- Never weaken, skip, `xfail` or loosen a test, timeout or expected value to get green.
- Never edit `tests/oracle/` or `tests/fixtures/`.
- If you believe a test or the contract is wrong, prove it against `docs/brief/` and `seed.json`, then change the contract **and** the test in the same commit, with the reason in the message.
- Mark test-plan status cells ✅ only when the test passed in `verify.sh`.

## 8. Contract highlights the implementation must not miss

Everything is in `docs/contracts.md`. These are the items most likely to be overlooked:
- **Import paths and signatures** in contracts section 2 are exact.
  - `round_half_up(8, 1) == Decimal("8.0")` (quantized). Float input raises TypeError.
  - A naive datetime raises ValueError in every time function.
  - `meeting_rating` returns a quantized Decimal.
  - `make_issue_title(name, week)` gives `"New deals closed, week of Nov 2"`.
- **Schema** (section 3):
  - Every listed column is NOT NULL unless marked null. Extra columns need defaults.
  - Composite FKs `(team_id, source_issue_id) → issues(team_id, id)` and `(team_id, source_measurable_id) → measurables(team_id, id)`.
  - `scores.week_start` must be a Monday (check constraint).
  - `app_clock` holds a single row; there is also a `sessions` table.
  - Migrations must downgrade cleanly, and `alembic check` must show no drift (DB-21).
- **Seed CLI:**
  - `python -m app.seed` is idempotent and keeps the clock.
  - `--anchor-clock` re-anchors the clock only.
  - `--reset` truncates everything (including sessions) and re-anchors.
- **Report CLI:** `python -m app.rules_report [--reseed]` prints `build_report(APP_NOW)` with indent 2. `now` is printed as `YYYY-MM-DDTHH:MM:SSZ`, ratings as floats (`8.0`), id lists sorted except `issue_order`.
- **Validation:**
  - Scores are numeric(16,4): finite, |v| < 10^12, ≤ 4 decimals.
  - Titles are 1–200 characters after trimming; notes 1–2000.
  - The score week must be a Monday in the 13-week window.
  - Make it an Issue needs a Monday in the window **and** an off-track cell, else 422. It returns 201 for a new Issue and 200 for the existing one.
- **Meeting:**
  - `over_time` = elapsed > limit (equal is not over).
  - `advance {"from_section"}`: an invalid name → 422; not current → 409; from Conclude → 409.
  - Rating only in Conclude, only by attending Admins or Team Members, upsert.
  - Summary lists of ids are sorted. Object lists are sorted by id.
- **Ordering:**
  - teams by name; members by id; owner_candidates by name;
  - todos by (due_date, created_at, id);
  - solved Issues by solved_at desc, then id asc;
  - rocks by id; milestones by (due_date, id).
- **Frontend contract** (section 5):
  - Routes: `/`, `/teams/[teamId]`, `/teams/[teamId]/meeting`.
  - Exact accessible names and testids. The Scorecard is a `table` with week `columnheader`s like "Aug 17", and `aria-current="date"` on the last closed week in the meeting.
  - Dates are shown as "Nov 18". The goal text is "≥ 10", "≤ 3", "2–4" or "= 1".
  - `role="status"` messages show "Issue created: …" or "Existing Issue: …" (plus `data-highlighted`).
  - `role="alert"` shows server errors, with optimistic rollback.
  - `connection-status` appears on both pages. The timer re-renders at least 4 times a second.
  - `window.__l10Test.dropRealtime()` exists in test builds.
  - Helpers in `frontend/src/lib/{timer,format}.ts`.
  - The E2E browser runs in `timezoneId: America/Chicago`. `weekLabel("2026-11-02")` must not shift the day in any time zone, so don't use `new Date("2026-11-02")`.

## 9. Implementation plan (in order)

Each slice follows the CLAUDE.md loop:
1. Build it, ideally with the `implementor` subagent, giving it the requirement and case IDs.
2. Run `code-reviewer` and `security-reviewer` **in parallel** on the diff (give them the diff range and IDs, not your reasoning).
3. Fix the confirmed findings.
4. Run `scripts/verify.sh` on the touched stages.
5. Update the test-plan status cells.
6. Commit and push.

Turn the listed tests green before moving on.

**Step 0. Infrastructure skeleton and a native test stack.** Requirements: PLAT-1, PLAT-6, PLAT-7.
- `backend/app/` package:
  - `config.py`: `Settings` via pydantic-settings, `app_env` defaulting to production, libpq `DATABASE_URL` normalized to `postgresql+psycopg`.
  - `db.py`: SQLAlchemy 2 engine and session.
  - `main.py`: `create_app()`, the error-envelope handlers including the global 404, `/api/health`, and strict JSON/415 middleware.
  - Alembic set up (`backend/alembic.ini`, `backend/alembic/`).
- `docker-compose.yml`:
  - Services `db` (Postgres 16), `seed` (one-shot: `alembic upgrade head && python -m app.seed --anchor-clock`), `api` (`depends_on: seed: condition: service_completed_successfully`), and `web`.
  - **No `APP_ENV=test`.**
  - **Recommended:** a small reverse proxy (nginx or Caddy) as the public entry. It routes `/` to web and `/api` (including the WebSocket `Upgrade` headers) to api, so the browser sees one origin.
- `docker-compose.test.yml`:
  - Project `l10-verify`, with `APP_ENV=test` on api.
  - Ports: API on 8001, Postgres on 5433 (database `l10_test`, user and password `l10`), web/proxy on 3001.
  - `allowed_origins` includes `http://localhost:3001`.
  - The web build arg is `NEXT_PUBLIC_APP_ENV=test`.
- **Native stack for this container** (no Docker):
  - Write `scripts/native-stack.sh` with `up`, `down` and `restart-api`. It starts Postgres on 5433, runs migrations and seed, starts uvicorn on 8001 with `APP_ENV=test`, and later starts the web server and proxy on 3001.
  - Point verify.sh's overridable `STACK_UP_CMD`, `STACK_DOWN_CMD` and `RESTART_API_CMD` at it via env, or document the env to export. Keep the docker defaults for graders.
  - How verify.sh picks the stack: when **both** `docker-compose.yml` and `docker-compose.test.yml` exist, it runs `STACK_UP_CMD` (and `STACK_DOWN_CMD` at the end). The docker default fails here, so export the native commands. When either file is missing, it starts nothing and uses whatever is already listening on the test ports.
- Green: PLAT-1a, API-24 (in-process), DB-21 once models exist.

**Step 1. Schema, seed, clock.** Requirements: PLAT-2, PLAT-4, PLAT-6, INT-4.
- Write the migrations for contracts section 3 exactly: enums as CHECK or PG enum, the partial unique indexes, the composite FKs, and NOT NULLs.
- `app/seed.py`:
  - idempotent upserts by seed id;
  - `--reset` and `--anchor-clock`;
  - store numbers with `Decimal(str(v))`;
  - map `goal.value`/`min`/`max` to columns;
  - map `issue.source` to `source_measurable_id` and `source_week_start`;
  - map meeting ratings and attendees to their tables;
  - seeded meetings have `section` set to something valid, e.g. `conclude`.
- `app/clock.py`: read and write `app_clock`, and `now()`.
- Green: DB-01..21, DB-09*.

**Step 2. Pure domain rules.** Requirements: RULE-1..7, INT-5, INT-7.
- `app/domain/time.py`, `rounding.py`, `rules.py` exactly per contracts section 2. `tests/oracle/expected_report.py` is a good reference for the logic, but don't import it.
- Green: all of `tests/unit` (about 250).

**Step 3. Rules report.** Requirements: REP-1, REP-2, INT-1..3, INT-12, INT-13.
- `app/rules_report.py`: `build_report(now)` reads the DB, applies as-of-now filtering (INT-2), uses the domain functions, and has a CLI with `--reseed`.
- Generate `rules_report.json` on a fresh seed at the default now and commit it.
- Green: `tests/report`; `scripts/verify.sh report`, which diffs against the oracle at 10 dates with `--expect-now`.

**Step 4. Identity, access, errors, validation.** Requirements: AUTH-1..5, INT-6, INT-8.
- Sessions, `/api/users`, `/api/session`, `/api/me`, `/api/teams`, `/api/teams/{t}`, `/api/clock` (ms precision).
- One dependency resolves the team within the caller's access and gives 404 otherwise. Role and position checks come after.
- Strict Pydantic models (`extra="forbid"`, strict types). JSON content type is enforced, else 415.
- Green: API-01, 01b, 02 (as routes appear), 07, 08, 08b, 09, 10, 11, 11b, 11c, 26..28.

**Step 5. Team page APIs.** Requirements: SC-1..3, IS-1..6, TD-1..3, RK-1, RULE-8.
- Scorecard GET and score PUT.
- Make it an Issue: `INSERT … ON CONFLICT (source_measurable_id, source_week_start) WHERE solved_at IS NULL DO NOTHING`, then select. 201 vs 200.
- Issues list, create, priority, solve (a conditional update gives one winner, the rest 409).
- To-Dos from an Issue (due = today + 7, company TZ).
- To-Dos list with completion, done/undo.
- Rocks.
- Emit `invalidate` after commit (you can stub the broadcaster until step 6).
- Green: API-03..06, 12..14, 29..42, plus the rest of 01, 02 and 07.

**Step 6. Meetings and real-time.** Requirements: MT-1..10, INT-1, INT-3, INT-10, INT-11.
- Meeting REST per the contract; the timer is derived from `section_started_at` and the clock.
- The WS endpoint:
  - cookie auth, then team access, then Origin check;
  - close codes 4401, 4404 and 4403;
  - `hello` snapshot;
  - an in-process broadcaster per team that never blocks on a dead socket.
- With more than one API worker you'd need Postgres `LISTEN/NOTIFY`. With one worker, document that as a limitation.
- Test endpoints `reset`, `clock` and `clock/advance` (which broadcasts `time_sync`), only when `APP_ENV=test`.
- Green: API-15..23, 16b..e, 19b, 20, 21, 21b, 22b, 43..51, 47b, 49b, 49c, 50b.

**Step 7. Frontend.**
- Next.js App Router + TypeScript + Tailwind + shadcn/ui in `frontend/`.
- `package.json` scripts: `lint`, `typecheck`, `test` (`vitest run`, forks pool), `build`.
- `src/lib/timer.ts` and `src/lib/format.ts` first, which turns FE-01..35 green.
- A typed API client.
- Server state in one coherent mechanism (e.g. TanStack Query), with WS messages invalidating or patching the cache, and optimistic updates rolling back on error into `role="alert"`.
- Pages and components exactly per contracts section 5 and the testids in `docs/verification/e2e-spec-list.md`.
- Show server-computed statuses only.
- The meeting page must be readable under time pressure: a big timer and an obvious current section.
- `window.__l10Test` when `NEXT_PUBLIC_APP_ENV=test`.
- Same-origin `/api` and WS through the proxy.
- Green: E2E-01..32, 12b, 14b, 25b, 26b; FE-*.

**Step 8. Deliverables and hardening.** Requirements: DOC-1..4, TEST-4, TEST-5.
- `scripts/verify.sh --strict` green.
- Run E2E-99 and commit its trace under `docs/verification/artifacts/`, with a note.
- `docs/decision-record.md` (one page, covering the five topics in section 1).
- Final `README.md` (2 pages or less):
  - setup;
  - the single test command;
  - the rules report command;
  - assumptions = the INT-* list;
  - known limitations (e.g. single API worker, user switcher instead of auth);
  - AI tools used and where;
  - the fixture and clock note from `docs/verification/README.md`.
- Run a **full** security audit from the main session with the vendored skill, output to the git-ignored `.security-audit/`, and fix confirmed findings.
- The human then makes the repo public and records the video.

**Bonus** (only once everything above is green): BONUS-1..4 in requirements.md. Lost-update protection (BONUS-2) is the cheapest.

## 10. Traps and lessons from the setup phase

1. **DST.** Every week, day and quarter computation must go through `zoneinfo`. A fixed −6 offset passes all post-Nov-1 checks and fails the CDT dates. The report is checked at `2026-10-26T04:59Z` and `05:00Z` for exactly that.
2. **Next.js rewrites don't reliably proxy WebSocket upgrades** in production mode. Use a reverse proxy in front of web and api (see step 0), or another explicit same-origin solution. Then document it.
3. **Pydantic lax mode** coerces `"12"` → 12 and `1` → True. The tests demand 422, so use strict types.
4. **Timestamps:**
   - Truncate stored timestamps to seconds.
   - Emit `Z` and not `+00:00`.
   - `server_now` uses milliseconds.
   - The report's `now` is exactly `YYYY-MM-DDTHH:MM:SSZ`.
5. **Ratings in JSON must be floats** (`8.0`, not `8`). The compare script and the report tests are type-strict.
6. **`build_report` must not hold an open transaction.** The report tests TRUNCATE between runs, so they will hang until timeout otherwise.
7. **Vitest must use the `forks` pool.** FE-27 and FE-30 change `process.env.TZ` at runtime.
8. **E2E selectors are getByRole/getByLabel with exact accessible names** from contracts section 5. A different label text fails the suite even if the feature works.
9. **The E2E harness resets the stack before every test** through `API_URL` (direct to the API, not via the web proxy), and runs with workers=1.
10. **The test-only endpoints are unauthenticated by design**, so they must never be mounted outside `APP_ENV=test`.
11. **Subagents can't spawn subagents.** Run the review agents and any full security audit from the main session.
12. **Sanity-check generated expectations against the oracle.** If you add a test value, compute it with `tests/oracle/expected_report.py` or by hand from `seed.json`. Two agent-written values were wrong during setup and were caught that way.

## 11. Definition of done

- `scripts/verify.sh --strict` passes on the test stack:
  - oracle;
  - backend (ruff, mypy, pytest: all of unit, db, report, api);
  - frontend (lint, typecheck, Vitest, build);
  - report (10 dates plus the committed `rules_report.json`);
  - e2e (38 specs).
- `docker compose up` on a clean machine serves the seeded app at its documented URL, and the test-only routes return 404 there.
- Every row in `docs/verification/test-plan.md` and every spec in `e2e-spec-list.md` is ✅.
- `rules_report.json`, `docs/decision-record.md`, the final `README.md` and the E2E-99 trace are committed.
- The full security audit has run and its confirmed findings are fixed or listed under known limitations.
- Everything is pushed to `ccr-d341c8c9-5tjwje`. The human then makes the repo public, records the video and submits.
