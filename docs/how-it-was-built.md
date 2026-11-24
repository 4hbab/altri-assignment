# How this was built

A one-page account of the process, for reviewers and for anyone (human or agent) picking the repo up. The product decisions are in [`decision-record.md`](decision-record.md); the README covers setup, tests and assumptions.

## Process
1. **Requirements first.** The brief was distilled into [`requirements.md`](requirements.md): every requirement has an ID (PLAT, AUTH, SC, IS, TD, RK, MT, RULE, REP, TEST, DOC), and every gap in the brief became an explicit interpretation (INT-1..19) that the README lists as an assumption. The brief itself is not in the repository.
2. **Contracts before code.** [`contracts.md`](contracts.md) fixed the domain function signatures, the schema, the REST/WebSocket API, the error envelope and the UI's accessible names, so tests could be written against it before any app code existed.
3. **An independent answer key.** `tests/oracle/` computes the rules report from `seed.json` alone, without importing the app. It was re-derived blind (from the brief and seed only) and matched at 10+ dates, including both sides of the DST change. `scripts/verify.sh` diffs the app's report against it at 12 dates.
4. **Tests first.** Rule, DB-constraint, report, API/WebSocket and Playwright suites were written red, then the app was built slice by slice until they were green. The test plan ([`verification/test-plan.md`](verification/test-plan.md)) maps every requirement ID to the cases that prove it.
5. **A review loop per slice.** Each slice was built by an *implementor* agent, then reviewed in parallel by a *code-reviewer* and a *security-reviewer* agent that saw only the diff and the requirement IDs (definitions in `.claude/agents/`). Confirmed findings were fixed under regression tests, `scripts/verify.sh` was run, and the slice was committed with its requirement and case IDs.
6. **Whole-project audits.** A full security audit (the vendored Cloudflare `security-audit` skill in `.claude/skills/`) and a strict end-to-end review driving every flow in Chromium with several users at once. Its high, medium and low findings were all fixed (see the git log).

## Who did what
Claude Code (Anthropic) wrote the code, tests and docs as the agents above. I set the direction, made the judgment calls the brief leaves open (INT-12, INT-13, INT-19 among them), reviewed the diffs and the findings, and decided what to fix.

## Working on the repo
- **One gate:** `scripts/verify.sh --strict` (oracle, backend lint/types/tests, frontend lint/types/tests/build, report at 12 dates, Playwright). SKIP is not a pass.
- **Without Docker,** `scripts/native-stack.sh up` runs the same test stack natively (Postgres 16 on 5433, API on 8001 with `APP_ENV=test`, web behind nginx on 3001); export the three variables its header lists before running the gate.
- **Hard rules** (CLAUDE.md): one injectable clock, America/Chicago via `zoneinfo`, half-up rounding with `Decimal`, rules only on the server, authorization per team on the server, invariants in database constraints, test-only endpoints only when `APP_ENV=test`, and never weaken a test or edit the oracle to match the app.
