#!/usr/bin/env bash
# Database (and optionally storage) backup.
#
# Default mode talks to the Compose PostgreSQL service:
#   scripts/backup.sh
# Direct mode dumps DATABASE_URL instead (needs pg_dump and a reachable server):
#   BACKUP_MODE=direct DATABASE_URL=postgresql://user:pass@host:5432/db scripts/backup.sh
#
# Optional extras:
#   BACKUP_DIR=/path/backups            where backups are written (default: ./backups)
#   BACKUP_ENCRYPT=1 BACKUP_PASSPHRASE=…  AES-256-CBC encrypt the dump (openssl)
#   BACKUP_STORAGE_DIR=/path/to/objects   also tar.gz this directory (a local storage mount)
#   BACKUP_S3_BUCKET=… [BACKUP_S3_ENDPOINT=…]  copy the dump to S3/R2 with the aws CLI
#   RETENTION_DAYS=14                   delete this script's backups older than N days
set -euo pipefail
if [ -z "${BACKUP_PASSPHRASE:-}" ] && [ -n "${BACKUP_PASSPHRASE_FILE:-}" ]; then
  BACKUP_PASSPHRASE=$(cat "$BACKUP_PASSPHRASE_FILE")
  export BACKUP_PASSPHRASE
fi
cd "$(dirname "$0")/.."

BACKUP_DIR=${BACKUP_DIR:-backups}
RETENTION_DAYS=${RETENTION_DAYS:-14}
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$BACKUP_DIR"

checksum() {
  local file=$1 base
  base=$(basename "$file")
  if command -v sha256sum >/dev/null 2>&1; then
    (cd "$(dirname "$file")" && sha256sum "$base" >"$base.sha256")
  elif command -v shasum >/dev/null 2>&1; then
    (cd "$(dirname "$file")" && shasum -a 256 "$base" >"$base.sha256")
  fi
}

dump="$BACKUP_DIR/postgres-$STAMP.dump"
case "${BACKUP_MODE:-compose}" in
  compose)
    docker compose exec -T postgres pg_dump \
      -U "${POSTGRES_USER:-marketplace}" -d "${POSTGRES_DB:-marketplace}" -Fc >"$dump"
    ;;
  direct)
    : "${DATABASE_URL:?set DATABASE_URL for BACKUP_MODE=direct}"
    pg_dump "${DATABASE_URL/+psycopg/}" -Fc -f "$dump"
    ;;
  *)
    echo "backup: unknown BACKUP_MODE '${BACKUP_MODE:-}' (use compose or direct)" >&2
    exit 2
    ;;
esac
test -s "$dump" || { echo "backup: dump is empty, refusing to keep it" >&2; exit 1; }

final=$dump
if [ "${BACKUP_ENCRYPT:-0}" = "1" ]; then
  : "${BACKUP_PASSPHRASE:?set BACKUP_PASSPHRASE to encrypt the backup}"
  openssl enc -aes-256-cbc -salt -pbkdf2 -in "$dump" -out "$dump.enc" -pass env:BACKUP_PASSPHRASE
  rm -f "$dump"
  final="$dump.enc"
fi
checksum "$final"

storage_archive=""
if [ -n "${BACKUP_STORAGE_DIR:-}" ]; then
  storage_archive="$BACKUP_DIR/storage-$STAMP.tar.gz"
  tar -czf "$storage_archive" -C "$BACKUP_STORAGE_DIR" .
  checksum "$storage_archive"
fi

if [ -n "${BACKUP_S3_BUCKET:-}" ]; then
  command -v aws >/dev/null 2>&1 || {
    echo "backup: BACKUP_S3_BUCKET is set but the aws CLI was not found" >&2
    exit 1
  }
  endpoint=()
  if [ -n "${BACKUP_S3_ENDPOINT:-}" ]; then
    endpoint=(--endpoint-url "$BACKUP_S3_ENDPOINT")
  fi
  aws s3 cp "$final" "s3://$BACKUP_S3_BUCKET/$(basename "$final")" "${endpoint[@]}"
  if [ -f "$final.sha256" ]; then
    aws s3 cp "$final.sha256" "s3://$BACKUP_S3_BUCKET/$(basename "$final.sha256")" "${endpoint[@]}"
  fi
  if [ -n "$storage_archive" ]; then
    aws s3 cp "$storage_archive" "s3://$BACKUP_S3_BUCKET/$(basename "$storage_archive")" "${endpoint[@]}"
  fi
fi

# Keep only what this script made, and only for RETENTION_DAYS.
find "$BACKUP_DIR" -maxdepth 1 -type f \
  \( -name 'postgres-*.dump' -o -name 'postgres-*.dump.enc' -o -name 'postgres-*.sha256' \
     -o -name 'storage-*.tar.gz' -o -name 'storage-*.sha256' \) \
  -mtime "+$RETENTION_DAYS" -delete

size=$(wc -c <"$final" | tr -d ' ')
echo "Backup written: $final ($size bytes)"
if [ -n "$storage_archive" ]; then
  echo "Storage backup written: $storage_archive"
fi
