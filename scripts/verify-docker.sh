#!/usr/bin/env bash
# Docker verification. Uses a throwaway compose project, random passwords and
# non-default ports, so it never touches your development containers or volumes.
set -euo pipefail
cd "$(dirname "$0")/.."

export POSTGRES_USER=marketplace POSTGRES_DB=marketplace APP_ENV=test
POSTGRES_PASSWORD=$(openssl rand -hex 24)
REDIS_PASSWORD=$(openssl rand -hex 24)
STORAGE_SECRET_KEY=$(openssl rand -hex 24)
export POSTGRES_PASSWORD REDIS_PASSWORD STORAGE_SECRET_KEY
export STORAGE_ACCESS_KEY=verify STORAGE_BUCKET=property-media
export STORAGE_PORT=58333 STORAGE_PUBLIC_ENDPOINT=http://127.0.0.1:58333
# WhatsApp with made-up credentials and an unreachable "Meta": nothing leaves this machine.
export WHATSAPP_ACCESS_TOKEN=verify WHATSAPP_PHONE_NUMBER_ID=100 WHATSAPP_API_BASE=http://127.0.0.1:9
WHATSAPP_APP_SECRET=$(openssl rand -hex 24)
WHATSAPP_VERIFY_TOKEN=$(openssl rand -hex 24)
export WHATSAPP_APP_SECRET WHATSAPP_VERIFY_TOKEN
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
pass "all services are healthy"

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

query() { compose exec -T -e "QUERY=$1" postgres sh -c 'psql -tA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$QUERY"'; }
[[ "$(query 'SHOW server_version')" == 18* ]] || fail "expected PostgreSQL 18"
pass "PostgreSQL 18"
[[ "$(query 'SELECT postgis_version()')" == 3* ]] || fail "expected PostGIS 3"
pass "PostGIS 3"

[ "$(query 'SELECT version_num FROM alembic_version')" = "0007" ] || fail "migrations not applied"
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

# --- property -> photograph -> listing -> verification -> moderation -> search ---
base="http://127.0.0.1:$API_PORT/api/v1"
json_field() { sed -n "s/.*\"$1\":\"\([^\"]*\)\".*/\1/p"; }
tmp=$(mktemp -d)

# The session cookie is Secure, so it is passed by hand over this local http connection.
sign_in() { # email password name
  curl -fsS -D "$tmp/$3.headers" -H 'Content-Type: application/json' \
    -d "{\"email\":\"$1\",\"password\":\"$2\"}" "$api/login" >"$tmp/$3.body" || fail "$3 login"
  {
    printf 'Cookie: %s\n' "$(sed -n 's/^[Ss]et-[Cc]ookie: \([^;]*\).*/\1/p' "$tmp/$3.headers" | head -n1)"
    printf 'X-CSRF-Token: %s\n' "$(json_field csrf_token <"$tmp/$3.body")"
  } >"$tmp/$3.auth"
}
as() { local who=$1; shift; curl -sS -H "@$tmp/$who.auth" "$@"; }
post() { as "$1" -H 'Content-Type: application/json' -d "$3" "$base/$2"; }
status_code() { as "$1" -H 'Content-Type: application/json' -o /dev/null -w '%{http_code}' -d "$3" "$base/$2"; }

sign_in verify@example.com "$secret" provider
admin_secret=$(openssl rand -hex 16)
compose exec -T -e ADMIN_PASSWORD="$admin_secret" api \
  python -m app.cli create-admin verify-admin@example.com Verify >/dev/null || fail "create admin"
sign_in verify-admin@example.com "$admin_secret" admin

property=$(post provider properties '{"category":"apartment","location":{"state":"Lagos","lga":"Ikeja","city":"Ikeja"}}' |
  json_field id)
[ -n "$property" ] || fail "property creation"
base64 -d >"$tmp/photo.png" <<<'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
url=$(as provider -F "file=@$tmp/photo.png" "$base/properties/$property/images" | json_field url)
[ -n "$url" ] || fail "photograph upload"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$url")" = 200 ] || fail "signed photograph link"
[ "$(curl -s -o /dev/null -w '%{http_code}' "${url%%\?*}")" = 403 ] || fail "bucket is not private"
pass "photograph stored privately and served by signed link"

listing=$(post provider listings "{\"property_id\":\"$property\",\"title\":\"Verification flat\",\"description\":\"Created by the Docker verification script.\",\"transaction_type\":\"rent\",\"price\":\"100\",\"payment_frequency\":\"annual\"}" |
  json_field id)
[ -n "$listing" ] || fail "listing creation"
public() { curl -s -o /dev/null -w '%{http_code}' "$base/public/listings/$listing"; }
[ "$(status_code provider "listings/$listing/submit" '{}')" = 403 ] || fail "unverified provider could submit"

printf '%%PDF-1.7\nverification test\n%%%%EOF\n' >"$tmp/id.pdf"
document=$(as provider -F "file=@$tmp/id.pdf" "$base/verification/documents?kind=identity" | json_field id)
[ -n "$document" ] || fail "document upload"
[ "$(curl -s -o /dev/null -w '%{http_code}' "$base/verification/documents/$document/content")" = 401 ] ||
  fail "document readable without signing in"
[ "$(as admin "$base/verification/documents/$document/content")" = "$(cat "$tmp/id.pdf")" ] ||
  fail "administrator cannot read the document"
pass "identity document stored and readable only when authorised"

agent=$(as provider "$base/agents/me" | json_field id)
[ "$(status_code provider verification/identity/submit '{}')" = 200 ] || fail "verification request"
[ "$(status_code provider "admin/verifications/identity/$agent/verify" "{\"document_ids\":[\"$document\"]}")" = 403 ] ||
  fail "provider could verify themselves"
[ "$(status_code admin "admin/verifications/identity/$agent/verify" "{\"document_ids\":[\"$document\"]}")" = 200 ] ||
  fail "identity verification"
[ "$(status_code provider "listings/$listing/submit" '{}')" = 200 ] || fail "listing submission"
[ "$(public)" = 404 ] || fail "unapproved listing is public"
saved=$(post admin saved-searches '{"criteria":{"transaction_type":"rent","city":"ikeja"}}' | json_field id)
[ -n "$saved" ] || fail "saving a search"
[ "$(status_code admin "admin/listings/$listing/approve" '{"version":1}')" = 200 ] || fail "approval"
[ "$(public)" = 200 ] || fail "approved listing is not public"
pass "only an approved listing from a verified provider is public"

search() { curl -fsS "$base/public/listings?$1"; }
found() { search "$1" | grep -q "\"id\":\"$listing\""; }
found 'transaction_type=rent&state=Lagos&city=ikeja&max_price=100' || fail "approved listing not found by search"
if found 'transaction_type=sale'; then fail "search ignored the transaction type"; fi
if found 'transaction_type=rent&max_price=99'; then fail "search ignored the price"; fi
pass "search finds the approved listing and applies filters"

matched() { as admin "$base/saved-searches/$saved/matches" | grep -q "\"id\":\"$listing\""; }
for _ in $(seq 30); do
  matched && break
  sleep 1
done
matched || fail "approved listing not matched to the saved search"
pass "a newly approved listing is matched to a saved search"

[ "$(status_code admin "admin/listings/$listing/suspend" '{"reason":"verification test"}')" = 200 ] ||
  fail "suspension"
[ "$(public)" = 404 ] || fail "suspended listing is public"
if found 'transaction_type=rent'; then fail "suspended listing is searchable"; fi
as admin "$base/admin/audit-logs" | grep -q '"listing.suspend"' || fail "decision not audited"
pass "moderation decisions take effect and are audited"

hook="http://127.0.0.1:$API_PORT/webhooks/whatsapp"
handshake=$(curl -fsS "$hook?hub.mode=subscribe&hub.challenge=42&hub.verify_token=$WHATSAPP_VERIFY_TOKEN")
[ "$handshake" = 42 ] || fail "webhook verification"
event='{"object":"whatsapp_business_account","entry":[{"changes":[{"field":"messages","value":{"metadata":{"phone_number_id":"100"},"messages":[{"id":"wamid.verify","from_user_id":"NG.verify","timestamp":"'$(date +%s)'","type":"text","text":{"body":"hi"}}]}}]}]}'
deliver() {
  curl -s -o /dev/null -w '%{http_code}' -H "X-Hub-Signature-256: sha256=$1" --data-binary "$event" "$hook"
}
signature=$(printf '%s' "$event" | openssl dgst -sha256 -hmac "$WHATSAPP_APP_SECRET" | sed 's/.* //')
[ "$(deliver 0000)" = 403 ] || fail "unsigned webhook accepted"
[ "$(deliver "$signature")" = 200 ] || fail "signed webhook refused"
[ "$(deliver "$signature")" = 200 ] || fail "repeated webhook refused"
pass "WhatsApp webhook checks signatures"
for _ in $(seq 30); do
  attempted=$(query 'SELECT count(*) FROM conversation_messages WHERE attempts > 0')
  [ "$attempted" = 1 ] && break
  sleep 1
done
[ "$attempted" = 1 ] || fail "message was not answered exactly once"
pass "WhatsApp message answered once, reply queued for sending"

# Save a search by chat, approve a matching listing, and let the scheduled worker queue an alert.
n=0
say() { # type-specific JSON of one message
  n=$((n + 1))
  event='{"object":"whatsapp_business_account","entry":[{"changes":[{"field":"messages","value":{"metadata":{"phone_number_id":"100"},"messages":[{"id":"wamid.alert'$n'","from_user_id":"NG.verify","timestamp":"'$(date +%s)'",'"$1"'}]}}]}]}'
  signature=$(printf '%s' "$event" | openssl dgst -sha256 -hmac "$WHATSAPP_APP_SECRET" | sed 's/.* //')
  [ "$(deliver "$signature")" = 200 ] || fail "chat message refused"
}
text() { say '"type":"text","text":{"body":"'"$1"'"}'; }
tap() { say '"type":"interactive","interactive":{"button_reply":{"id":"'"$1"'","title":"x"}}'; }
tap menu:search; tap type:sale; text anywhere; text skip; tap beds:0; text save; tap freq:instant
saved=0
for _ in $(seq 30); do
  saved=$(query "SELECT count(*) FROM saved_searches WHERE frequency = 'instant'")
  [ "$saved" = 1 ] && break
  sleep 1
done
[ "$saved" = 1 ] || fail "saved search was not created by chat"
second=$(post provider properties '{"category":"apartment","location":{"state":"Lagos","lga":"Ikeja","city":"Ikeja"}}' |
  json_field id)
sale=$(post provider listings "{\"property_id\":\"$second\",\"title\":\"Verification sale\",\"description\":\"Created by the Docker verification script.\",\"transaction_type\":\"sale\",\"price\":\"100\",\"payment_frequency\":\"one_off\"}" |
  json_field id)
[ "$(status_code provider "listings/$sale/submit" '{}')" = 200 ] || fail "second listing"
[ "$(status_code admin "admin/listings/$sale/approve" '{"version":1}')" = 200 ] || fail "second approval"
alerted=0
for _ in $(seq 150); do
  alerted=$(query 'SELECT count(*) FROM conversation_messages WHERE alert_count = 1')
  [ "$alerted" = 1 ] && break
  sleep 1
done
[ "$alerted" = 1 ] || fail "no alert was queued by the scheduled worker"
pass "scheduled worker queued an alert for a new match"

# Dashboards: pages are served by web, and the API is called through web's proxy
# (the browser never talks to the API directly). Log in through the proxy and
# create a property with that session, exactly as the dashboard does.
curl -fsS "http://127.0.0.1:$WEB_PORT/login" | grep -q "Property Marketplace" || fail "login page"
curl -fsS "http://127.0.0.1:$WEB_PORT/agent" | grep -q "Loading your dashboard" || fail "agent dashboard page"
curl -fsS "http://127.0.0.1:$WEB_PORT/admin" | grep -q "Loading the admin dashboard" || fail "admin dashboard page"
pass "dashboard pages are served by web"
curl -sS -D "$tmp/proxy.headers" -H 'Content-Type: application/json' -d "$account}" \
  "http://127.0.0.1:$WEB_PORT/api/v1/auth/login" >"$tmp/proxy.body" || fail "login through the web proxy"
grep -qi '^set-cookie: __Host-session=' "$tmp/proxy.headers" || fail "web proxy did not pass the session cookie"
proxy_cookie=$(sed -n 's/^[Ss]et-[Cc]ookie: \([^;]*\).*/\1/p' "$tmp/proxy.headers" | head -n1)
curl -sS -H "Cookie: $proxy_cookie" "http://127.0.0.1:$WEB_PORT/api/v1/auth/me" | grep -q "verify@example.com" ||
  fail "session not carried through the web proxy"
proxy_csrf=$(json_field csrf_token <"$tmp/proxy.body")
[ -n "$proxy_csrf" ] || fail "no CSRF token from proxy login"
through_proxy=$(curl -sS -H "Cookie: $proxy_cookie" -H "X-CSRF-Token: $proxy_csrf" \
  -H 'Content-Type: application/json' \
  -d '{"category":"apartment","location":{"state":"Lagos","lga":"Ikeja","city":"Ikeja"}}' \
  "http://127.0.0.1:$WEB_PORT/api/v1/properties" | json_field id)
[ -n "$through_proxy" ] || fail "property creation through the web proxy"
pass "signed-in agent session works through the web proxy"

# Production override parses (no containers are started from it here).
DOMAIN=example.com STORAGE_ENDPOINT=https://storage.example.com \
  STORAGE_PUBLIC_ENDPOINT=https://storage.example.com \
  docker compose -f docker-compose.yml -f docker-compose.prod.yml config -q ||
  fail "production compose override does not parse"
pass "production compose override parses"

# The backup script works against this stack and writes a readable dump.
export COMPOSE_PROJECT_NAME=marketplace-verify
BACKUP_DIR="$tmp/backups" bash scripts/backup.sh >/dev/null || fail "backup script"
backup_dump=$(ls "$tmp/backups"/postgres-*.dump)
compose exec -T postgres pg_restore --list <"$backup_dump" >/dev/null || fail "backup dump is not readable"
unset COMPOSE_PROJECT_NAME
pass "backup script creates a readable dump"
rm -rf "$tmp"

for service in api web worker beat; do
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
