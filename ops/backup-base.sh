#!/usr/bin/env bash
# Physical base backup for point-in-time recovery (DESIGN.md §5.5), nightly
# at 02:50 (cron: 50 2 * * *). With the WAL archive it restores to any second
# within the kept window. Keeps 7 base backups and prunes WAL older than the
# oldest one. Runs as the install user (docker access); the work happens inside medialib-db as postgres.
# Only folders named like a backup (UTC yyyymmdd-HHMMSS) count. A failed run leaves <ts>.tmp behind: the next run
# removes it first, and it is never counted among the 7, never taken as the oldest when WAL is pruned, and never
# the restore test's choice. A lock (logs/base.lock) keeps two runs apart: in logs/, which no container mounts, so
# no container can put a link where this host job opens a file (backups/ is the database container's; C576).
# A failure is one alert a day (ops/backup-alert.sh) and a healthchecks ping (HC_PING_BASE).
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"
ts=$(date -u +%Y%m%d-%H%M%S)
mkdir -p "$BASE/logs"
exec 9>> "$BASE/logs/base.lock"
flock -n 9 || { echo "another base backup is running; this one stops"; exit 0; }
rotate_log base
hc HC_PING_BASE start

on_exit() {
  local rc=$?
  [ "$rc" -ne 0 ] || return 0
  alert fail base "media-library: the base backup failed" \
    "backup-base.sh stopped with exit $rc at $(date '+%F %T'); its output is in logs/base.log. Point-in-time recovery starts from the last good base backup until a run succeeds."
  hc HC_PING_BASE fail
}
trap on_exit EXIT

# The work, inside medialib-db as postgres: $1 the base backup folder, $2 the WAL archive, $3 the new backup's name.
work_sh=$(cat <<'SH'
umask 027
dir=$1 archive=$2 d=$1/$3
for t in "$dir"/*.tmp; do
  [ -e "$t" ] || continue
  echo "removing a failed run's leftover: $t"
  rm -rf "$t"
done
pg_basebackup -D "$d.tmp" -Ft -z -X fetch --checkpoint=fast --manifest-checksums=SHA256
pg_verifybackup -n "$d.tmp"
mv "$d.tmp" "$d"
# pg_basebackup makes its folder 0700 whatever the umask: the install group (the health check) must read it
chmod -R g+rX "$d"
backups() { ls -1d "$dir"/2* | grep -E '/[0-9]{8}-[0-9]{6}$'; }
backups | head -n -7 | xargs -r rm -rf
oldest=$(backups | head -n 1)
lsn=$(sed -n 's/.*"Start-LSN": *"\([0-9A-F/]*\)".*/\1/p' "$oldest/backup_manifest" | head -n 1)
test -n "$lsn" || { echo "no Start-LSN in $oldest/backup_manifest" >&2; exit 1; }
wal=$(psql -X -Atc "SELECT pg_walfile_name('$lsn')")
pg_archivecleanup -x .gz "$archive" "$wal"
SH
)
docker exec -u postgres -e PGAPPNAME=medialib-base medialib-db sh -ec "$work_sh" sh /backups/base /archive "$ts"
echo "base backup ok: $ts"
alert ok base "media-library: the base backup works again" "Base backup $ts is good."
hc HC_PING_BASE
