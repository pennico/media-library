#!/usr/bin/env bash
# Logical backup (DESIGN.md §5.5): pg_dump -Fc + roles, 4x a day at :05, ten
# minutes before each run of the host's file backup (e.g. cron 5 3,9,15,21 * * *). Keeps 14 days.
# Runs as the install user (docker access); everything happens inside medialib-db as postgres.
#
#   ops/backup-dump.sh                       into backups/dumps/, pruned after 14 days
#   ops/backup-dump.sh --pre-update [LABEL]  into backups/pre-update/, never pruned (remove old ones by hand): the
#                                            way back before an update. Prints the dump's path on its last line.
#
# Each dump has its audit chain head beside it (medialib-<ts>.audit-head.json: id, hash, count), taken just
# before pg_dump, so every row up to it is in the dump. The restore test checks it in the restored copies.
# A failure is one alert a day (ops/backup-alert.sh) and a healthchecks ping (HC_PING_DUMP), and a note once it
# works again. A pre-update dump does not ping.
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"
ts=$(date -u +%Y%m%d-%H%M%S)
mode=normal dir=/backups/dumps name=$ts
if [ "${1:-}" = --pre-update ]; then
  mode=pre-update dir=/backups/pre-update
  label=$(printf '%s' "${2:-}" | tr -c 'A-Za-z0-9._-' '-')
  [ -z "$label" ] || name=$ts-$label
fi
[ "$mode" = pre-update ] || rotate_log dump
[ "$mode" = pre-update ] || hc HC_PING_DUMP start

on_exit() {
  local rc=$?
  [ "$rc" -ne 0 ] || return 0
  alert fail dump "media-library: the database dump failed" \
    "backup-dump.sh${opt} stopped with exit $rc at $(date '+%F %T'); its output is in backups/dump.log (or the update's). The dumps made before stay in backups/dumps/."
  [ "$mode" = pre-update ] || hc HC_PING_DUMP fail
}
opt=; [ "$mode" = normal ] || opt=" --pre-update"
trap on_exit EXIT

# The work, inside medialib-db as postgres: $1 the folder, $2 the name (<ts> or <ts>-<label>), $3 1 = prune.
work_sh=$(cat <<'SH'
umask 027
dir=$1 name=$2
# a new folder takes the group (and setgid) of backups/; a chmod here would drop the setgid bit (no CAP_FSETID)
if [ ! -d "$dir" ]; then (umask 007; mkdir -p "$dir"); fi
head=$dir/medialib-$name.audit-head.json
psql -X -At -v ON_ERROR_STOP=1 -d medialib \
  -c "SELECT json_build_object('id', id, 'hash', encode(hash, 'hex'), 'count', row_count) FROM audit.head()" > "$head.tmp"
test -s "$head.tmp" || { echo "no audit head from the database" >&2; rm -f "$head.tmp"; exit 1; }
mv "$head.tmp" "$head"
pg_dump -Fc -d medialib -f "$dir/medialib-$name.dump.tmp"
mv "$dir/medialib-$name.dump.tmp" "$dir/medialib-$name.dump"
pg_dumpall --globals-only --no-role-passwords -f "$dir/globals-$name.sql"
if [ "$3" = 1 ]; then
  find "$dir" -type f \( -name 'medialib-*.dump' -o -name 'medialib-*.audit-head.json' -o -name 'medialib-*.tmp' \
    -o -name 'globals-*.sql' \) -mtime +14 -delete
fi
SH
)
prune=1; [ "$mode" = normal ] || prune=0
docker exec -u postgres -e PGAPPNAME=medialib-dump medialib-db sh -ec "$work_sh" sh "$dir" "$name" "$prune"
echo "dump ok: medialib-$name.dump"
if [ "$mode" = normal ]; then
  alert ok dump "media-library: the database dump works again" "Dump medialib-$name.dump is good."
  hc HC_PING_DUMP
else
  alert ok dump "media-library: the database dump works again" "Pre-update dump medialib-$name.dump is good."
  echo "$BASE/backups/pre-update/medialib-$name.dump"
fi
