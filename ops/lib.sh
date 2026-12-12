# Shared bits of the ops scripts. Sourced by them, never run on its own.
#
#   OPS    this folder (<install dir>/app/ops)
#   BASE   the install folder: MEDIALIB_DIR, else two levels up from here
#   env_val KEY [FILE]   a value from <install dir>/.env (or FILE); empty when it is not there
#   hc KEY [start|fail]  a healthchecks ping to the URL KEY names in secrets/healthchecks.env
#   rotate_log NAME      logs/NAME.log above 1 MB becomes NAME.log.1 (one old copy is kept)
#   alert ...            ops/backup-alert.sh with the same arguments; never fails
# shellcheck shell=bash
OPS=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BASE=${MEDIALIB_DIR:-$(cd "$OPS/../.." && pwd)}

env_val() {   # KEY=value or KEY="value with spaces", an inline " # comment" dropped
  local file=${2:-$BASE/.env} v
  [ -r "$file" ] || return 0
  v=$(grep -E "^$1=" "$file" | tail -n 1 | cut -d= -f2-) || true
  v=${v%% #*}; v="${v%"${v##*[![:space:]]}"}"; v=${v#\"}; v=${v%\"}; v=${v#\'}; v=${v%\'}
  printf '%s' "$v"
}

# A ping never fails the job: a missing file or key means no ping, and a ping that does not go through is only logged.
hc() {
  local url
  url=$(env_val "$1" "$BASE/secrets/healthchecks.env")
  [ -n "$url" ] || return 0
  [ -z "${2:-}" ] || url=${url%/}/$2
  curl -fsS -m 10 --retry 3 -o /dev/null "$url" || echo "healthchecks ping $1 ${2:-success} did not go through" >&2
  return 0
}

# Cron appends each job's output to logs/<job>.log: a folder of the install user that no container mounts, so no
# container can put a link where cron writes (backups/ is the database container's). Above 1 MB the log moves to
# <job>.log.1 (the one before is dropped), and this run's output goes on in a new <job>.log.
rotate_log() {
  local f=$BASE/logs/$1.log size
  [ -f "$f" ] || return 0
  size=$(wc -c < "$f" 2>/dev/null) || return 0
  [ "$size" -gt 1048576 ] || return 0
  mv -f "$f" "$f.1" || return 0
  if [ /dev/stdout -ef "$f.1" ]; then exec >> "$f"; fi
  if [ /dev/stderr -ef "$f.1" ]; then exec 2>> "$f"; fi
  return 0
}

alert() {
  bash "$OPS/backup-alert.sh" "$@" || true
}
