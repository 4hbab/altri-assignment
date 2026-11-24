# L10: a Level 10 meeting app

A Ninety (EOS edition) style tool for a leadership team's week: Scorecard → Make it an Issue → IDS → To-Dos, and the Level 10 Meeting run live across browsers. Next.js + TypeScript + shadcn/ui + Tailwind · FastAPI · Postgres. Design and tradeoffs: [`docs/decision-record.md`](docs/decision-record.md).

## Run it
```
docker compose up --build
```
Open **http://localhost:3000** and pick a seeded user (e.g. *Casey Cho*, Team Member of Leadership). For the two-browser meeting, sign in as another user (e.g. *Blake Brooks*) in a second browser or a private window: one cookie per browser. The stack is Postgres, a one-shot seed (migrations + `seed.json`, clock anchored to `APP_NOW`, default `2026-11-11T15:00:00Z`), the API, the web app and an nginx proxy that serves both on one origin. The REST API is documented at http://localhost:3000/docs. `docker compose down -v` resets the data.

## Test it (one command)
```
scripts/verify.sh --strict
```
Unattended: it starts a separate test stack (`docker-compose.yml` + `docker-compose.test.yml`, `APP_ENV=test`, ports 8001/3001/5433), then runs: the rules oracle's self-test; backend lint, mypy and pytest (unit rules, DB constraints, rules report, black-box API and WebSocket tests); frontend lint, typecheck, Vitest and build; the rules report at 12 dates diffed against the oracle; and Playwright (40 specs, two or more browsers). Needs Docker, `uv` and Node 22 on the host; Playwright's Chromium is downloaded on the first run if missing. Without a Docker daemon, `scripts/native-stack.sh` runs the same stack natively (see its header).

## Rules report
```
docker compose exec api python -m app.rules_report --reseed          # at the default now (stack running)
docker compose exec -e APP_NOW=2026-12-01T15:00:00Z api python -m app.rules_report --reseed
```
Prints the starter-README JSON for `APP_NOW` computed on a freshly seeded database. `--reseed` reloads the seed inside one transaction and rolls it back, so the running demo keeps its data and clock. Use `exec`, not `run`: `run` also starts the one-shot `seed` service, which re-anchors the demo's clock to `APP_NOW`. Committed output: [`rules_report.json`](rules_report.json). Locally: `cd backend && DATABASE_URL=… uv run python -m app.rules_report --reseed`.

## Fixtures and clock
- **Clock.** Business logic never reads the system clock. "Now" is one DB row (`app_clock`: `base_instant + (wall − wall_anchor)`), so restarts and workers agree and timers keep running; every `docker compose up` re-anchors it to `APP_NOW`. Unit tests pass `now` explicitly; API and E2E tests pin it through test-only endpoints (`/api/__test__/reset|clock|clock/advance`), which exist only when `APP_ENV=test` (never in `docker-compose.yml`). The rules report uses `APP_NOW` exactly.
- **Fixtures.** Every layer starts from `seed.json` via the app's own seed script. API tests are black-box HTTP/WebSocket and reset before each test; DB tests use raw SQL in rolled-back transactions; concurrency tests release N clients through a barrier. Expected rule values come from an **independent oracle** (`tests/oracle/`) that reads `seed.json` directly, never from the app.
- **Failure artifact.** `docs/verification/artifacts/` holds a Playwright trace from E2E-99, a copy of the two-browser spec that asserts the wrong section on purpose (`cd e2e && E2E_ARTIFACT=1 npx playwright test --grep @artifact`; open with `npx playwright show-trace`).

## Assumptions (where the brief is silent; full list in `docs/requirements.md` §4)
- **INT-1/3** A meeting reviews the last closed week at its start; "during the meeting" = records linked to it (API meetings) or timestamped within it (the two seeded meetings).
- **INT-2/13** The report is *as of now*: records created, done or solved after `APP_NOW` haven't happened yet.
- **INT-4** "Now" moves forward from `APP_NOW` in real time (needed for live timers); **INT-18** an ended meeting's timer stops. **INT-19** One company time zone, America/Chicago; the seed and the API refuse a company stored in another.
- **INT-5** A Complete Rock with Milestones takes progress from them. **INT-7** Issue-order ties break by id. **INT-12** The report lists every Rock, whatever its quarter; the Team page shows the current quarter's.
- **INT-6** Owners are the team's Admins/Team Members plus any Admin (Admins act in every team).
- **INT-8** Another team's resource is 404 (same as missing); a known resource with a forbidden action is 403.
- **INT-9** Scores can be edited for any of the 13 shown weeks, not future weeks. **INT-10** One rating per attendee, only in Conclude.
- **INT-11** Starting while a meeting is active returns 409 with its id; the UI joins it.
- **INT-14** CSRF: `SameSite=Lax` + JSON-only writes + exact Origin allowlist. **INT-15/16/17** seed reruns never overwrite edits; re-marking a done To-Do keeps its time; writes assume the clock never runs backwards.

## Known limitations
- Sign-in is the brief's seeded user switcher: anyone can act as anyone, including the Admin. Sessions don't expire; the cookie is per host (all localhost ports share it).
- One API worker: the WebSocket broadcaster is in-process (multi-worker needs Postgres `LISTEN/NOTIFY`).
- Past summaries are computed on read, so editing an old score changes an old summary (a snapshot design is in the decision record).
- No pagination or rate limits; plain HTTP on localhost (no `Secure` cookie); dev credentials in compose (the DB isn't published).
- Security audit (full Cloudflare `security-audit` run, sandboxed local checks): **no confirmed findings**. Coverage was partial: 13 units covered, 6 deferred for budget: aggregate WebSocket connection caps, worker/DB-pool starvation, time-logic edge cases, cross-tab stale identity, cross-port read side channels, edge request framing. Open hardening items: no session expiry or socket cap across sessions; a reset run from the CLI doesn't close already-open sockets. Role rules are also enforced in Postgres (raters must be attendees; only Admins or the team's Team Members own, facilitate or rate), but a later role or membership change isn't re-checked against existing rows.
- Out of scope per the brief: sign-up, email, CRUD of teams/users/Measurables/Rocks, meeting history.

## AI tools used
Claude Code (Anthropic) throughout, as an orchestrated team of agents: requirements analysis and contracts; an independent rules oracle cross-checked by a blind re-derivation; test suites written before the code; implementation slices by an *implementor* agent; every slice reviewed by separate *code-reviewer* and *security-reviewer* agents (the vendored Cloudflare `security-audit` skill), with confirmed findings fixed under regression tests; and a final full security audit. I reviewed, steered and can explain every part.
