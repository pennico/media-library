#!/usr/bin/env bash
# Update the install to a tagged release (or a commit on main), or go back one step.
#
#   deploy/update.sh [--src CLONE] [--dry-run] [--task ID] <tag|sha>
#   deploy/update.sh [--dry-run] [--task ID] --rollback
#
# Run it from the install folder (docker-compose.yml, .env, app/), or set MEDIALIB_DIR to it.
# The code comes from a git clone of this repository: --src, or MEDIALIB_SRC in .env.
#
# An update:
#   1. refuses a source clone with changes to tracked files, fetches origin's tags, and refuses a revision
#      that is not on origin/main (a tag must point to such a commit); a revision that is not a v* tag is
#      only warned about;
#   2. takes a pre-update dump with the installed code's ops/backup-dump.sh (backups/pre-update/, never
#      pruned; an older backup-dump.sh writes a normal dump into backups/dumps/ instead); no dump, no update;
#   3. writes the revision with git archive into app.new/, plus app.new/REVISION (git describe on its first
#      line, the full commit id on its second: what is installed, even when a tag moves later);
#   4. keeps the installed code as app.prev/ (the one before it is removed) and moves app.new/ to app/;
#   5. installs a changed deploy/docker-compose.yml (the old one stays as docker-compose.yml.prev) and then
#      brings medialib-db up to it (a new image or setting recreates it; unchanged, nothing happens);
#   6. builds (with --pull: the newest image of the base tag), migrates, starts the console, and waits up to
#      120 s for /healthz to report the new revision.
#      Otherwise it prints the rollback command and exits 1.
# --rollback swaps app/ and app.prev/ (and docker-compose.yml.prev, then brings the database up to it) back, builds
# (from the cached base image, no --pull, so a rollback needs no registry) and starts. A migration that
# ran since cannot be undone that way: restore the pre-update dump (docs/INSTALL.md).
# --dry-run runs the checks (they change nothing in the install) and prints every other step.
# One update or rollback at a time: a second one stops at once and changes nothing (logs/deploy.lock, held for the
# whole run; the file names the run that holds it). Other tools that deploy this install take the same lock.
#
# Change record (optional): when CHANGE_RECORD in .env (or the environment) names an executable, every update or
# rollback that took the lock runs it once when it ends, so a host audit tool can match what changed to a deploy:
#   $CHANGE_RECORD --source deploy --action deploy --name <install folder's name> [--task ID] --started <epoch>
#                  --result OK|FAIL|ROLLED-BACK|ROLLBACK-FAILED|INTERRUPTED -- [compose:<install folder's name>]
# The item is given only when docker-compose.yml changed during the run. --task ID (or DEPLOY_TASK) is a change
# ticket: a letter C, T, R or S and 1-5 digits; another value is left out. The recorder is stopped after
# CHANGE_RECORD_WAIT seconds (environment only, default 30; KILL 5 s later) and its exit status is ignored: it never
# fails an update. Unset: no record.
#
# Environment: MEDIALIB_DIR (the install folder), HEALTHZ_URL (default http://127.0.0.1:8099/healthz),
# HEALTHZ_WAIT (seconds, default 120), CHANGE_RECORD, CHANGE_RECORD_WAIT, DEPLOY_TASK.
set -euo pipefail

usage() {
  sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'
  exit "${1:-2}"
}

say() { printf 'update: %s\n' "$*"; }
die() { printf 'update: %s\n' "$*" >&2; exit 1; }

# A step that changes something: printed in a dry run, run otherwise.
step() {
  if [ "$dry" = 1 ]; then
    say "would run: $*"
  else
    say "$*"
    "$@"
  fi
}

val() {   # KEY=value or KEY="value with spaces" from .env, an inline " # comment" dropped
  local v; v=$(grep -E "^$1=" .env | tail -1 | cut -d= -f2-) || true
  v=${v%% #*}; v="${v%"${v##*[![:space:]]}"}"; v=${v#\"}; v=${v%\"}; printf '%s' "$v"
}

# Wait until /healthz answers with this revision (empty: any answer). 0 when it did.
wait_healthy() {
  local want=$1 url=${HEALTHZ_URL:-http://127.0.0.1:8099/healthz} wait=${HEALTHZ_WAIT:-120}
  local end=$((SECONDS + wait)) got=""
  while :; do
    if body=$(curl -fsS -m 5 "$url" 2>/dev/null); then
      got=$(printf '%s' "$body" | python3 -c 'import json, sys; print(json.load(sys.stdin).get("revision") or "")' \
        2>/dev/null) || got=""
      if [ -z "$want" ] || [ "$got" = "$want" ]; then
        say "the console answers, revision ${got:-unknown}"
        return 0
      fi
    fi
    [ "$SECONDS" -ge "$end" ] && break
    sleep 2
  done
  say "after ${wait} s the console does not answer with revision ${want:-(any)} (last seen: ${got:-no answer})"
  return 1
}

newest_pre_update() {
  local f newest=""
  for f in backups/pre-update/medialib-*.dump; do
    [ -f "$f" ] || continue
    if [ -z "$newest" ] || [ "$f" -nt "$newest" ]; then newest=$f; fi
  done
  printf '%s' "${newest:-none in backups/pre-update/}"
}

names() { (cd "$1" && for f in *; do printf '%s\n' "$f"; done | sort); }

swap() {   # swap two paths through a temporary name
  step mv "$1" "$1.swap"
  step mv "$2" "$1"
  step mv "$1.swap" "$2"
}

rollback() {
  [ -d app.prev ] || die "no app.prev/ to go back to"
  local from to
  from=$(head -1 app/REVISION 2>/dev/null || echo unknown)
  to=$(head -1 app.prev/REVISION 2>/dev/null || echo unknown)
  say "going back from $from to $to"
  local newer=""   # migrations the code being left has and the one going back to has not
  if [ -d app/migrations ] && [ -d app.prev/migrations ]; then
    newer=$(comm -23 <(names app/migrations) <(names app.prev/migrations) | head -5)
  fi
  swap app app.prev
  if [ -f docker-compose.yml.prev ]; then
    say "the compose file goes back too"
    swap docker-compose.yml docker-compose.yml.prev
    step docker compose up -d --wait db || say "the database did not come up with the old compose file: docker compose ps db"
  fi
  step docker compose build app
  step docker compose up -d app
  if [ "$dry" = 0 ]; then
    if [ -f app/REVISION ]; then wait_healthy "$to" || true; else wait_healthy "" || true; fi
  fi
  if [ -n "$newer" ]; then
    say "migrations ran since: $(echo "$newer" | tr '\n' ' ')"
    say "the code you went back to may not read the database: restore the pre-update dump (docs/INSTALL.md):"
  else
    say "if a migration ran since, restore the pre-update dump (docs/INSTALL.md):"
  fi
  say "  $(newest_pre_update)"
}

update() {
  local want=$1
  [ -n "$src" ] || src=$(val MEDIALIB_SRC)
  [ -n "$src" ] || die "no source clone: give --src CLONE or set MEDIALIB_SRC in .env"
  git -C "$src" rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "$src is not a git clone"
  [ -d app ] || die "no app/ here: a first install follows docs/INSTALL.md"

  if [ -n "$(git -C "$src" status --porcelain --untracked-files=no)" ]; then
    git -C "$src" status --short --untracked-files=no >&2
    die "the source clone has changes to tracked files: commit or drop them first"
  fi
  say "fetching tags from origin"
  git -C "$src" fetch --quiet --tags origin
  local rev
  rev=$(git -C "$src" rev-parse --verify --quiet "$want^{commit}") || die "no such revision: $want"
  git -C "$src" merge-base --is-ancestor "$rev" origin/main ||
    die "$want ($rev) is not on origin/main: only revisions on main are deployed"
  if [[ $want != v* ]] || ! git -C "$src" show-ref --verify --quiet "refs/tags/$want"; then
    say "warning: $want is not a release tag (v*): deploying a commit on main"
  fi
  local revision label
  revision=$(git -C "$src" describe --tags --always "$rev")
  label=$(printf '%s' "to-$revision" | tr -c 'A-Za-z0-9._-' '_')
  say "updating $(head -1 app/REVISION 2>/dev/null || echo '(no REVISION)') -> $revision ($rev)"

  # 1. the pre-update dump, with the installed code's script
  local dumper=app/ops/backup-dump.sh out
  [ -f "$dumper" ] || die "no $dumper: cannot take the pre-update dump"
  if grep -q -- '--pre-update' "$dumper"; then
    if [ "$dry" = 1 ]; then
      say "would run: bash $dumper --pre-update $label"
    else
      say "pre-update dump"
      out=$(bash "$dumper" --pre-update "$label") || { printf '%s\n' "$out"; die "the pre-update dump failed: nothing changed"; }
      printf '%s\n' "$out"
      say "pre-update dump: $(printf '%s\n' "$out" | tail -1)"
    fi
  else
    if [ "$dry" = 1 ]; then
      say "would run: bash $dumper   (it has no --pre-update yet: a normal dump in backups/dumps/)"
    else
      say "pre-update dump (this backup-dump.sh has no --pre-update: a normal dump in backups/dumps/, pruned after"
      say "14 days; copy it to backups/pre-update/ to keep it)"
      bash "$dumper" || die "the dump failed: nothing changed"
    fi
  fi

  # 2. the new code beside the old
  step rm -rf app.new
  step mkdir app.new
  if [ "$dry" = 1 ]; then
    say "would run: git -C $src archive $rev | tar -x -C app.new"
    say "would write app.new/REVISION: $revision $rev"
  else
    say "git archive $rev -> app.new/"
    git -C "$src" archive "$rev" | tar -x -C app.new
    printf '%s\n%s\n' "$revision" "$rev" > app.new/REVISION
  fi
  step rm -rf app.prev
  step mv app app.prev
  step mv app.new app

  # 3. the compose file, when the release changed it; the database follows it before the migration
  local compose_changed=0
  if [ "$dry" = 1 ]; then
    say "would install the release's deploy/docker-compose.yml if it differs (the old one as docker-compose.yml.prev)"
    say "would then run: docker compose up -d --wait db (recreates medialib-db only when its image or settings changed)"
  elif cmp -s app/deploy/docker-compose.yml docker-compose.yml; then
    rm -f docker-compose.yml.prev
  else
    cp -p docker-compose.yml docker-compose.yml.prev
    cp app/deploy/docker-compose.yml docker-compose.yml
    compose_changed=1
    say "the compose file changed: installed the new one, the old one is docker-compose.yml.prev"
  fi

  # 4. build, migrate, start, check. From here on the new code is in app/: any failure says how to go back.
  if [ "$compose_changed" = 1 ]; then
    step docker compose up -d --wait db || went_wrong "the database did not come up with the new compose file"
  fi
  # --pull: the base image is pinned by tag only, so each update also takes that tag's latest (patched) image.
  step docker compose build --pull app || went_wrong "the build failed (the console still runs the old image)"
  step docker compose run --rm tools migrate || went_wrong "the migration failed (each migration is one transaction: a failed one left nothing behind, earlier ones of this update stay)"
  step docker compose up -d app || went_wrong "the console did not start"
  [ "$dry" = 1 ] && { say "would wait for /healthz to report $revision"; return 0; }
  wait_healthy "$revision" || went_wrong "the update did not come up"
  say "done: $revision is running; the code before it is in app.prev/"
}

went_wrong() {   # after the swap: what failed, and the way back
  say "$1. To go back:"
  say "  ${MEDIALIB_DIR:+MEDIALIB_DIR=$MEDIALIB_DIR }$self --rollback"
  say "and, if a migration ran, restore the pre-update dump (docs/INSTALL.md, Rollback): $(newest_pre_update)"
  exit 1
}

compose_sum() { sha256sum < docker-compose.yml 2>/dev/null || echo none; }

# The change record of this run (see the header); never changes the run's exit status. Run from the EXIT trap.
# shellcheck disable=SC2317
record() {
  local rc=$1 recorder result name items=() args=() id
  recorder=${CHANGE_RECORD:-$(val CHANGE_RECORD)}
  [ -n "$recorder" ] || return 0
  [ -x "$recorder" ] || { say "note: CHANGE_RECORD $recorder is not executable: no change record"; return 0; }
  if [ "$mode" = rollback ]; then result=ROLLED-BACK; [ "$rc" = 0 ] || result=ROLLBACK-FAILED
  else result=OK; [ "$rc" = 0 ] || result=FAIL; fi
  [ -z "$signalled" ] || result=INTERRUPTED
  name=$(basename "$PWD")
  if [[ $name =~ ^[a-z0-9][a-z0-9._-]{0,63}$ ]]; then
    args=(--name "$name")
    [ "$(compose_sum)" = "$compose0" ] || items=("compose:$name")
  else
    say "note: the install folder's name $name is not one a change record takes: the record names no app"
  fi
  if [[ $task =~ ^[CTRS][0-9]{1,5}$ ]]; then args+=(--task "$task")
  elif [ -n "$task" ]; then say "note: $task is not a change ticket id: the change record names none"; fi
  if id=$(timeout -k 5 "${CHANGE_RECORD_WAIT:-30}" "$recorder" --source deploy --action deploy "${args[@]}" \
      --started "$t0" --result "$result" -- "${items[@]}" </dev/null); then
    say "change record $id ($result${items:+, ${items[*]}})"
  else
    say "note: no change record written (the ${mode} itself is not affected)"
  fi
}

# shellcheck disable=SC2317
on_exit() {
  local rc=$?
  record "$rc" || true
  exit "$rc"
}

main() {
  self=$0 src="" dry=0 mode=update want="" task=${DEPLOY_TASK:-} signalled=""
  while [ $# -gt 0 ]; do
    case $1 in
      --src) [ $# -ge 2 ] || usage; src=$2; shift 2 ;;
      --src=*) src=${1#--src=}; shift ;;
      --dry-run) dry=1; shift ;;
      --rollback) mode=rollback; shift ;;
      --task) [ $# -ge 2 ] || usage; task=$2; shift 2 ;;
      --task=*) task=${1#--task=}; shift ;;
      -h|--help) usage 0 ;;
      -*) usage ;;
      *) [ -z "$want" ] || usage; want=$1; shift ;;
    esac
  done
  if [ -n "${MEDIALIB_DIR:-}" ]; then cd "$MEDIALIB_DIR"; fi
  if [ ! -f docker-compose.yml ] || [ ! -f .env ]; then
    die "run it from the install folder (docker-compose.yml, .env) or set MEDIALIB_DIR"
  fi
  [ "$dry" = 1 ] && say "dry run: nothing in $(pwd) changes"
  if [ "$dry" = 0 ]; then
    mkdir -p logs
    exec 9>>logs/deploy.lock
    flock -n 9 || die "another deploy or rollback runs ($(head -n 1 logs/deploy.lock 2>/dev/null)): nothing changed"
    printf '%s %s pid %s\n' "$(date '+%F %T')" "${want:-rollback}" "$$" > logs/deploy.lock
    t0=$(date +%s) compose0=$(compose_sum)
    trap on_exit EXIT
    trap 'signalled=1; exit 143' TERM INT HUP
  fi
  if [ "$mode" = rollback ]; then
    [ -z "$want" ] || usage
    rollback
  else
    [ -n "$want" ] || usage
    update "$want"
  fi
}

# Bash reads a script as it runs, and an update replaces app/: everything above is read before main starts.
main "$@"
exit
