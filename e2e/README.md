# E2E specs (Playwright)

Executable versions of every spec in [`docs/verification/e2e-spec-list.md`](../docs/verification/e2e-spec-list.md).
Test titles start with the spec ID (`E2E-22 …`). E2E-09 and E2E-15 each hold two independent scenarios (`a`/`b`).

| File | Specs |
|---|---|
| `tests/access.spec.ts` | E2E-01..04: sign in, team switcher, guessed team URL, Observer read-only |
| `tests/scorecard.spec.ts` | E2E-05..10: grid and statuses, inline edit, live score, Make it an Issue (incl. two-browser race) |
| `tests/issues.spec.ts` | E2E-11..15: Issue order, create, priority, solve, Add To-Do and owner options |
| `tests/todos-rocks.spec.ts` | E2E-16..19: overdue, completion rate, done/undo, Rocks |
| `tests/meeting.spec.ts` | E2E-20..32: the Level 10 Meeting, including **E2E-22** (the brief's required two-browser test) |
| `tests/artifact.spec.ts` | E2E-99: deliberate failure that produces the committed trace (tagged `@artifact`) |

## Run

The specs target the **test stack** (`docker-compose.yml` + `docker-compose.test.yml`, `APP_ENV=test`, web built with `NEXT_PUBLIC_APP_ENV=test`). `scripts/verify.sh e2e` starts it, runs the specs and tears it down. By hand:

```bash
cd e2e
npm ci                                    # @playwright/test is pinned to 1.63.0 (matches the preinstalled browsers)
npx --no-install playwright test          # all specs except @artifact
npx --no-install playwright test -g "E2E-22"
npx --no-install playwright test --list   # 34 tests covering E2E-01..E2E-32
npx --no-install tsc --noEmit             # type-check the specs
```

| Env var | Default | Used for |
|---|---|---|
| `WEB_URL` | `http://localhost:3001` | Playwright `baseURL` (the Next.js app; `/api/*` is proxied on the same origin) |
| `API_URL` | `http://localhost:8001` | Direct calls to the test-only endpoints (`/api/__test__/*`, `/api/clock`) |
| `E2E_ARTIFACT` | unset | `1` includes the `@artifact` spec (E2E-99) |

If browsers are missing on a new machine: `npx --no-install playwright install chromium`.

## Failure artifact (TEST-5)

E2E-99 is E2E-22 with a deliberately wrong expectation (Conclude instead of IDS after the first advance). It is excluded unless `E2E_ARTIFACT=1`:

```bash
E2E_ARTIFACT=1 npx --no-install playwright test --grep @artifact   # fails by design
cp test-results/artifact-E2E-99-*/trace.zip ../docs/verification/artifacts/e2e-99-trace.zip
npx --no-install playwright show-trace ../docs/verification/artifacts/e2e-99-trace.zip
```

## Harness (`fixtures.ts`)

- **Fresh data:** an auto fixture calls `POST /api/__test__/reset` before every test (the seed plus clock pinned to `2026-11-11T15:00:00Z`) and checks `GET /api/clock` afterwards. `workers: 1`, `fullyParallel: false`: the database is shared.
- **Clock:** `resetStack(now?)`, `setClock(now)` and `advanceClock(seconds)` call the test-only API directly. The clock advance broadcasts a time-sync, so open pages recompute their offset. No long `waitForTimeout`.
- **People:** each simulated person gets their own `BrowserContext`. `meetingPair` = facilitator u3 Casey Cho (A) + follower u2 Blake Brooks (B); `openUser(user)` opens more (auto-closed); `newUserContext(browser, user)` is the underlying helper.
- **Sign in:** `loginAs(page, 'u2' | 'Blake Brooks')` always goes through the user switcher on `/`.
- **Sync budget:** `SYNC = 1_500` ms for every cross-browser assertion. Do not raise it to make a spec pass.
- **Browser time zone:** `America/Chicago` (the company zone). A frontend that parses `"2026-11-02"` with `new Date()` shows "Nov 1" there, so the specs catch it.
- **Selectors:** `getByRole`/`getByLabel` with the accessible names in `docs/contracts.md` section 5, and the `data-testid` contract from the spec list. No CSS-class or XPath selectors.

## What the specs assume beyond the written contract

These are pinned here so the frontend can be built to them. Change them only together with the specs.

- The Scorecard grid is a table: week headers are `columnheader`s named by `weekLabel` ("Aug 17" … "Nov 9"), and each Measurable is a `row` containing its cells (E2E-05).
- In the meeting's Scorecard section, the last closed week's header has `aria-current="date"` (E2E-25: "highlight the last closed week").
- `connection-status` is rendered on the team page as well as the meeting page; E2E-07 and E2E-10 wait for `connected` before acting.
- Dates and times show month and day as `Mon D` (`Nov 18`, `Oct 14`); the year and time-of-day format are free.
- Issue rows in `solved-issues-list` use the same `issue-row-{id}` test ids.
- The facilitator's attendee chip contains the word "Facilitator".
- E2E-30 needs `window.__l10Test.dropRealtime()` (web built with `NEXT_PUBLIC_APP_ENV=test`), and the client should reconnect promptly when the browser comes back online (the spec allows 10 s to reach `connected`).
