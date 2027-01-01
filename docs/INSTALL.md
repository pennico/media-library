# Install

media-library runs as one Docker Compose project: `medialib-db` (PostgreSQL
18.7, no host port) and `medialib-app` (the console on `127.0.0.1:8099`),
plus a one-off `tools` service for bootstrap, migrations and imports. Tailscale
Serve publishes the console on your tailnet only.

Needs: Linux with Docker Compose v2, Tailscale, `git`, `python3` (for the
password helper), about 800 MB of RAM to spare.

## 1. Folder, code and secrets

```bash
BASE=/srv/media-library            # any folder; the examples use this one
sudo install -d -o "$USER" -g "$USER" -m 750 "$BASE"
git clone https://github.com/pennico/media-library.git "$BASE/src"   # the source; updates come from it
cd "$BASE"
TAG=$(git -C src describe --tags --abbrev=0)   # the latest release, e.g. v1.1.0
mkdir app && git -C src archive "$TAG" | tar -x -C app && echo "$TAG" > app/REVISION
install -d -m 700 secrets state state/no-passkeys
install -d -m 750 media out logs   # logs/: the cron jobs' output; mount it into no container
# written by the postgres user (uid 999) inside medialib-db; your group may read
sudo install -d -o 999 -g 999 -m 700 wal-archive
sudo install -d -o 999 -g "$(id -g)" -m 2770 backups backups/dumps backups/base backups/pre-update

for f in postgres ml_migrator ml_app ml_readonly; do
  ( umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > secrets/$f.pw )
done
python3 app/deploy/make-password.py secrets/console-password   # the unlock password
( umask 077; python3 -c 'import secrets; a = "abcdefghjkmnpqrstuvwxyz23456789"; print("-".join("".join(secrets.choice(a) for _ in range(4)) for _ in range(5)))' > secrets/reader.pw )   # reading apps
( umask 077; : > secrets/google-books.key )   # optional: a Google Books API key (empty = Google stays off)
( umask 077; : > secrets/tmdb.key )           # optional: a TMDB API key for movies and series (empty = TMDB stays off)
cp app/deploy/env.example .env && chmod 600 .env && "${EDITOR:-nano}" .env
cp app/deploy/docker-compose.yml docker-compose.yml
```

In `.env`, set `OWNER_LOGIN` to your Tailscale login (`tailscale status
--json` shows it under `User`; if the server is a tagged device, its own
entry says `tagged-devices`: use the login of the device you browse from) and
`MEDIALIB_ORIGIN` to the address you will
publish in step 4, and `MEDIALIB_SRC` to the full path of `src/` (the
clone updates come from, e.g. `/srv/media-library/src`). If you use
[agent-console](https://github.com/pennico/agent-console), you can point
`CONSOLE_PASSWORD_FILE` at its password file and `AGENT_CONSOLE_STATE` at its
state folder: the same password and passkeys then unlock both. Point
`CONSOLE_UNLOCK_DIR` of every console at one folder the install user can write
(e.g. `/srv/console-unlock`, mode 700) so a Lock in any of them ends the unlock
in all, and the cookie is signed with that folder's random key (D105). Unset,
the shared folder is off and Lock ends the unlock here only.

If Touch ID / Face ID opens your password manager first: an extension that
stores passkeys (e.g. Bitwarden) takes every passkey request of every site, and
asks to unlock its vault before it knows whether the passkey is there. The page
cannot opt out. Add the console's host name to the extension's excluded domains.

Optional keys in `.env`:

- `TRUSTED_PEERS`: the only peers whose `Tailscale-User-Login` header counts
  (IPs or networks, comma-separated), e.g. the address Tailscale Serve
  connects from. Empty: every peer that reaches `127.0.0.1:8099` counts.
  It shuts out containers on the app's Docker networks, not processes or
  host-network containers on the host (they come in from the same gateway
  address as Serve). Look the address up before you set it (the console keeps
  no access log: `docker inspect medialib-app --format '{{range .NetworkSettings.Networks}}{{.Gateway}} {{end}}'` lists the gateways; a host-side connection comes from one of them): a wrong one locks you out of
  writes. SECURITY.md says why.
- `ALERT_COMMAND`, `HEALTH_URL`: where the backup and health alerts go (7).

`app/REVISION` is the release the image is built from: `/healthz` reports
it, and the build needs the file.

## 2. Database

```bash
docker compose build --pull                # --pull: the newest image of the base tag
docker compose up -d db
docker exec -u postgres medialib-db psql -Atc "SHOW data_checksums"   # on
docker compose run --rm tools bootstrap      # roles + database (idempotent)
docker compose run --rm tools migrate
```

## 3. Import (optional)

Skip this to start with an empty library. To import, put read-only copies
in a folder of their own, here `./snapshot` in the install folder:

| Path in the snapshot | What | Needed |
|---|---|---|
| `yamtrack.sqlite3` | Yamtrack's database (SQLite) | yes |
| `calibre-library/metadata.db` (+ the book folders) | Calibre library used by Calibre-Web Automated | for CWA data |
| `cwa-app.db` | Calibre-Web's app database (counts only) | optional |
| `library-sync-state/cwa-links.json` | which Calibre book is which Yamtrack item: `{"books": {"<calibre id>": {"media": {"source": "openlibrary", "media_id": "…"}}}}`, or `{"ignore": true}` for box sets and test files | for CWA data: CWA records without a link are not imported |
| `library-sync-state/*.json` | cover and Open Library caches from an earlier pipeline | optional |
| `owner-covers/` | cover files you chose; they win over every other cover | optional |

Take SQLite copies with `sqlite3 <db> ".backup <copy>"`, not `cp`, while the
apps are running.

```bash
docker compose run --rm -v "$PWD/snapshot:/snapshot:ro" tools import /snapshot --out /out           # dry run: report in out/, nothing written
docker compose run --rm -v "$PWD/snapshot:/snapshot:ro" tools import /snapshot --apply --out /out   # commit; again = 0 changes
```

The compose file mounts no snapshot: only these one-off runs see it,
read-only. Create the folder first (otherwise Docker creates an empty one
as root); it can go once the import and `adopt-files` (section 5) are done.

The report (`out/import-*.md`) lists every check, every field that was
dropped and why, and anything that couldn't be matched. Running the import
again later keeps the values you changed in the console.

## 3b. Categories

```bash
docker compose run --rm tools categorize            # dry run: out/categorize-*.md says what and why
docker compose run --rm tools categorize --apply
```

Your own genre labels decide where they can; Apple Books genres and Open
Library subjects (and Google Books with a key) fill in the rest. Run it once
after an import; new books get their category when added.

## 4. Console

```bash
docker compose up -d app
curl -s http://127.0.0.1:8099/healthz; echo   # {"ok": true, ..., "revision": "v1.1.0"}
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8099   # pick a free port; Funnel stays off
```

`/healthz` may answer 503 `{"ok": false, "error": "busy"}` when every
database connection is in use (the database itself is fine); ask again in a
moment. Open `https://<server>.<tailnet>.ts.net:8443/`. Everyone on the tailnet can
read; only `OWNER_LOGIN` can write, after unlocking with the password.

## 5. Readest (optional)

The console's **Sync** page shows the addresses and, once unlocked, the
reading-app password (`secrets/reader.pw`; user `READER_USER` from `.env`).
Requests must also come from `OWNER_LOGIN` through Tailscale Serve.

- **Catalog**: Readest library → **+** → **OPDS Catalogs** (or **Online
  Library**) → **Add Catalog**: OPDS URL `https://<server>…:8443/opds`, the
  username and password.
- **Positions**: Readest → **Settings** → **Integrations** → **KOReader Sync**:
  Server URL `https://<server>…:8443/kosync`, the same login → **Connect**;
  then turn on **Send Document Metadata**.

The catalog lists books with an ebook file in the store: uploads, and the
imported Calibre-Web files after

```bash
docker compose run --rm -v "$PWD/snapshot:/snapshot:ro" tools adopt-files /snapshot --apply
```

## 6. Joplin review notes (optional)

Write one note per book or film in a **Reviews** notebook (sub-notebooks
Books, Audiobooks, Movies, TV-Series; DESIGN.md §13.2 has the format). Tell
`.env` where Joplin syncs to: `JOPLIN_SOURCE_CONTAINER` + `JOPLIN_SOURCE_PATH`
for a folder inside a container (e.g. Nextcloud's data folder), or
`JOPLIN_SOURCE_DIR` for a folder on this machine. End-to-end encrypted sync
targets can't be read. Then:

```bash
app/ops/joplin-sync.sh --dry-run        # what it would do
( crontab -l 2>/dev/null
  echo "12 * * * * flock -n /tmp/medialib-joplin.lock $BASE/app/ops/joplin-sync.sh > $BASE/logs/joplin.log 2>&1"
) | crontab -
```

Notes it can't match show on the console's Sync page, with the closest
candidates; add an `isbn:` line or add the book in the console.

## 6b. Trash, reader, find link

Deleted books stay in the Trash 30 days. Add the daily purge:

```bash
( crontab -l 2>/dev/null
  echo "40 3 * * * cd $BASE && flock -n /tmp/medialib-purge.lock docker compose exec -T app python -m medialib purge-trash --apply > $BASE/logs/purge.log 2>&1"
) | crontab -
```

**Read** in a book's panel opens the built-in reader (`/read`). For books with
no file, `BOOK_FIND_URL` in `.env` (with `{q}` for title + author) and
`BOOK_FIND_LABEL` add a search link; leave them empty for none. When the site
moves, change the address in any such book's panel (**Change address**, after
unlocking); that wins over `.env` until **Back to the server's**.

## 6c. Movies and series (optional)

With a TMDB API key (themoviedb.org → Settings → API, the v3 key) in
`secrets/tmdb.key`, "+ Add movie / series" and Fill missing look titles up at
TMDB. To bring in a whole watch history, make a `medialib-watch` file
(DESIGN.md §15.3), put it in `out/` and run:

```bash
docker compose run --rm tools import-watch medialib-watch.json            # dry run: report in out/
docker compose run --rm tools import-watch medialib-watch.json --apply    # posters download once
```

## 6d. Joplin "To watch" and "To read" lists (optional)

Keep one note **To watch** and one **To read** in Joplin, a title per line
(`Dune (2021)`, `Severance (series)`, `Pachinko - Min Jin Lee`; DESIGN.md §22
has the whole format). Every hour each line is matched; what the library has,
or what TMDB or Apple Books / Open Library are sure of, is put on your list,
and **the line is deleted from the note**. Lines that can't be matched stay, and
the console's Sync page (Joplin lists) says why.

Deleting lines needs a real Joplin client: a headless Joplin CLI in its own
container (`deploy/joplin`) syncs with the same target as your apps (never by
editing the sync folder's files). Give it a login for that target only: for
Nextcloud, a user of its own that you share the Joplin folder with (edit
rights), and an app password of that user.

```bash
( umask 077; printf '%s\n' '<app password>' > secrets/joplin-webdav.pw )
install -d -m 700 state/joplin
# .env: JOPLIN_SYNC_TARGET (5 Nextcloud, 6 WebDAV), JOPLIN_WEBDAV_URL (the address your apps sync to, as this
# user sees it, e.g. https://cloud.example/remote.php/dav/files/<user>/<folder>), JOPLIN_WEBDAV_USER, and
# JOPLIN_LISTS_NOTEBOOK if the notes should only count in one notebook
C="-f docker-compose.yml -f app/deploy/joplin/compose.yml"
docker compose $C build joplin
docker compose $C run --rm -T joplin status        # the target's shared settings; syncs nothing
app/ops/joplin-lists.sh --dry-run                  # first sync (all notes, no attachments), then what it would do
( crontab -l 2>/dev/null
  echo "42 * * * * flock -n /tmp/medialib-lists.lock $BASE/app/ops/joplin-lists.sh > $BASE/logs/joplin-lists.log 2>&1"
) | crontab -
```

If your Nextcloud is on another Docker network, put a `compose.joplin.site.yml`
next to the compose file that adds it to the `joplin` service; the script picks
it up.

The client never fights your devices:

- It only syncs (Joplin 3 writes no sync locks: your devices sync at the same
  time) and changes only the body of the two notes. It never upgrades the target
  (`--upgrade`), never turns on encryption and changes no shared setting.
- Before each sync it reads the target's `info.json` and stops when the target
  is end-to-end encrypted, has locked notes, is not format 3, when its own
  profile would change a shared setting (note history, encryption), or when
  syncing would raise **appMinVersion**: a Joplin client raises it to its own
  (3.7.0 for the 3.7 CLI), and older apps then refuse to sync. If `status` or
  the dry run says so, update your Joplin apps (and sync one of them), or build
  the client with an older CLI: `JOPLIN_VERSION=3.6.2` in `.env` (installed
  unlocked; 3.6 writes 3.0.0). After each sync it checks that nothing shared
  changed; if something did, it stops for good (`state/joplin/STOPPED` says
  what) until you delete that file.
- A note edited in the last 20 minutes is left alone (`JOPLIN_LISTS_QUIET_MINUTES`):
  its lines go an hour later. If a device that had not synced yet changed a list
  while the server changed it, Joplin keeps that device's version as a conflict
  copy (Conflicts notebook); the lines only in the copy are taken too, and the
  Sync page asks you to delete the copy.
- The CLI has no keychain: the app password is also kept in its profile
  (`state/joplin`, 0700). Use a login that sees only the Joplin folder.

## 7. Backups

```bash
OPS=$BASE/app/ops
( crontab -l 2>/dev/null
  echo "5 3,9,15,21 * * * flock -n /tmp/medialib-dump.lock $OPS/backup-dump.sh >> $BASE/logs/dump.log 2>&1"
  echo "50 2 * * * flock -n /tmp/medialib-base.lock $OPS/backup-base.sh >> $BASE/logs/base.log 2>&1"
  echo "0 4 * * 0 flock -n /tmp/medialib-restore.lock $OPS/restore-test.sh >> $BASE/logs/restore-test.log 2>&1"
  echo "0 * * * * flock -n /tmp/medialib-health.lock $OPS/backup-alert.sh health >> $BASE/logs/health.log 2>&1"
) | crontab -
$OPS/backup-dump.sh && $OPS/backup-base.sh && $OPS/restore-test.sh
curl -s http://127.0.0.1:8099/api/health
```

The logs grow by each run; above 1 MB a log moves to `<name>.log.1` (one old
copy is kept). Every cron line writes into `logs/`, which no container mounts:
cron runs as you, and a log in a folder a container can write (`backups/` is
the database's, `out/` the `tools` service's) could be swapped for a link to
any file you can write. The restore test needs `python3` on the host.

**Alerts.** Nobody reads cron's output, so every job alerts when it fails,
through `ops/backup-alert.sh`:

- the dump, the base backup and the restore test alert on a failed run
  (their exit code), and the restore test also on every failed comparison;
- the hourly `backup-alert.sh health` reads `/api/health` and alerts on each
  failing check by name, and when the console does not answer;
- at most one alert a day per job or check; when it works again, one note
  says so;
- `ALERT_COMMAND` in `.env` is the command that sends it: it gets the title
  and the body as its last two arguments (any notifier command you have).
  Empty: the alert is only written to the job's log. `HEALTH_URL` defaults to
  `http://127.0.0.1:8099/api/health`.

Optionally, each job also pings a healthchecks.io-style URL (start, success,
fail), so a job that never runs is noticed too. Put the URLs in
`secrets/healthchecks.env`, one key a line; a missing file or key means no
ping:

```bash
( umask 077; cat > secrets/healthchecks.env <<'HC'
HC_PING_DUMP=https://hc-ping.example/<uuid>
HC_PING_BASE=https://hc-ping.example/<uuid>
HC_PING_RESTORE=https://hc-ping.example/<uuid>
HC_PING_HEALTH=https://hc-ping.example/<uuid>
HC
)
```

Set the dump times a few minutes before your file backup (restic, Backrest,
…) runs, and include the whole install folder in it. The layers:

| Layer | What | Restores |
|---|---|---|
| History | every change in `audit.change` (hash-chained) | one field or one book, without backups |
| Dump | `backups/dumps/medialib-*.dump`, 14 days, each with its audit chain head (`*.audit-head.json`) | any dump, portable across PostgreSQL versions |
| Pre-update dump | `backups/pre-update/medialib-*.dump`, taken by every update, **never pruned** | the database as it was before an update (Rollback) |
| PITR | nightly base backup + WAL archive, 7 days | any second in that window |
| Your file backup | all of the above | its own retention |

`/api/health` returns 503 when a check fails (schema version, page checksums,
WAL archiving, ICU collation drift, audit chain, audit chain head kept, dump
< 7 h, base backup < 26 h (finished ones only), restore test ok and < 8
days, and the Joplin feed's and lists' last runs once they are set up). The
hourly `backup-alert.sh health` line above is what reads it and alerts; the
console also shows a badge beside the key bar when a check fails. Any other
monitor can poll it too.

The weekly restore test restores the newest base backup with the WAL archive
(PITR) and the newest dump, and fails (`ok: false` in
`backups/restore-test.json`, and an alert) when either copy's audit chain or
page checksums fail, when the dump's audit head is not in both copies
unchanged, when the dump has more audit rows than the PITR copy or a table's
counts are far apart, or when the PITR copy does not reach the WAL position
taken at its start. Only finished base backups count; a failed run's `.tmp`
folder is removed by the next run.

Pre-update dumps are never pruned: remove old ones by hand once you no
longer need to go back that far.

Restore a dump into a scratch database to look at it:

```bash
docker exec -u postgres medialib-db createdb scratch
docker exec -u postgres medialib-db pg_restore -d scratch /backups/dumps/medialib-<time>.dump
```

For point in time, `ops/restore-test.sh` shows every step; add
`recovery_target_time = '<time>'` to stop at a chosen second.

**Replace the live database with a dump** (going back after an update, or
after a bad change): stop the console, keep the current database under
another name, make an empty one and restore into it.

```bash
cd "$BASE" && docker compose stop app
D=/backups/pre-update/medialib-<time>-<label>.dump      # or /backups/dumps/medialib-<time>.dump
docker exec -u postgres medialib-db psql -Xc "ALTER DATABASE medialib RENAME TO medialib_before_restore"
docker compose run --rm tools bootstrap                 # an empty "medialib" with its owner and grants
docker exec -u postgres medialib-db pg_restore --exit-on-error -d medialib "$D"
docker compose up -d app
# once all is well: docker exec -u postgres medialib-db dropdb medialib_before_restore
```

After an intended restore to an older point, the health check "audit chain
head kept" fails, because the newest rows it saw are gone. Once you have
checked that the restore is what you wanted, let it start again from the
restored head:

```bash
rm "$BASE/state/audit-head.json" && docker compose restart app
```

`docker exec medialib-app python -m medialib audit-head --check <file>`
says whether the head in a dump's `.audit-head.json` is still there
unchanged (exit 0) or not (1).

## Update

Updates go to a release tag on `main`, with `deploy/update.sh`, from the
install folder:

```bash
cd "$BASE"
app/deploy/update.sh --dry-run v1.2.0    # the checks, and every step it would take
app/deploy/update.sh v1.2.0
```

What it does, in order:

1. Refuses a source clone (`MEDIALIB_SRC` in `.env`, or `--src CLONE`) with
   changes to tracked files, fetches the tags, and refuses a revision that is
   not on `origin/main`. A revision that is not a `v*` tag is only warned
   about.
2. **Takes a pre-update dump** into `backups/pre-update/` (never pruned).
   When the dump fails, nothing else happens.
3. Writes the release with `git archive` into `app.new/`, plus
   `app.new/REVISION`.
4. Keeps the installed code as `app.prev/` (the one before is removed) and
   moves `app.new/` to `app/`.
5. Installs the release's `deploy/docker-compose.yml` when it changed; the
   old one stays as `docker-compose.yml.prev`. Then `docker compose up -d
   --wait db`: a new database image or setting recreates `medialib-db` (a few
   seconds down, after the dump); otherwise nothing happens.
6. Builds, runs `migrate`, starts the console, and waits for `/healthz` to
   report the new revision (`HEALTHZ_URL`, default
   `http://127.0.0.1:8099/healthz`; `HEALTHZ_WAIT`, default 120 s). If it
   does not, it prints the rollback command and stops with exit 1.

Optional: `CHANGE_RECORD` in `.env` names a program that records each
update or rollback for a host audit tool. When it is set, every run that took
the lock calls it once at the end with `--source deploy --action deploy --name
<install folder's name> [--task ID] --started <epoch> --result
OK|FAIL|ROLLED-BACK|ROLLBACK-FAILED|INTERRUPTED -- [compose:<name>]` (the
item only when `docker-compose.yml` changed during the run; `--task ID` or
`DEPLOY_TASK` passes a change ticket). A recorder that fails or hangs (cut
after `CHANGE_RECORD_WAIT` seconds from the environment, default 30) never
fails the update.

Migrations are forward-only and each runs in one transaction; a changed
migration file stops the run. When a release changed `deploy/joplin` (the
CHANGELOG says so), rebuild the lists client too:
`docker compose -f docker-compose.yml -f app/deploy/joplin/compose.yml build joplin`.
Read the release's CHANGELOG section first: it names new `.env` keys,
secrets and cron lines.

**From an install made before 1.1.0** (the code in `app/` is a git clone,
no `deploy/update.sh`), make a copy of the clone the source once, then
update with the script from the release:

```bash
cd "$BASE" && cp -a app src && echo "MEDIALIB_SRC=$BASE/src" >> .env
git -C src fetch --tags && git -C src checkout -q v1.1.0
bash src/deploy/update.sh v1.1.0
```

The old `backup-dump.sh` has no pre-update mode, so that first dump lands in
`backups/dumps/` and is pruned after 14 days. Keep it in
`backups/pre-update/`, made like the other backup folders (the database
container writes into it later):

```bash
sudo install -d -o 999 -g "$(id -g)" -m 2770 "$BASE/backups/pre-update"
cp -p "$BASE"/backups/dumps/medialib-<time>.* "$BASE/backups/pre-update/"
```
 Then change the cron lines to the ones in
step 7 (`>>` and the hourly health line) and set `ALERT_COMMAND`.

Notes per version:

- 0.1.0 → 0.2.0: create `secrets/reader.pw` first (step 1); the compose
  file needs it.
- To 0.3.0: create `secrets/google-books.key` (empty is fine), run
  `categorize` once (3b) and add the purge line (6b).
- To 0.6.0: create `secrets/tmdb.key` (empty is fine) before
  `docker compose up`; migration 0014 runs with `migrate`.
- To 0.8.0: migration 0016 (sections); `docker compose run --rm tools
  test-data` adds made-up items to the Test section to try the console with
  (`--remove` deletes them). To 0.8.1: migration 0017 (places to watch).
- To 1.0.0: no migration; the first start makes the 160, 480 and 640 px
  thumbnails of the chosen covers in the background (about 110 KB more per
  cover, in `media/thumbs/`).
- To 1.1.0: migrations 0018, 0030-0036 and 0038 (Joplin lists, book series,
  series suggestions, audit head and narrower app rights, series status,
  people purge). Run `migrate` before the next daily `purge-trash`: it calls
  0038's functions. Rebuild the joplin image if you use the lists. Several of
  these migrations can't be undone by older code: see Rollback.
- To 1.2.0: migration 0039; `medialib-db` moves to
  PostgreSQL 18.7 with its new log prefix. The update to this release still
  runs the installed (older) `update.sh`, which has no database step: after
  it, run `docker compose up -d --wait db` once and check
  `docker inspect -f '{{.Config.Image}}' medialib-db` shows the 18.7 digest
  (later updates do this themselves). The cron
  jobs log into `logs/` (step 7) instead of `backups/` and `out/`: create it,
  keep the old logs, and point the cron lines there:

  ```bash
  cd "$BASE" && install -d -m 750 logs && crontab -l > crontab.before-logs
  for f in backups/dump backups/base backups/restore-test backups/health out/purge out/joplin out/joplin-lists; do
    for g in "$f.log" "$f.log.1"; do   # regular files only: never follow a link
      if [ -f "$g" ] && [ ! -L "$g" ]; then mv "$g" "logs/${g#*/}"; fi
    done
  done
  find logs -mindepth 1 -maxdepth 1 \( -type l -o ! -user "$(id -un)" \) -print -delete   # swapped while moving: look into it
  sed -E "s#$BASE/(backups|out)/(dump|base|restore-test|health|purge|joplin|joplin-lists)\.log#$BASE/logs/\2.log#g" \
    crontab.before-logs | crontab -
  crontab -l | grep -c "$BASE/logs/"   # one per job you run
  rm -rf state/backup-alerts           # the alerts' day memos are in logs/alert-memos/ now
  ```

## Rollback

```bash
cd "$BASE" && app/deploy/update.sh --rollback     # --dry-run first if you like
```

`--rollback` swaps `app/` and `app.prev/` (and `docker-compose.yml` and its
`.prev`) back; when the compose file went back, `docker compose up -d --wait
db` puts `medialib-db` on the old image and settings (a minor PostgreSQL step
back keeps the data format). Then it builds, starts the console and waits for
`/healthz`. It only
goes back one step, and it can't undo a migration: it lists the migrations
the code being left has and the older code has not, and names the newest
pre-update dump.

**When a migration ran**, the older code may not read the database
(`/healthz` answers 503 on the schema version). Restore the pre-update dump
the update took (7, "Replace the live database with a dump"), then start the
console. Anything written since the update is lost; the audit history in the
newer database (kept as `medialib_before_restore`) shows what it was.

Per migration:

- 0031 (book series) moves the film collections into the new group tables
  (`catalog.item_group`, `catalog.group_member`) and drops
  `catalog.movie.collection_id`: code from before it can't read the
  database after it. Restore the pre-update dump.
- 0032 (series suggestions) adds one table (`ingest.series_suggestion`) and
  changes nothing else: to go back to the code before it, you can instead
  drop that table and its row in `meta.schema_migration` (version 32) as the
  superuser, so the health check expects 31 again; the series themselves
  stay.
- 0033-0035 (audit head, rights) and 0036 (series status check, a
  `CREATE OR REPLACE` of `library.check_entry`) and 0038 (people purge):
  additive, but the older code expects schema version 32 and its health
  check fails. Restore the pre-update dump.

## Upgrades

- **Minor PostgreSQL** (18.7 → 18.8): a release changes the tag and digest in
  the compose file; `deploy/update.sh` installs it and recreates `medialib-db`
  (after its pre-update dump). Same data format. By hand: change both in the
  compose file and `docker compose up -d db`.
- **Major** (18 → 19): dump, new data folder on the new image, restore,
  verify. It's the weekly restore test with another image, so it is rehearsed.
- **OS / ICU change**: the health check fails "sort collations". Reindex the
  sort indexes, then `ALTER COLLATION … REFRESH VERSION`.

## Remove

```bash
cd "$BASE" && docker compose down
sudo tailscale serve --https=8443 off
crontab -l | grep -v medialib | crontab -
docker image rm media-library:local
sudo rm -rf "$BASE"        # deletes the data and the backups in it
```
