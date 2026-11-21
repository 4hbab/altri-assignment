#!/usr/bin/env bash
# Native (no Docker) test stack for environments without a Docker daemon. Mirrors docker-compose.test.yml:
#
#   Postgres 16  localhost:5433   db l10_test, user/password l10        (data: /var/lib/postgresql/l10-native)
#   API          127.0.0.1:8001   uvicorn, APP_ENV=test, single worker
#   Web          127.0.0.1:3002   Next.js standalone server from a snapshot of the NEXT_PUBLIC_APP_ENV=test build
#   Proxy        localhost:3001   nginx (root nginx.conf, rewritten for localhost): / -> web, /api (+WS) -> API
#
# Usage: scripts/native-stack.sh up | down | restart-api | restart-proxy | status | web | db
#   up           start Postgres, migrate, seed (--anchor-clock), start the API; rebuild the web snapshot if the
#                frontend changed since it was taken; then web + proxy
#   down         stop proxy, web, API and Postgres (data is kept; `up` re-anchors the clock like compose)
#   restart-api  restart only uvicorn; the DB clock row survives (API-21b)
#   restart-proxy  regenerate the nginx config from the root nginx.conf and restart nginx
#   status       show what is running
#   web          build the frontend for the test stack (NEXT_PUBLIC_APP_ENV=test), then start web + proxy
#   db           start Postgres only (creates the role and database if needed)
#
# To run scripts/verify.sh against this stack:
#   export STACK_UP_CMD="scripts/native-stack.sh up"
#   export STACK_DOWN_CMD="scripts/native-stack.sh down"
#   export RESTART_API_CMD="scripts/native-stack.sh restart-api"
# Dev-only: not part of the graded `docker compose up` path.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
STATE="$BACKEND/.native"            # logs and pidfiles (git-ignored)
mkdir -p "$STATE"

PG_BIN=${PG_BIN:-/usr/lib/postgresql/16/bin}
PGDATA=${NATIVE_PGDATA:-/var/lib/postgresql/l10-native}
PG_SOCK=${NATIVE_PG_SOCKET_DIR:-/var/run/postgresql}
PG_PORT=${NATIVE_PG_PORT:-5433}
DB_NAME=l10_test
DB_USER=l10
DB_PASS=l10
API_PORT=${NATIVE_API_PORT:-8001}
WEB_PORT=${NATIVE_WEB_PORT:-3002}
PROXY_PORT=${NATIVE_PROXY_PORT:-3001}

export APP_ENV=test
export APP_NOW=${APP_NOW:-2026-11-11T15:00:00Z}
export DATABASE_URL="postgresql://$DB_USER:$DB_PASS@localhost:$PG_PORT/$DB_NAME"
export ALLOWED_ORIGINS=${ALLOWED_ORIGINS:-"http://localhost:$PROXY_PORT,http://127.0.0.1:$PROXY_PORT"}
export PATH="/root/.local/bin:$PATH"

API_PID="$STATE/api.pid"
WEB_PID="$STATE/web.pid"
NGINX_PID="$STATE/nginx.pid"
NGINX_CONF="$STATE/nginx.native.conf"

log() { printf '[native-stack] %s\n' "$*"; }
as_pg() { runuser -u postgres -- "$@"; }
psql_super() { psql -h "$PG_SOCK" -p "$PG_PORT" -U postgres -v ON_ERROR_STOP=1 -tA "$@"; }

# A pidfile is live only if its pid exists AND runs the expected program: after a crash or a container
# restart, pidfiles go stale and their pids may be reused by unrelated processes.
expected_cmd() {
  case "$1" in
    "$API_PID") echo "uvicorn" ;;
    "$WEB_PID") echo "next|server\.js|node" ;;
    "$NGINX_PID") echo "nginx" ;;
    *) echo "." ;;
  esac
}
alive() {
  [ -f "$1" ] || return 1
  local pid; pid=$(tr -dc '0-9' <"$1")
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 1
  tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -Eq "$(expected_cmd "$1")"
}
clear_stale() { # pidfile name
  if [ -f "$1" ] && ! alive "$1"; then log "removing stale $2 pidfile"; rm -f "$1"; fi
}
port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
require_free_port() { # port name
  if port_busy "$1"; then
    log "port $1 is already in use by another process; cannot start $2"
    command -v ss >/dev/null 2>&1 && ss -ltnp "sport = :$1" | tail -n +2
    return 1
  fi
}

wait_http() { # url seconds what
  local i=0
  until curl -fsS -o /dev/null "$1" 2>/dev/null; do
    i=$((i + 1))
    if [ "$i" -ge "$(($2 * 4))" ]; then log "$3 did not come up at $1"; return 1; fi
    sleep 0.25
  done
}

stop_pidfile() { # pidfile name
  if alive "$1"; then
    local pid; pid=$(tr -dc '0-9' <"$1")
    log "stopping $2 (pid $pid)"
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 40); do kill -0 "$pid" 2>/dev/null || break; sleep 0.25; done
    kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$1"
}

# ------------------------------------------------------------------------------------------ Postgres
pg_running() { # the postmaster.pid's pid is alive and really is a postgres server for $PGDATA
  [ -f "$PGDATA/postmaster.pid" ] || return 1
  local pid; pid=$(head -n 1 "$PGDATA/postmaster.pid" | tr -dc '0-9')
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 1
  tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -q "postgres"
}

db_up() {
  mkdir -p "$PG_SOCK" && chown postgres:postgres "$PG_SOCK"
  if [ ! -f "$PGDATA/PG_VERSION" ]; then
    log "initdb $PGDATA"
    mkdir -p "$PGDATA" && chown postgres:postgres "$PGDATA" && chmod 700 "$PGDATA"
    as_pg "$PG_BIN/initdb" -D "$PGDATA" -U postgres -E UTF8 --locale=C.UTF-8 \
      --auth-local=trust --auth-host=scram-sha-256 >"$STATE/initdb.log"
  fi
  if pg_running; then
    log "postgres already running on $PG_PORT"
  else
    if [ -f "$PGDATA/postmaster.pid" ]; then
      # Left behind by a crash or a container restart (pg_ctl would refuse if its pid got reused).
      log "removing stale postmaster.pid"
      rm -f "$PGDATA/postmaster.pid" "$PG_SOCK/.s.PGSQL.$PG_PORT" "$PG_SOCK/.s.PGSQL.$PG_PORT.lock"
    fi
    require_free_port "$PG_PORT" postgres
    log "starting postgres on $PG_PORT"
    touch "$STATE/postgres.log" && chown postgres:postgres "$STATE/postgres.log"
    as_pg "$PG_BIN/pg_ctl" -D "$PGDATA" -l "$STATE/postgres.log" -w -t 60 start \
      -o "-p $PG_PORT -c listen_addresses=localhost -c unix_socket_directories=$PG_SOCK -c timezone=UTC" >/dev/null
  fi
  if [ "$(psql_super -c "SELECT 1 FROM pg_roles WHERE rolname = '$DB_USER'")" != 1 ]; then
    log "creating role $DB_USER"
    psql_super -c "CREATE ROLE $DB_USER LOGIN CREATEDB PASSWORD '$DB_PASS'" >/dev/null
  fi
  if [ "$(psql_super -c "SELECT 1 FROM pg_database WHERE datname = '$DB_NAME'")" != 1 ]; then
    log "creating database $DB_NAME"
    psql_super -c "CREATE DATABASE $DB_NAME OWNER $DB_USER" >/dev/null
  fi
}

db_down() {
  if [ -f "$PGDATA/PG_VERSION" ] && pg_running; then
    log "stopping postgres"
    as_pg "$PG_BIN/pg_ctl" -D "$PGDATA" -m fast -w stop >/dev/null
  fi
}

# ------------------------------------------------------------------------------------------ API
backend_python() {
  # --frozen: install exactly uv.lock; never re-resolve or rewrite the lockfile.
  (cd "$BACKEND" && uv sync --frozen --quiet) >&2
  printf '%s\n' "$BACKEND/.venv/bin/python"
}

migrate_and_seed() {
  local py; py=$(backend_python)
  log "alembic upgrade head"
  (cd "$BACKEND" && "$py" -m alembic upgrade head)
  log "seed (--anchor-clock at $APP_NOW)"
  (cd "$BACKEND" && "$py" -m app.seed --anchor-clock)
}

api_up() {
  if alive "$API_PID"; then log "api already running (pid $(cat "$API_PID"))"; return 0; fi
  clear_stale "$API_PID" api
  require_free_port "$API_PORT" api
  local py; py=$(backend_python)
  log "starting api on 127.0.0.1:$API_PORT (APP_ENV=$APP_ENV)"
  # cd first, then background a SIMPLE command: $! is then the server itself (not a wrapper subshell that
  # would keep the caller's stdout open), and setsid detaches it from this shell's session.
  (
    cd "$BACKEND"
    setsid nohup "$py" -m uvicorn --factory app.main:create_app \
      --host 127.0.0.1 --port "$API_PORT" --workers 1 --no-access-log --ws-max-size 4096 \
      >>"$STATE/api.log" 2>&1 </dev/null &
    echo $! >"$API_PID"
  )
  wait_http "http://127.0.0.1:$API_PORT/api/health" 60 api || { tail -n 40 "$STATE/api.log"; return 1; }
  log "api healthy"
}

# ------------------------------------------------------------------------------------------ Web + proxy
# The web server runs from a snapshot of the test build in $WEB_DIR, never from frontend/.next directly:
# scripts/verify.sh's frontend stage rebuilds frontend/.next (production env) while the stack is up, which
# would otherwise pull the static chunks out from under the running server and break the E2E stage.
WEB_DIR="$STATE/web"
web_built() { [ -f "$WEB_DIR/server.js" ]; }

# True when the frontend sources changed after the snapshot was taken (so `up` rebuilds it).
web_stale() {
  web_built || return 0
  [ -n "$(find "$FRONTEND/src" "$FRONTEND/public" "$FRONTEND"/package.json "$FRONTEND"/package-lock.json \
            "$FRONTEND"/next.config.ts -newer "$WEB_DIR/server.js" -print -quit 2>/dev/null)" ]
}

web_build() {
  log "building frontend with NEXT_PUBLIC_APP_ENV=test"
  (cd "$FRONTEND" && { [ -d node_modules ] || npm ci; } && NEXT_PUBLIC_APP_ENV=test npm run build)
  # Snapshot the standalone server with the static assets next to it (the Dockerfile copies them the same way).
  rm -rf "$WEB_DIR"
  cp -r "$FRONTEND/.next/standalone" "$WEB_DIR"
  rm -rf "$WEB_DIR/.next/static" "$WEB_DIR/public"
  cp -r "$FRONTEND/.next/static" "$WEB_DIR/.next/static"
  if [ -d "$FRONTEND/public" ]; then cp -r "$FRONTEND/public" "$WEB_DIR/public"; fi
  touch "$WEB_DIR/server.js"
}

web_up() {
  if alive "$WEB_PID"; then log "web already running (pid $(cat "$WEB_PID"))"; proxy_up; return; fi
  clear_stale "$WEB_PID" web
  if ! web_built; then
    log "no web snapshot ($WEB_DIR/server.js missing): skipping web + proxy." \
        "Run 'scripts/native-stack.sh web' to build and start them."
    return 0
  fi
  require_free_port "$WEB_PORT" web
  log "starting web on 127.0.0.1:$WEB_PORT (snapshot $WEB_DIR)"
  (
    cd "$WEB_DIR"
    PORT=$WEB_PORT HOSTNAME=127.0.0.1 NODE_ENV=production \
      setsid nohup node server.js >>"$STATE/web.log" 2>&1 </dev/null &
    echo $! >"$WEB_PID"
  )
  wait_http "http://127.0.0.1:$WEB_PORT/" 60 web || { tail -n 40 "$STATE/web.log"; return 1; }
  proxy_up
}

proxy_up() {
  if alive "$NGINX_PID"; then log "proxy already running"; return 0; fi
  clear_stale "$NGINX_PID" proxy
  if ! command -v nginx >/dev/null 2>&1; then
    log "nginx is not installed (try: apt-get install -y nginx); the proxy on :$PROXY_PORT is not started"
    return 1
  fi
  mkdir -p "$STATE/nginx-tmp"
  # The root nginx.conf is the compose proxy's server config; point it at the native processes.
  # Listen on loopback only (IPv6 too when available, since browsers may resolve localhost to ::1).
  local listen="listen 127.0.0.1:$PROXY_PORT;"
  if [ -s /proc/net/if_inet6 ]; then listen="$listen listen [::1]:$PROXY_PORT;"; fi
  sed -e "s/server api:8000;/server 127.0.0.1:$API_PORT;/" \
      -e "s/server web:3000;/server 127.0.0.1:$WEB_PORT;/" \
      -e "s/listen 80;/$listen/" \
      "$ROOT/nginx.conf" >"$STATE/nginx.server.conf"
  cat >"$NGINX_CONF" <<EOF
worker_processes 1;
pid $NGINX_PID;
error_log $STATE/nginx.error.log warn;
events { worker_connections 1024; }
http {
  access_log $STATE/nginx.access.log;
  client_body_temp_path $STATE/nginx-tmp/body;
  proxy_temp_path $STATE/nginx-tmp/proxy;
  fastcgi_temp_path $STATE/nginx-tmp/fastcgi;
  uwsgi_temp_path $STATE/nginx-tmp/uwsgi;
  scgi_temp_path $STATE/nginx-tmp/scgi;
  include /etc/nginx/mime.types;
  include $STATE/nginx.server.conf;
}
EOF
  log "starting nginx proxy on localhost:$PROXY_PORT"
  require_free_port "$PROXY_PORT" proxy
  # Detach stdio: the nginx daemon would otherwise hold the caller's stdout open (e.g. `up | tail`).
  nginx -c "$NGINX_CONF" -p "$STATE" </dev/null >>"$STATE/nginx.error.log" 2>&1
  wait_http "http://127.0.0.1:$PROXY_PORT/api/health" 30 proxy
}

proxy_down() {
  if alive "$NGINX_PID"; then
    log "stopping nginx"
    nginx -c "$NGINX_CONF" -p "$STATE" -s quit 2>/dev/null || kill "$(cat "$NGINX_PID")" 2>/dev/null || true
    for _ in $(seq 1 20); do alive "$NGINX_PID" || break; sleep 0.25; done
  fi
  rm -f "$NGINX_PID"
}

status() {
  if pg_running; then echo "postgres: running on $PG_PORT"
  else echo "postgres: stopped"; fi
  for pair in "api:$API_PID" "web:$WEB_PID" "proxy:$NGINX_PID"; do
    name=${pair%%:*}; file=${pair#*:}
    if alive "$file"; then echo "$name: running (pid $(cat "$file"))"; else echo "$name: stopped"; fi
  done
}

case "${1:-}" in
  up)
    db_up
    migrate_and_seed
    api_up
    # Serve the current frontend: rebuild the test snapshot when the sources changed since it was taken
    # (set NATIVE_SKIP_WEB_BUILD=1 to keep whatever snapshot exists).
    if [ "${NATIVE_SKIP_WEB_BUILD:-0}" != 1 ] && [ -d "$FRONTEND/node_modules" ] && web_stale; then
      stop_pidfile "$WEB_PID" web
      web_build
    fi
    web_up
    log "up: API http://127.0.0.1:$API_PORT  DB $DATABASE_URL"
    ;;
  down)
    proxy_down
    stop_pidfile "$WEB_PID" web
    stop_pidfile "$API_PID" api
    db_down
    ;;
  restart-api)
    stop_pidfile "$API_PID" api
    api_up
    ;;
  restart-proxy)
    proxy_down
    proxy_up
    ;;
  web)
    web_build
    stop_pidfile "$WEB_PID" web
    proxy_down
    web_up
    ;;
  db) db_up ;;
  status) status ;;
  *) sed -n '2,21p' "$0"; exit 2 ;;
esac
