# Verification setup

How we know the build is correct, and how the agents prove it before claiming "done".

## Pieces

| Piece | Path | What it does |
|---|---|---|
| Requirements | `docs/requirements.md` | IDs for every requirement (PLAT, AUTH, SC, IS, TD, RK, MT, RULE, REP, TEST, DOC) and interpretation (INT). |
| Test plan | `docs/verification/test-plan.md` | Rule (RT), API (API), DB-constraint (DB) and report (REP) cases with seed-derived expectations, plus requirement → test traceability. |
| E2E spec list | `docs/verification/e2e-spec-list.md` | Playwright specs E2E-01..34 (+E2E-99), the harness rules and the `data-testid` contract. |
| Oracle | `tests/oracle/expected_report.py` | An **independent** re-implementation of the 2.6 rules that reads `seed.json` directly. It is the reference the app's rules report is diffed against, at any `APP_NOW`. |
| Oracle self-test | `tests/oracle/test_oracle.py` | Pins the hand-verified answers and seed traps. Mutation-checked: it fails on a fixed UTC-6 or UTC-5 offset, UTC dates, banker's rounding, "due today" counted as overdue, an inclusive-by-a-day week end, a strict `at_most` boundary, and ignoring as-of-now. |
| Independent cross-check | (not committed) | A blind agent re-derived the report from the brief and seed alone, without seeing the oracle. It matched at all 10 report dates in as-of mode; the only disagreement was the as-of vs as-is reading at one earlier date (INT-13). |
| Answer key | `tests/fixtures/expected_rules_report.default.json` | Oracle output at the default `APP_NOW`. RT-21 compares the app to it. |
| Report diff | `scripts/compare_rules_report.py` | `compare_rules_report.py report.json --expect-now <APP_NOW>` checks that the report was really produced for that instant, evaluates the oracle there, and prints a path-by-path diff. Types are strict (`8` ≠ `8.0`). |
| Gate | `scripts/verify.sh` | Single entrypoint (TEST-4). Starts the test stack (`docker-compose.yml` + `docker-compose.test.yml`, `APP_ENV=test`) when a stage needs it and tears it down afterwards. Stages: `oracle`, `backend`, `frontend`, `report`, `e2e`. Missing stages print **SKIP**, which is never a pass; `--strict` fails on any skip. Runs are serialized by a lock (`.verify.lock`). Portable to macOS bash 3.2. |

## Gates (definition of done)

A change is done only when all of these hold:
1. The tests for the requirement IDs it touches exist and are named after their case IDs (`RT-07`, `API-03`, `E2E-22`, …).
2. `scripts/verify.sh <affected stages>` passes, and the full `scripts/verify.sh` shows no new FAIL.
3. The `code-reviewer` and `security-reviewer` subagents have reviewed the diff, and every *confirmed* finding is fixed or explicitly deferred in the PR or commit message.
4. Status cells in `test-plan.md` / `e2e-spec-list.md` are updated.

Before submission: `scripts/verify.sh --strict` is green, `rules_report.json` is regenerated on a fresh seed and committed, and a full security audit has been run (see `.claude/skills/security-audit/UPSTREAM.md`).

## Rule correctness: two independent implementations

The app computes the 2.6 values from Postgres. The oracle computes them from `seed.json` with plain Python.
- `scripts/verify.sh report` runs the app's report command (`RULES_REPORT_CMD`, which must reseed first) at 10 `APP_NOW` values. These cover the default, both sides of local midnight, both sides of a CST week boundary, both sides of a **CDT** week boundary, the DST night, the middle of a meeting, and the next quarter. Each run must report the requested `now` and is diffed against the oracle.
- If they disagree, decide which one misreads the brief, then fix it. **Never regenerate the fixture to make a test pass** without explaining which interpretation changed (and update `docs/requirements.md` INT-* if one did).

## Fixture and clock strategy (TEST-5 note; copy into the final README)

- **Fixtures:**
  - Every test layer starts from `seed.json`, loaded by the same idempotent seed script the app uses.
  - Backend API tests are black-box: HTTP and WebSocket against the test stack (`API_URL`), and each test starts with `POST /api/__test__/reset`. Concurrency tests (API-03, API-16) use one client per thread, released together by a barrier.
  - DB constraint tests use raw SQL against `DATABASE_URL`, inside a transaction that is rolled back.
  - Report tests reseed with `python -m app.seed --reset` and call `app.rules_report.build_report` directly.
  - E2E resets through the test-only `POST /api/__test__/reset`.
  - Test-only endpoints exist only in the test stack (`docker-compose.test.yml` sets `APP_ENV=test`). The default stack never sets it, so graders running `docker compose up` don't get unauthenticated reset or clock endpoints (API-24).
- **Clock:**
  - All business logic takes "now" from one injectable clock.
  - Unit tests pass `now` explicitly.
  - API tests pin the server clock through the test-only endpoints (`reset` pins it to `2026-11-11T15:00:00Z`; `clock` and `clock/advance` move it), so they exercise the same clock path as production.
  - E2E pins the clock on reset and moves it with the test-only `POST /api/__test__/clock/advance`. Both test-only endpoints exist only when `APP_ENV=test` (API-24).
  - In normal runs, the clock starts at `APP_NOW` and moves forward in real time (INT-4), so meeting timers work. The clock anchor is one database row, so restarts and multiple workers agree on "now".
- **Failure artifact:** E2E-99 produces a Playwright trace, committed under `docs/verification/artifacts/`.

## Agent workflow

Subagents are defined in `.claude/agents/`.

| Agent | Role | Writes code? |
|---|---|---|
| `implementor` | Builds one requirement slice test-first, runs the gates, and reports which IDs moved to ✅. | Yes |
| `code-reviewer` | An independent, adversarial review of a diff for correctness against the requirements, rules, time handling, API consistency and test quality. | No |
| `security-reviewer` | Reviews a diff against the project threat model, using the vendored Cloudflare `security-audit` skill in guidance mode. | No |

Typical loop, run from the main session:
1. Implementor builds slice X.
2. Run `code-reviewer` and `security-reviewer` **in parallel** on the diff.
3. Implementor fixes the confirmed findings.
4. Re-run `scripts/verify.sh`.
5. Commit.

Reviewers receive the diff and the requirement IDs, **not** the implementor's reasoning, so their review stays independent.
