#!/usr/bin/env bash
# Run PostgreSQL 18 + Redis natively, for machines without Docker.
# Needs initdb, pg_ctl, psql and redis-server on PATH (or in $SERVICES_BIN).
# Usage: scripts/dev-services.sh start|stop|status
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && { set -a; . ./.env; set +a; }
[ -n "${SERVICES_BIN:-}" ] && PATH="$SERVICES_BIN:$PATH"
: "${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}" "${REDIS_PASSWORD:?set REDIS_PASSWORD in .env}"
USER_NAME="${POSTGRES_USER:-marketplace}"
DB="${POSTGRES_DB:-marketplace}"
DATA="${DEV_DATA_DIR:-/var/tmp/marketplace-dev}"
PGPORT_="${DEV_PG_PORT:-5432}"
REDISPORT="${DEV_REDIS_PORT:-6379}"

case "${1:-}" in
  start)
    mkdir -p "$DATA/redis"
    chmod 700 "$DATA"
    if [ ! -f "$DATA/pg/PG_VERSION" ]; then
      initdb -D "$DATA/pg" -U "$USER_NAME" --auth=scram-sha-256 --encoding=UTF8 \
        --pwfile=<(printf '%s' "$POSTGRES_PASSWORD") >/dev/null
    fi
    pg_ctl -D "$DATA/pg" status >/dev/null || pg_ctl -D "$DATA/pg" -l "$DATA/pg.log" -w \
      -o "-p $PGPORT_ -c listen_addresses=127.0.0.1 -k $DATA" start >/dev/null
    for name in "$DB" "${DB}_test"; do
      PGPASSWORD="$POSTGRES_PASSWORD" psql -h 127.0.0.1 -p "$PGPORT_" -U "$USER_NAME" -d postgres -tAc \
        "SELECT 1 FROM pg_database WHERE datname='$name'" | grep -q 1 ||
        PGPASSWORD="$POSTGRES_PASSWORD" psql -h 127.0.0.1 -p "$PGPORT_" -U "$USER_NAME" -d postgres -qc \
          "CREATE DATABASE \"$name\""
    done
    if ! REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -p "$REDISPORT" ping >/dev/null 2>&1; then
      # Config goes through stdin so the password never appears in `ps` output.
      printf 'port %s\nbind 127.0.0.1\ndir %s\ndaemonize yes\nappendonly yes\nrequirepass %s\n' \
        "$REDISPORT" "$DATA/redis" "$REDIS_PASSWORD" | redis-server -
    fi
    echo "services started (data in $DATA)"
    ;;
  stop)
    pg_ctl -D "$DATA/pg" -m fast stop >/dev/null || true
    REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -p "$REDISPORT" shutdown >/dev/null 2>&1 || true
    echo "services stopped"
    ;;
  status)
    pg_ctl -D "$DATA/pg" status || true
    REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -p "$REDISPORT" ping || true
    ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 2 ;;
esac
