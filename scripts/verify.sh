#!/usr/bin/env bash
# Single verification entrypoint. Agents and humans run this before calling work done.
#
#   scripts/verify.sh                 # all stages; stages whose code doesn't exist yet are SKIPPED (loudly)
#   scripts/verify.sh oracle report   # selected stages
#   scripts/verify.sh --strict        # any SKIP is a failure (use before submission / in CI)
#
# Stages: oracle | backend | frontend | report | e2e
# Commands live in the CONFIG block below. When you add or change tooling, update it there,
# and keep docs/verification/README.md in sync.
set -uo pipefail
cd "$(dirname "$0")/.."

# ---------------------------------------------------------------- CONFIG
BACKEND_DIR=backend
FRONTEND_DIR=frontend
E2E_DIR=e2e
# Backend: lint, types, rule + API + DB-constraint tests (needs Postgres; see docs/verification/README.md)
BACKEND_CMD=${BACKEND_CMD:-"cd $BACKEND_DIR && uv run ruff check . && uv run mypy app && uv run pytest -q"}
# Frontend: lint, types, unit tests, production build
FRONTEND_CMD=${FRONTEND_CMD:-"cd $FRONTEND_DIR && npm run lint && npm run typecheck && npm test --if-present && npm run build"}
# Prints the rules report JSON for $APP_NOW on a FRESHLY SEEDED database. Empty = not implemented yet.
RULES_REPORT_CMD=${RULES_REPORT_CMD:-""}
# Playwright: two-browser suite against the running stack
E2E_CMD=${E2E_CMD:-"cd $E2E_DIR && npx playwright test"}
# APP_NOW values the report is checked at (see docs/verification/test-plan.md, REP-*)
REPORT_DATES=(
  2026-11-11T15:00:00Z  # seed default
  2026-11-11T05:59:00Z  # still Nov 10 in Chicago
  2026-11-11T06:00:00Z  # Nov 11 00:00 Chicago
  2026-11-16T05:59:59Z  # last second of week Nov 9
  2026-11-16T06:00:00Z  # week Nov 16 begins; Nov 9 becomes closed
  2026-11-02T05:30:00Z  # instant t11 was done (DST night); mt2 not yet held
  2027-01-04T15:00:00Z  # next quarter
)
# ------------------------------------------------------------ END CONFIG

STRICT=0
STAGES=()
for a in "$@"; do
  case "$a" in
    --strict) STRICT=1 ;;
    oracle|backend|frontend|report|e2e) STAGES+=("$a") ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown argument: $a" >&2; exit 2 ;;
  esac
done
[ ${#STAGES[@]} -eq 0 ] && STAGES=(oracle backend frontend report e2e)

declare -A RESULT
run() { # name, command
  echo; echo "=== [$1] $2"
  if bash -c "$2"; then RESULT[$1]=PASS; else RESULT[$1]=FAIL; fi
}
skip() { echo; echo "=== [$1] SKIP: $2"; RESULT[$1]="SKIP ($2)"; }

for s in "${STAGES[@]}"; do
  case "$s" in
    oracle)
      run oracle "python3 tests/oracle/test_oracle.py" ;;
    backend)
      [ -d "$BACKEND_DIR" ] && run backend "$BACKEND_CMD" || skip backend "$BACKEND_DIR/ not present" ;;
    frontend)
      [ -d "$FRONTEND_DIR" ] && run frontend "$FRONTEND_CMD" || skip frontend "$FRONTEND_DIR/ not present" ;;
    report)
      if [ -z "$RULES_REPORT_CMD" ]; then
        skip report "RULES_REPORT_CMD not set"
      else
        tmp=$(mktemp -d); ok=1
        for d in "${REPORT_DATES[@]}"; do
          echo; echo "=== [report] APP_NOW=$d"
          if APP_NOW="$d" bash -c "$RULES_REPORT_CMD" > "$tmp/report.json" \
             && python3 scripts/compare_rules_report.py "$tmp/report.json"; then :; else ok=0; fi
        done
        if [ -f rules_report.json ]; then
          echo; echo "=== [report] committed rules_report.json"
          python3 scripts/compare_rules_report.py rules_report.json || ok=0
        else
          echo "rules_report.json not committed yet"; ok=0
        fi
        [ $ok -eq 1 ] && RESULT[report]=PASS || RESULT[report]=FAIL
      fi ;;
    e2e)
      [ -d "$E2E_DIR" ] && run e2e "$E2E_CMD" || skip e2e "$E2E_DIR/ not present" ;;
  esac
done

echo; echo "================ verify summary"
status=0
for s in "${STAGES[@]}"; do
  r=${RESULT[$s]}
  printf '  %-9s %s\n' "$s" "$r"
  case "$r" in
    PASS) ;;
    SKIP*) [ $STRICT -eq 1 ] && status=1 ;;
    *) status=1 ;;
  esac
done
[ $STRICT -eq 0 ] && echo "  (skips are not passes; run with --strict before submitting)"
exit $status
