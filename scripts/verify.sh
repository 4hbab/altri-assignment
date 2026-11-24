#!/usr/bin/env bash
# Single verification entrypoint. Agents and humans run this before calling work done.
#
#   scripts/verify.sh                 # all stages; stages whose code doesn't exist yet are SKIPPED (loudly)
#   scripts/verify.sh oracle report   # selected stages
#   scripts/verify.sh --strict        # any SKIP is a failure (use before submission / in CI)
#
# Stages: oracle | backend | frontend | report | e2e
# Portable to macOS's stock bash 3.2: no associative arrays, no mapfile, no ${var,,}.
# Runs are serialized with a lock, because the report and e2e stages reset the shared test database.
# Commands live in the CONFIG block below. When tooling changes, update it there
# and keep docs/verification/README.md in sync.
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)

# ---------------------------------------------------------------- CONFIG
BACKEND_DIR=backend
FRONTEND_DIR=frontend
E2E_DIR=e2e
# Test stack: the normal compose file plus a test override (APP_ENV=test, separate project/ports/volume).
# The default `docker compose up` stack never has APP_ENV=test, so the /api/__test__/* endpoints don't exist there.
TEST_COMPOSE_FILE=docker-compose.test.yml
# No Docker daemon (e.g. a cloud container)? Use the native stack instead, same ports and env:
#   export STACK_UP_CMD="scripts/native-stack.sh up" STACK_DOWN_CMD="scripts/native-stack.sh down" \
#          RESTART_API_CMD="scripts/native-stack.sh restart-api"
STACK_UP_CMD=${STACK_UP_CMD:-"docker compose -p l10-verify -f docker-compose.yml -f $TEST_COMPOSE_FILE up -d --build --wait"}
STACK_DOWN_CMD=${STACK_DOWN_CMD:-"docker compose -p l10-verify -f docker-compose.yml -f $TEST_COMPOSE_FILE down -v"}
# Test-stack endpoints, exported to every stage (docs/contracts.md section 6). DB/report tests refuse
# to run unless the database name ends in _test, so a dev database is never truncated.
export API_URL=${API_URL:-http://localhost:8001}
export WEB_URL=${WEB_URL:-http://localhost:3001}
export WEB_ORIGIN=${WEB_ORIGIN:-$WEB_URL}
export DATABASE_URL=${DATABASE_URL:-postgresql://l10:l10@localhost:5433/l10_test}
export RESTART_API_CMD=${RESTART_API_CMD:-"docker compose -p l10-verify -f docker-compose.yml -f $TEST_COMPOSE_FILE restart api"}
# Backend: lint, types, rule + API + DB-constraint tests (uses the test stack's Postgres)
BACKEND_CMD=${BACKEND_CMD:-"cd $BACKEND_DIR && uv run ruff check . && uv run mypy app && uv run pytest -q"}
# Frontend: lint, types, unit tests, production build
# `npm test` must exist and run Vitest (FE-01..35); a missing script fails instead of silently passing.
FRONTEND_CMD=${FRONTEND_CMD:-"cd $FRONTEND_DIR && npm ci && npm run lint && npm run typecheck && npm test && npm run build"}
# Must RESEED a fresh database, then print the rules report JSON for $APP_NOW.
# The stage is skipped (loudly) until backend/app/rules_report.py exists.
RULES_REPORT_CMD=${RULES_REPORT_CMD:-"cd $BACKEND_DIR && uv run --quiet python -m app.rules_report --reseed"}
RULES_REPORT_MODULE=$BACKEND_DIR/app/rules_report.py
# Playwright against the test stack. --no-install: never let npx fetch a package.
# Installs pinned deps from the lockfile, downloads Playwright's Chromium only if this machine lacks the build
# that the pinned @playwright/test expects (a fresh machine has none), type-checks the specs (Playwright strips
# types without checking), runs.
E2E_BROWSER_CHECK="node -e 'process.exit(require(\"fs\").existsSync(require(\"@playwright/test\").chromium.executablePath()) ? 0 : 1)'"
E2E_CMD=${E2E_CMD:-"cd $E2E_DIR && npm ci && { $E2E_BROWSER_CHECK || npx --no-install playwright install chromium; } && npx --no-install tsc --noEmit && npx --no-install playwright test"}
DEFAULT_NOW=2026-11-11T15:00:00Z
# APP_NOW values the report is checked at (docs/verification/test-plan.md, REP-01)
REPORT_DATES="
2026-11-11T15:00:00Z
2026-11-11T05:59:00Z
2026-11-11T06:00:00Z
2026-11-16T05:59:59Z
2026-11-16T06:00:00Z
2026-10-26T04:59:00Z
2026-10-26T05:00:00Z
2026-11-02T05:30:00Z
2026-11-04T15:50:00Z
2027-01-04T15:00:00Z
2027-01-20T15:00:00Z
2027-02-01T15:00:00Z
"
# Respectively: seed default; still Nov 10 local; Nov 11 00:00 local; last second of week Nov 9;
# week Nov 16 begins; last minute of week Oct 19 (CDT side of DST); Mon Oct 26 00:00 CDT;
# the instant t11 was done (DST night, mt2 not held yet); mid-mt2 (INT-2); next quarter (INT-12);
# mt1's reviewed week (Oct 19) has left the 13-week window; both seeded meetings' reviewed weeks have left it.
LOCK_WAIT_SECONDS=${LOCK_WAIT_SECONDS:-1800}
# ------------------------------------------------------------ END CONFIG

STRICT=0
STAGES=""
for a in "$@"; do
  case "$a" in
    --strict) STRICT=1 ;;
    oracle|backend|frontend|report|e2e) STAGES="$STAGES $a" ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown argument: $a" >&2; exit 2 ;;
  esac
done
[ -z "$STAGES" ] && STAGES="oracle backend frontend report e2e"

# ---- lock (mkdir is atomic everywhere)
LOCK="$ROOT/.verify.lock"
waited=0
until mkdir "$LOCK" 2>/dev/null; do
  if [ $waited -ge "$LOCK_WAIT_SECONDS" ]; then
    echo "verify: could not acquire $LOCK after ${LOCK_WAIT_SECONDS}s (stale? remove it if no verify is running)" >&2
    exit 2
  fi
  [ $waited -eq 0 ] && echo "verify: another run holds $LOCK; waiting..."
  sleep 5; waited=$((waited + 5))
done
TMP=$(mktemp -d)
STACK_STARTED=0
cleanup() {
  if [ $STACK_STARTED -eq 1 ] && [ "${KEEP_STACK:-0}" != 1 ]; then
    echo; echo "=== tearing down test stack"; bash -c "$STACK_DOWN_CMD" >/dev/null 2>&1
  fi
  rm -rf "$TMP"
  rmdir "$LOCK" 2>/dev/null
}
trap cleanup EXIT
trap 'exit 130' INT TERM

RESULTS=""   # lines of "stage<TAB>status"
record() { RESULTS="$RESULTS$1	$2
"; }
run() { # name, command
  echo; echo "=== [$1] $2"
  if bash -c "$2"; then record "$1" PASS; else record "$1" FAIL; fi
}
skip() { echo; echo "=== [$1] SKIP: $2"; record "$1" "SKIP ($2)"; }

# ---- test stack: started once if any selected stage needs it and the override exists
needs_stack=0
for s in $STAGES; do case "$s" in backend|report|e2e) needs_stack=1 ;; esac; done
STACK_OK=0
if [ $needs_stack -eq 1 ]; then
  if [ -f "$TEST_COMPOSE_FILE" ] && [ -f docker-compose.yml ]; then
    echo "=== starting test stack: $STACK_UP_CMD"
    if bash -c "$STACK_UP_CMD"; then STACK_STARTED=1; STACK_OK=1
    else STACK_STARTED=1; echo "test stack failed to start"; fi
  else
    echo "=== no $TEST_COMPOSE_FILE yet: stages that need the stack will use whatever is already running"
    STACK_OK=1
  fi
fi

for s in $STAGES; do
  case "$s" in
    oracle)
      run oracle "python3 tests/oracle/test_oracle.py" ;;
    backend)
      if [ ! -d "$BACKEND_DIR" ]; then skip backend "$BACKEND_DIR/ not present"
      elif [ $STACK_OK -eq 0 ]; then record backend "FAIL (test stack down)"
      else run backend "$BACKEND_CMD"; fi ;;
    frontend)
      if [ -d "$FRONTEND_DIR" ]; then run frontend "$FRONTEND_CMD"; else skip frontend "$FRONTEND_DIR/ not present"; fi ;;
    report)
      if [ -z "$RULES_REPORT_CMD" ]; then skip report "RULES_REPORT_CMD not set"
      elif [ ! -f "$RULES_REPORT_MODULE" ]; then skip report "$RULES_REPORT_MODULE not present"
      elif [ $STACK_OK -eq 0 ]; then record report "FAIL (test stack down)"
      else
        ok=1
        for d in $REPORT_DATES; do
          echo; echo "=== [report] APP_NOW=$d"
          if APP_NOW="$d" bash -c "$RULES_REPORT_CMD" > "$TMP/report.json" \
             && python3 scripts/compare_rules_report.py "$TMP/report.json" --expect-now "$d"; then :; else ok=0; fi
        done
        echo; echo "=== [report] committed rules_report.json (must be the default APP_NOW)"
        if [ -f rules_report.json ]; then
          python3 scripts/compare_rules_report.py rules_report.json --expect-now "$DEFAULT_NOW" || ok=0
        else
          echo "rules_report.json not committed yet"; ok=0
        fi
        if [ $ok -eq 1 ]; then record report PASS; else record report FAIL; fi
      fi ;;
    e2e)
      if [ ! -d "$E2E_DIR" ]; then skip e2e "$E2E_DIR/ not present"
      elif [ $STACK_OK -eq 0 ]; then record e2e "FAIL (test stack down)"
      else run e2e "$E2E_CMD"; fi ;;
  esac
done

echo; echo "================ verify summary"
status=0
printf '%s' "$RESULTS" | while IFS='	' read -r name result; do printf '  %-9s %s\n' "$name" "$result"; done
while IFS='	' read -r name result; do
  [ -z "$name" ] && continue
  case "$result" in
    PASS) ;;
    SKIP*) [ $STRICT -eq 1 ] && status=1 ;;
    *) status=1 ;;
  esac
done <<EOF
$RESULTS
EOF
[ $STRICT -eq 0 ] && echo "  (skips are not passes; run with --strict before submitting)"
exit $status
