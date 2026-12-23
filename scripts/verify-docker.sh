#!/usr/bin/env bash
# Docker verification. Uses a throwaway compose project, random passwords and
# non-default ports, so it never touches your development containers or volumes.
set -euo pipefail
cd "$(dirname "$0")/.."

export POSTGRES_USER=marketplace POSTGRES_DB=marketplace APP_ENV=test
POSTGRES_PASSWORD=$(openssl rand -hex 24)
REDIS_PASSWORD=$(openssl rand -hex 24)
export POSTGRES_PASSWORD REDIS_PASSWORD
export POSTGRES_PORT=55432 REDIS_PORT=56379 API_PORT=58000 WEB_PORT=53000
compose() { COMPOSE_DISABLE_ENV_FILE=1 docker compose -p marketplace-verify "$@"; }

cleanup() {
  code=$?
  [ $code -eq 0 ] || compose logs --tail=80
  compose down --volumes --remove-orphans
  exit $code
}
trap cleanup EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "PASS: $*"; }
ready() { curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$API_PORT/health/ready"; }
expect_ready() {
  for _ in $(seq 30); do [ "$(ready)" = "$1" ] && return 0; sleep 1; done
  fail "readiness never returned $1 ($2)"
}

compose up --detach --build --wait --wait-timeout 300 || fail "services did not become healthy"
pass "all four services are healthy"

# Every check ends in `|| fail`: `set -e` ignores a failure on the left of `&&`.
curl -fsS "http://127.0.0.1:$API_PORT/health/live" >/dev/null || fail "API liveness"
pass "API liveness"
expect_ready 200 "initial"
pass "API reaches PostgreSQL and Redis"
curl -fsS "http://127.0.0.1:$WEB_PORT/api/health" >/dev/null || fail "web liveness"
pass "web liveness"
page=$(curl -fsS "http://127.0.0.1:$WEB_PORT/") || fail "status page did not load"
[ "$(grep -o '>Operational</span>' <<<"$page" | wc -l)" -eq 3 ] || fail "status page"
pass "web reaches API"

query() { compose exec -T postgres sh -c "psql -tA -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -c '$1'"; }
[[ "$(query 'SHOW server_version')" == 18* ]] || fail "expected PostgreSQL 18"
pass "PostgreSQL 18"
[[ "$(query 'SELECT postgis_version()')" == 3* ]] || fail "expected PostGIS 3"
pass "PostGIS 3"

[ "$(query 'SELECT version_num FROM alembic_version')" = "0001" ] || fail "migrations not applied"
pass "database migrated"

api="http://127.0.0.1:$API_PORT/api/v1/auth"
status_of() { curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d "$2" "$api/$1"; }
secret=$(openssl rand -hex 16)
account="{\"email\":\"verify@example.com\",\"password\":\"$secret\""
new="$account,\"display_name\":\"Verify\",\"role\":\"agent\"}"
[ "$(status_of register "$new")" = 201 ] || fail "registration"
[ "$(status_of register "$new")" = 409 ] || fail "duplicate registration accepted"
[ "$(status_of login "$account}")" = 200 ] || fail "login"
[ "$(status_of login '{"email":"verify@example.com","password":"wrong-password-x"}')" = 401 ] ||
  fail "wrong password accepted"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$api/me")" = 401 ] || fail "anonymous access"
pass "registration and authentication"

for service in api web; do
  uid=$(compose exec -T "$service" id -u) || fail "cannot inspect $service"
  [ "$uid" != 0 ] || fail "$service runs as root"
done
pass "application containers are non-root"

for service in redis postgres; do
  compose stop "$service" >/dev/null || fail "could not stop $service"
  expect_ready 503 "$service stopped"; pass "503 while $service is down"
  compose start "$service" >/dev/null || fail "could not start $service"
  expect_ready 200 "$service restarted"; pass "recovers after $service restart"
done
echo "Docker gate passed."
