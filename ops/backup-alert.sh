#!/usr/bin/env bash
# Alerts for the backups and the console's health checks (DESIGN.md §5.8). The backup jobs run from the install
# user's cron, which nobody reads, so a failure has to be sent somewhere.
#
#   backup-alert.sh fail KIND TITLE [BODY]   an alert, at most one per KIND and day: a dump that fails at all four
#                                            runs of a day is told once that day
#   backup-alert.sh ok KIND TITLE [BODY]     KIND works again after a failure: one note; nothing when KIND had not
#                                            failed
#   backup-alert.sh health                   reads /api/health (cron: hourly). Each failing check is a 'fail' of
#                                            KIND health-<check name>, each check that passes again an 'ok'; a
#                                            console that does not answer is a 'fail' of health-console. Exits 0
#                                            when every check passes, 1 otherwise.
#
# KIND: lower-case letters, digits and dashes (dump, base, restore-test, health-...). Settings in <install dir>/.env:
#   ALERT_COMMAND  a command line that gets the title and the body as its last two arguments (e.g. a notifier).
#                  Empty or unset: the alert is only printed to the job's log.
#   HEALTH_URL     default http://127.0.0.1:8099/api/health
# The day of the last alert is kept in <install dir>/logs/alert-memos/KIND (logs/: no container mounts it, so no
# container can put a link where this job writes; state/ is the console's). Titles name the check only, never a
# value from a secret. fail and ok always exit 0, so they never fail the script that calls them.
set -uo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"
MEMOS=$BASE/logs/alert-memos

send() {        # TITLE BODY: through ALERT_COMMAND, or into the log only
  local cmd
  cmd=$(env_val ALERT_COMMAND)
  if [ -z "$cmd" ]; then
    echo "backup-alert: (no ALERT_COMMAND set) $1: $2"
    return 0
  fi
  # shellcheck disable=SC2016  # $@ is for the inner shell
  sh -c "$cmd"' "$@"' alert-command "$1" "$2" || { echo "backup-alert: ALERT_COMMAND failed; not sent: $1" >&2; return 1; }
}

fail_or_ok() {  # fail|ok KIND TITLE BODY
  local what=$1 kind=$2 title=$3 body=${4:-} memo today day state
  [[ "$kind" =~ ^[a-z][a-z0-9-]*$ ]] || { echo "backup-alert: bad KIND '$kind'" >&2; return 0; }
  memo=$MEMOS/$kind
  today=$(date +%F)
  # The memo holds "<day> fail" (told that day, not fixed yet) or "<day> ok" (told, and fixed again that day). One
  # alert a day per KIND even when a check flaps: a fail after an ok on the same day is not told again.
  { read -r day state < "$memo"; } 2>/dev/null || { day=; state=; }   # no memo yet: silent (the redirection fails first)
  if [ "$what" = fail ]; then
    if [ "$day" = "$today" ]; then
      echo "backup-alert: $kind already told today, not again: $title"
    elif send "$title" "$body"; then
      mkdir -p "$MEMOS" && printf '%s fail\n' "$today" > "$memo"
      echo "backup-alert: sent: $title"
    fi
  elif [ -n "$day" ] && [ "${state:-fail}" = fail ]; then
    if send "$title" "$body"; then
      if [ "$day" = "$today" ]; then printf '%s ok\n' "$today" > "$memo"; else rm -f "$memo"; fi
      echo "backup-alert: sent: $title"
    fi
  elif [ -n "$day" ] && [ "$day" != "$today" ]; then
    rm -f "$memo"          # an ok of an earlier day: nothing left to remember
  fi
  return 0
}

# The checks of one /api/health answer as lines "fail|ok <TAB> slug <TAB> name <TAB> detail"; exit 1 when the answer
# is not the health JSON.
parse_health_py=$(cat <<'PY'
import json, re, sys
try:
    data = json.loads(sys.stdin.read())
    checks = data["checks"]
    rows = []
    for c in checks:
        name = " ".join(str(c["name"]).split())
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60].strip("-") or "check"
        detail = " ".join(str(c.get("detail", "")).split())[:500]
        rows.append("\t".join(("ok" if c["ok"] is True else "fail", slug, name, detail)))
except (ValueError, KeyError, TypeError) as e:
    print("unreadable answer: " + type(e).__name__)
    sys.exit(1)
print("\n".join(rows))
PY
)

health() {
  local url answer rows rc=0 what slug name detail seen=" " memo kind
  rotate_log health
  hc HC_PING_HEALTH start
  url=$(env_val HEALTH_URL)
  url=${url:-http://127.0.0.1:8099/api/health}
  echo "health $(date -u +%FT%TZ) $url"
  # /api/health answers 503 with the same JSON when a check fails, so no -f here. It waits at most a few seconds for
  # the database itself, so a database that is down shows as "database reachable" failing, not as a silent console.
  if ! answer=$(curl -sS -m 45 "$url" 2>&1); then
    fail_or_ok fail health-console "media-library: the console does not answer" \
      "GET $url: ${answer:0:300}"
    hc HC_PING_HEALTH fail
    return 1
  fi
  if ! rows=$(printf '%s' "$answer" | python3 -c "$parse_health_py"); then
    fail_or_ok fail health-console "media-library: the console does not answer" "GET $url: $rows"
    hc HC_PING_HEALTH fail
    return 1
  fi
  fail_or_ok ok health-console "media-library: the console answers again" "GET $url works."
  while IFS=$'\t' read -r what slug name detail; do
    [ -n "$slug" ] || continue
    seen="$seen$slug "
    if [ "$what" = ok ]; then
      fail_or_ok ok "health-$slug" "media-library: $name passes again" "$detail"
    else
      rc=1
      echo "failing: $name: $detail"
      fail_or_ok fail "health-$slug" "media-library: $name failing" "$detail"
    fi
  done <<< "$rows"
  # A check that failed and is no longer listed (e.g. 'database reachable'): told as fixed once every check passes.
  if [ "$rc" -eq 0 ]; then
    for memo in "$MEMOS"/health-*; do
      [ -e "$memo" ] || continue
      kind=${memo##*/}
      case "$seen" in *" ${kind#health-} "*) continue ;; esac
      [ "$kind" = health-console ] && continue
      fail_or_ok ok "$kind" "media-library: ${kind#health-} passes again" "Every health check passes."
    done
    hc HC_PING_HEALTH
    echo "health: every check passes"
  else
    hc HC_PING_HEALTH fail
  fi
  return "$rc"
}

case "${1:-}" in
  fail|ok) fail_or_ok "$1" "${2:-}" "${3:-}" "${4:-}"; exit 0 ;;
  health) health; exit $? ;;
  *) echo "usage: backup-alert.sh fail|ok KIND TITLE [BODY] | health" >&2; exit 0 ;;
esac
