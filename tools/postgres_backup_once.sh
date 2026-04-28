#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

backup_dir="${ARIA_POSTGRES_BACKUP_PATH:-./backups/postgres}"
container="${POSTGRES_CONTAINER_NAME:-aria-postgres}"
db="${POSTGRES_DB:-aria_home_ai}"
user="${POSTGRES_USER:-aria}"
keep_days="${POSTGRES_BACKUP_KEEP_DAYS:-14}"

mkdir -p "$backup_dir"
ts="$(date +%Y%m%d-%H%M%S)"
target="$backup_dir/aria-postgres-$ts.sql.gz"
tmp="$target.tmp"

echo "[aria-postgres-backup] writing $target"
if docker exec "$container" pg_dump -U "$user" "$db" | gzip > "$tmp"; then
  mv "$tmp" "$target"
  find "$backup_dir" -type f -name 'aria-postgres-*.sql.gz' -mtime +"$keep_days" -delete
  echo "[aria-postgres-backup] backup complete: $target"
else
  rm -f "$tmp"
  echo "[aria-postgres-backup] backup failed" >&2
  exit 1
fi
