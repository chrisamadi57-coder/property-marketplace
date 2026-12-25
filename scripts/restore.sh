#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh.
#
#   scripts/restore.sh backups/postgres-20261223-120000.dump
#   scripts/restore.sh backups/postgres-20261223-120000.dump.enc   (needs BACKUP_PASSPHRASE)
#   scripts/restore.sh backups/storage-20261223-120000.tar.gz --storage-dir /path/to/objects
#
# The database restore drops and recreates objects (--clean), so it first asks you
# to type the target database name — or set RESTORE_CONFIRM to that exact name.
# BACKUP_MODE=direct restores into DATABASE_URL instead of the Compose service.
set -euo pipefail
if [ -z "${BACKUP_PASSPHRASE:-}" ] && [ -n "${BACKUP_PASSPHRASE_FILE:-}" ]; then
  BACKUP_PASSPHRASE=$(cat "$BACKUP_PASSPHRASE_FILE")
  export BACKUP_PASSPHRASE
fi
cd "$(dirname "$0")/.."

file=${1:?usage: restore.sh <backup-file> [--storage-dir DIR]}
storage_dir=${RESTORE_STORAGE_DIR:-}
if [ "${2:-}" = "--storage-dir" ]; then
  storage_dir=${3:?--storage-dir needs a directory}
fi
test -f "$file" || { echo "restore: no such file: $file" >&2; exit 1; }

work=$file
tmp=""
cleanup() { [ -z "$tmp" ] || rm -f "$tmp"; }
trap cleanup EXIT
case "$file" in
  *.enc)
    : "${BACKUP_PASSPHRASE:?set BACKUP_PASSPHRASE to decrypt this backup}"
    tmp=$(mktemp)
    openssl enc -d -aes-256-cbc -pbkdf2 -in "$file" -out "$tmp" -pass env:BACKUP_PASSPHRASE
    work=$tmp
    ;;
esac

case "${file%.enc}" in
  *.tar.gz)
    : "${storage_dir:?set --storage-dir or RESTORE_STORAGE_DIR for a storage archive}"
    if tar -tzf "$work" | grep -qE '^(/|\.\./|.*/+\.\./)'; then
      echo "restore: archive contains absolute or parent-relative paths, refusing" >&2
      exit 1
    fi
    mkdir -p "$storage_dir"
    tar -xzf "$work" -C "$storage_dir"
    echo "Storage archive restored into $storage_dir"
    ;;
  *.dump)
    case "${BACKUP_MODE:-compose}" in
      direct)
        : "${DATABASE_URL:?set DATABASE_URL for BACKUP_MODE=direct}"
        url=${DATABASE_URL/+psycopg/}
        target=${url##*/}
        target=${target%%\?*}
        ;;
      compose)
        target=${POSTGRES_DB:-marketplace}
        ;;
      *)
        echo "restore: unknown BACKUP_MODE '${BACKUP_MODE:-}' (use compose or direct)" >&2
        exit 2
        ;;
    esac

    if [ "${RESTORE_CONFIRM:-}" != "$target" ]; then
      if [ -t 0 ]; then
        printf 'This will replace database "%s". Type the name to continue: ' "$target"
        read -r answer
        [ "$answer" = "$target" ] || { echo "restore: cancelled" >&2; exit 1; }
      else
        echo "restore: set RESTORE_CONFIRM=$target to confirm replacing database '$target'" >&2
        exit 1
      fi
    fi

    case "${BACKUP_MODE:-compose}" in
      direct)
        pg_restore --clean --if-exists --no-owner --dbname="$url" "$work"
        ;;
      compose)
        docker compose exec -T postgres pg_restore --clean --if-exists --no-owner \
          -U "${POSTGRES_USER:-marketplace}" -d "$target" <"$work"
        ;;
    esac
    echo "Database restored into '$target' from $file"
    ;;
  *)
    echo "restore: unsupported backup file (expected .dump, .dump.enc or storage .tar.gz)" >&2
    exit 2
    ;;
esac
