#!/usr/bin/env bash
# Weekly restore test (DESIGN.md §5.6; cron: 0 4 * * 0, after the backups and
# before Watchtower at 04:30). In a throwaway container with no network:
#   1. PITR path: newest completed base backup + archived WAL replayed to the end,
#      then pg_amcheck --heapallindexed, amcheck's gin_index_check on every GIN index (pg_amcheck checks btree
#      only), audit.verify(), row counts;
#   2. dump path: newest pg_dump restored into a fresh database, audit.verify(),
#      row counts.
# Then it compares:
#   a. the dump's audit chain head (medialib-<ts>.audit-head.json, taken just before the dump) must be in both
#      restored copies, with the same hash and the same number of rows up to it;
#   b. the dump has no more audit.change rows than the PITR copy, every catalog and library table that has rows in
#      the PITR copy has rows in the dump, and the counts differ by at most 100 rows or 20 % (rows deleted after the
#      dump, e.g. by purge-trash, are fine);
#   c. the PITR copy replayed at least up to where the live database was when the test started: before the PITR
#      step it reads the live WAL position, switches to a new WAL file and waits (up to 180 s) until the file
#      holding everything before that position is in the archive (the file of position - 1: on an idle database the
#      position sits on a file boundary, where the switch does nothing and pg_walfile_name names the next, still
#      empty file, archived only once something is written).
# Writes backups/restore-test.json (read by the console's health check). Anything that fails, or a script that stops
# early, writes {"ok": false, ...} with the reasons ("errors"), so an old ok never stays. A failure is one alert a
# day (ops/backup-alert.sh) and a healthchecks ping (HC_PING_RESTORE).
# Runs as the install user (docker access). Nothing touches the live database except reading its WAL position and
# switching to a new WAL file.
set -euo pipefail
# shellcheck source=ops/lib.sh
. "$(dirname "$0")/lib.sh"
IMG=${MEDIALIB_PG_IMAGE:-postgres:18.7-bookworm@sha256:e742a2668255221388004f3a42b6150a2103f5054ab3a4a93ae9e4f01e551c35}
NAME=medialib-restore-test
OUT=$BASE/backups/restore-test.json
WAL_WAIT=${MEDIALIB_WAL_WAIT_S:-180}      # seconds to wait for the live WAL file in the archive
REPLAY_WAIT=${MEDIALIB_REPLAY_WAIT_S:-600}
rotate_log restore-test
hc HC_PING_RESTORE start
started=$(date -u +%FT%TZ)
finished=0 why='' err_line='' work=''
errors=()

json_str() {   # a JSON string's inside: no control characters, \ and " escaped
  local s
  s=$(printf '%s' "$1" | tr '\n\t' '  ' | tr -d '\000-\037')
  s=${s//\\/\\\\}
  printf '%s' "${s//\"/\\\"}"
}
cleanup() {
  docker rm -f -v $NAME >/dev/null 2>&1 || true     # -v: also the empty anonymous volume of the image's VOLUME
  [ -n "$work" ] || return 0
  docker run --rm -v "$work":/w "$IMG" sh -c 'rm -rf /w/*' >/dev/null 2>&1 || true
  rmdir "$work" 2>/dev/null || true
}
# The result goes to a new temp file beside $OUT (created exclusively, never through a link: backups/ is the database
# container's folder), then renamed over $OUT (a rename replaces a link there, it doesn't follow it). Always mode 644,
# whatever cron's umask: nobody but the install user may write the result.
write_out() {   # JSON
  python3 -c 'import os, sys, tempfile
fd, tmp = tempfile.mkstemp(prefix=".restore-test.", suffix=".tmp", dir=os.path.dirname(sys.argv[1]))
os.fchmod(fd, 0o644)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    f.write(sys.argv[2])
os.replace(tmp, sys.argv[1])' "$OUT" "$1"
}
on_exit() {
  local rc=$? e
  if [ "$finished" != 1 ]; then
    [ "$rc" -ne 0 ] || rc=1
    why=${why:-"stopped at line ${err_line:-?} (exit $rc)"}
    e=$(json_str "$why")
    write_out "$(printf '{"ok": false, "started": "%s", "finished": "%s", "error": "%s", "errors": ["%s"]}' \
      "$started" "$(date -u +%FT%TZ)" "$e" "$e")"$'\n' || echo "could not write $OUT" >&2
    echo "restore test FAILED: $why" >&2
  fi
  cleanup
  if [ "$rc" -ne 0 ]; then
    alert fail restore-test "media-library: the restore test failed" "${why:-exit $rc}; details in logs/restore-test.log"
    hc HC_PING_RESTORE fail
  fi
  exit "$rc"
}
fail() { why=$1; exit 1; }
trap 'err_line=$LINENO' ERR
trap on_exit EXIT
work=$(mktemp -d /tmp/medialib-restore.XXXXXX)

# Only completed base backups: a folder named like 20261125-105650 with a backup_manifest (never a failed run's .tmp).
pick_base_sh=$(cat <<'SH'
ls -1d "$1"/2* 2>/dev/null | grep -E '/[0-9]{8}-[0-9]{6}$' | while read -r d; do
  if [ -f "$d/backup_manifest" ]; then echo "$d"; fi
done | tail -n 1
SH
)
base=$(docker exec medialib-db sh -c "$pick_base_sh" sh /backups/base) || true
dump=$(docker exec medialib-db sh -c 'ls -1 "$1"/medialib-*.dump 2>/dev/null | tail -n 1' sh /backups/dumps) || true
[ -n "$base" ] || fail "no base backup yet"
[ -n "$dump" ] || fail "no dump yet"

# The dump's audit chain head: {"id": <int>, "hash": "<hex>", "count": <int>} -> "id hash count" (null for an empty chain)
head_json=$(docker exec medialib-db cat "${dump%.dump}.audit-head.json" 2>/dev/null) || fail "no audit head for $dump"
head_vals=$(printf '%s' "$head_json" | python3 -c '
import json, re, sys
d = json.loads(sys.stdin.read())
i, h, n = d["id"], d["hash"], d["count"]
if i is None and h is None and n == 0:
    print("null null 0")
elif type(i) is int and type(n) is int and isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h):
    print(i, h, n)
else:
    sys.exit(1)
') || fail "unreadable audit head for $dump"
read -r head_id head_hash head_count <<< "$head_vals"

# c. Where the live database is now. Everything before that position must come back in the PITR copy.
live() { docker exec -u postgres -e PGAPPNAME=medialib-restore-test medialib-db psql -X -At -d postgres -c "$1"; }
required_lsn='' segment='' reached=''
if ! required_lsn=$(live "SELECT pg_current_wal_lsn()" 2>&1) || ! [[ "$required_lsn" =~ ^[0-9A-F]+/[0-9A-F]+$ ]]; then
  errors+=("could not read the live WAL position: ${required_lsn:0:200}"); required_lsn=
elif ! live "SELECT pg_switch_wal()" >/dev/null; then
  errors+=("could not switch the live WAL file")
elif ! segment=$(live "SELECT pg_walfile_name('$required_lsn'::pg_lsn - 1)" 2>&1) || ! [[ "$segment" =~ ^[0-9A-F]{24}$ ]]; then
  errors+=("could not name the WAL file of $required_lsn: ${segment:0:200}"); segment=
else
  deadline=$((SECONDS + WAL_WAIT))
  until docker exec medialib-db test -f "/archive/$segment.gz"; do
    if [ "$SECONDS" -ge "$deadline" ]; then
      errors+=("WAL file $segment (live position $required_lsn) not archived after ${WAL_WAIT}s")
      break
    fi
    sleep 3
  done
fi

docker run -d --name $NAME --network none -v "$BASE/backups":/backups:ro -v "$BASE/wal-archive":/archive:ro \
  -v "$work":/restore -e PGDATA=/restore/data "$IMG" sleep infinity >/dev/null \
  || fail "could not start the throwaway container"
# hot_standby off: the server takes connections only once the replay has ended and it was promoted
docker exec $NAME sh -ec "
  mkdir -p \$PGDATA
  tar -xzf $base/base.tar.gz -C \$PGDATA          # -X fetch: the WAL is inside base.tar
  if [ -f $base/pg_wal.tar.gz ]; then mkdir -p \$PGDATA/pg_wal; tar -xzf $base/pg_wal.tar.gz -C \$PGDATA/pg_wal; fi
  printf '%s\n' \"restore_command = 'gzip -dc /archive/%f.gz > %p'\" \"recovery_target_action = 'promote'\" \
    \"hot_standby = off\" \"archive_mode = off\" \"listen_addresses = ''\" \"hba_file = '/restore/hba'\" >> \$PGDATA/postgresql.auto.conf
  printf 'local all all trust\n' > /restore/hba
  touch \$PGDATA/recovery.signal
  chown -R postgres:postgres /restore; chmod 700 \$PGDATA
" || fail "could not unpack $base"
t0=$(date +%s)
docker exec -u postgres $NAME pg_ctl -D /restore/data -w -t 600 -l /restore/log start >/dev/null || fail "PITR start failed"
q() { docker exec -u postgres $NAME psql -X -At -d "$1" -c "$2"; }
i=0       # a safety net: never go on while the server still replays WAL
until [ "$(q postgres 'SELECT pg_is_in_recovery()' 2>/dev/null)" = f ]; do
  i=$((i + 1)); [ "$i" -lt "$REPLAY_WAIT" ] || fail "PITR still replaying WAL after ${REPLAY_WAIT}s"
  sleep 1
done
pitr_s=$(( $(date +%s) - t0 ))
replayed=$(q postgres "SELECT pg_last_wal_replay_lsn()") || fail "PITR replay position unreadable"
if [ -n "$required_lsn" ] && [ -n "$replayed" ]; then
  reached=$(q postgres "SELECT pg_wal_lsn_diff('$replayed', '$required_lsn') >= 0") || fail "PITR replay position check failed"
fi

head_check() {   # DB -> "ok <id>" or "mismatch: <what psql said>"
  local out
  if [ "$head_id" = null ]; then echo "ok empty"; return 0; fi
  out=$(q "$1" "SELECT id = $head_id AND encode(hash, 'hex') = '$head_hash' AND row_count = $head_count FROM audit.head($head_id)" 2>&1) || true
  if [ "$out" = t ]; then echo "ok $head_id"; else echo "mismatch: ${out:-no row}"; fi
}
COUNTS="SELECT string_agg(format('\"%s\": %s', t, n), ', ') FROM (SELECT n.nspname || '.' || c.relname AS t, (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM %I.%I', n.nspname, c.relname), false, true, '')))[1]::text::int AS n FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'r' AND n.nspname IN ('catalog', 'library', 'audit', 'ingest', 'meta') ORDER BY 1) x"
pitr_chain=$(q medialib "SELECT coalesce(first_bad::text, 'ok') || ' ' || checked FROM audit.verify()") || fail "PITR audit.verify failed"
pitr_counts=$(q medialib "$COUNTS") || fail "PITR counts failed"
pitr_head=$(head_check medialib)
docker exec -u postgres $NAME pg_amcheck --install-missing --heapallindexed -d medialib >/dev/null || fail "pg_amcheck found corruption"
# GIN indexes (the title/person trigram and review search ones): pg_amcheck checks btree only; amcheck, which
# pg_amcheck has just installed, has gin_index_check since PostgreSQL 18. It raises an error on corruption.
gin=$(q medialib "SELECT count(gin_index_check(c.oid)) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_am a ON a.oid = c.relam WHERE a.amname = 'gin'") \
  || fail "GIN index check found corruption"
checksums=$(q medialib "SHOW data_checksums") || fail "PITR data_checksums unreadable"

t0=$(date +%s)
q postgres "CREATE DATABASE dumpcheck TEMPLATE template0" >/dev/null || fail "could not create the database for the dump"
docker exec -u postgres $NAME pg_restore --exit-on-error -d dumpcheck "$dump" || fail "pg_restore of $dump failed"
dump_s=$(( $(date +%s) - t0 ))
dump_chain=$(q dumpcheck "SELECT coalesce(first_bad::text, 'ok') || ' ' || checked FROM audit.verify()") || fail "dump audit.verify failed"
dump_counts=$(q dumpcheck "$COUNTS") || fail "dump counts failed"
dump_head=$(head_check dumpcheck)

# The comparisons and the JSON. Exit 0: everything passed; 3: written with ok false and the reasons printed.
report_py=$(cat <<'PY'
import json, os, sys, tempfile
E = os.environ
errors = [e for e in E["R_ERRORS"].split("\n") if e]


def rows(frag, what):
    try:
        return {k: int(v) for k, v in json.loads("{" + frag + "}").items()}
    except (ValueError, TypeError, AttributeError):
        errors.append(what + " row counts unreadable")
        return {}


pitr_rows, dump_rows = rows(E["R_PITR_COUNTS"], "PITR"), rows(E["R_DUMP_COUNTS"], "dump")
for name, chain in (("PITR", E["R_PITR_CHAIN"]), ("dump", E["R_DUMP_CHAIN"])):
    if not chain.startswith("ok "):
        errors.append(name + " audit chain broken: " + chain)
if E["R_CHECKSUMS"] != "on":
    errors.append("PITR data_checksums is " + (E["R_CHECKSUMS"] or "unknown"))
for name, head in (("PITR", E["R_PITR_HEAD"]), ("dump", E["R_DUMP_HEAD"])):
    if not head.startswith("ok "):
        errors.append(name + " audit head: " + head)
if pitr_rows and dump_rows:
    p, d = pitr_rows.get("audit.change", 0), dump_rows.get("audit.change", 0)
    if d > p:
        errors.append("audit.change: the dump has {} rows, more than PITR ({})".format(d, p))
    for t in sorted(pitr_rows):
        if not t.startswith(("catalog.", "library.")) or pitr_rows[t] == 0:
            continue
        p, d = pitr_rows[t], dump_rows.get(t, 0)
        if d == 0:
            errors.append("{}: empty in the dump, {} rows in PITR".format(t, p))
        elif abs(p - d) > max(100, 0.2 * max(p, d)):
            errors.append("{}: dump {} rows, PITR {}".format(t, d, p))
if E["R_REQUIRED_LSN"]:
    if not E["R_REPLAYED"]:
        errors.append("PITR replay position unknown")
    elif E["R_REACHED"] != "t":
        errors.append("PITR replayed to {}, short of the live position {}".format(E["R_REPLAYED"], E["R_REQUIRED_LSN"]))
errors = [" ".join(e.split())[:500] for e in errors]
out = {"ok": not errors, "started": E["R_STARTED"], "finished": E["R_FINISHED"], "errors": errors,
       "pitr": {"base": E["R_BASE"], "seconds": int(E["R_PITR_S"]), "audit": E["R_PITR_CHAIN"], "amcheck": "ok",
                "gin_check": "ok " + E["R_GIN"], "data_checksums": E["R_CHECKSUMS"], "audit_head": E["R_PITR_HEAD"],
                "required_lsn": E["R_REQUIRED_LSN"] or None, "wal_file": E["R_SEGMENT"] or None,
                "replayed_to": E["R_REPLAYED"] or None, "rows": pitr_rows},
       "dump": {"file": E["R_DUMP"], "seconds": int(E["R_DUMP_S"]), "audit": E["R_DUMP_CHAIN"],
                "audit_head": E["R_DUMP_HEAD"], "rows": dump_rows}}
fd, tmp = tempfile.mkstemp(prefix=".restore-test.", suffix=".tmp", dir=os.path.dirname(E["R_OUT"]))   # write_out
os.fchmod(fd, 0o644)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    json.dump(out, f, indent=1)
    f.write("\n")
os.replace(tmp, E["R_OUT"])
print("; ".join(errors))
sys.exit(3 if errors else 0)
PY
)
rc=0
problems=$(R_ERRORS=$(printf '%s\n' "${errors[@]+"${errors[@]}"}") R_STARTED=$started R_FINISHED=$(date -u +%FT%TZ) \
  R_BASE=$base R_PITR_S=$pitr_s R_PITR_CHAIN=$pitr_chain R_CHECKSUMS=$checksums R_GIN=$gin R_PITR_HEAD=$pitr_head \
  R_REQUIRED_LSN=$required_lsn R_SEGMENT=$segment R_REPLAYED=$replayed R_REACHED=$reached \
  R_PITR_COUNTS=$pitr_counts R_DUMP=$dump R_DUMP_S=$dump_s R_DUMP_CHAIN=$dump_chain R_DUMP_HEAD=$dump_head \
  R_DUMP_COUNTS=$dump_counts R_OUT=$OUT python3 -c "$report_py") || rc=$?
case "$rc" in
  0) finished=1 ;;
  3) finished=1; why=$problems; echo "restore test FAILED: $problems" >&2; exit 1 ;;
  *) fail "could not write the result (exit $rc)" ;;
esac
echo "restore test: ok (PITR ${pitr_s}s, dump ${dump_s}s) -> $OUT"
alert ok restore-test "media-library: the restore test works again" "The restore test of $dump passed."
hc HC_PING_RESTORE
