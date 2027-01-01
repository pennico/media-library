# Changelog

All notable changes are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

- **`deploy/update.sh` can leave a change record**: with `CHANGE_RECORD` in
  `.env` naming a program, every update or rollback that took the lock runs
  it once at the end with the result (OK, FAIL, ROLLED-BACK,
  ROLLBACK-FAILED or INTERRUPTED), the start time, an optional change ticket
  (`--task ID` or `DEPLOY_TASK`) and `compose:<install folder's name>` when
  `docker-compose.yml` changed during the run, so a host audit tool can match
  the change to the deploy. A recorder that fails or hangs never fails the
  update. Unset (the default): nothing changes.

- **Shared unlock folder hardening**: every console that shares
  `MEDIALIB_UNLOCK_DIR` can write it, so `key`, `ended-unlocks.json` and its
  `.lock` are now opened without following a symbolic link and only as
  regular files (a FIFO no longer blocks). `ended-unlocks.json` is read up to
  64 KiB: a bigger file, a link or anything but a regular file counts as every
  unlock ended (fail closed) until it is removed, and a Lock leaves such a
  file as it is. A Lock keeps the newest 512 families (none past the 12-hour
  cap) and waits at most 2 s for the lock file; a number too big for a float
  also counts as every unlock ended.

- **The compose file no longer mounts the import snapshot**: the `tools`
  service had `SNAPSHOT_DIR` bound read-only at `/snapshot` on every run,
  long after a one-off import. The import and `adopt-files` now get the
  folder for that run only (`docker compose run --rm -v
  "$PWD/snapshot:/snapshot:ro" tools import /snapshot`, docs/INSTALL.md 3).
  `SNAPSHOT_DIR` can be deleted from `.env`; it is no longer read (D108).
- **The restore test writes its result with mode 644** whatever cron's umask
  is: under umask 0002 `backups/restore-test.json` was group-writable.
- **`medialib retired-files`** deletes for good the stored files a newer
  file replaced (each nightly build of a growing read-along stayed in the
  store in full): dry run unless `--apply`, retired longer than `--days`
  (30), `--edition` and `--ids` to narrow it. A reading app that still has
  an old build finds the book through its KOReader id (D106, migration 0040).
- **One Lock for every console on the host**: with a shared unlock folder
  (`CONSOLE_UNLOCK_DIR`, D105) a Lock in agent-console, a finance console or
  media-library ends the unlock in all of them, and the cookie is signed with
  that folder's random key instead of a key derived from the password hash.
  Unlocks made before the update end once.
- **The base backup's lock moved to `logs/base.lock`**: `ops/backup-base.sh`
  runs on the host and opened `backups/.base.lock`, in the folder the
  database container writes, so a link planted there would have made it
  open another file of the install user. `logs/` is mounted by no
  container. The old `backups/.base.lock` can be deleted.
- **The restore test no longer leaves an empty Docker volume behind**: the
  throwaway container is removed with `docker rm -v`, so the anonymous volume
  the postgres image declares goes with it (before, every run left one).
- **Restore test checks the GIN indexes**: after `pg_amcheck` (btree only),
  amcheck's `gin_index_check` checks every GIN index of the restored copy
  (the title, person and review search indexes); corruption fails the test
  like any other step. `restore-test.json` records `pitr.gin_check`.
- **Dependency audit**: a `pip-audit` workflow checks the hash locks on
  every push and pull request and weekly (Dependabot reads no `.lock`
  names); pip-audit itself is installed from its own hash lock.
- `deploy/update.sh` builds with `--pull`, so an update takes the newest
  image of the base tag (a rollback still builds from the cached one).
- The preview page and a test use neutral placeholder addresses.

## [1.2.0] - 2026-12-13

Update with `deploy/update.sh v1.2.0`, then once `docker compose up -d --wait db`
(docs/INSTALL.md, Update). Migration 0039.

- **A login trail** (D102): every unlock, passkey login and Lock writes one
  line to the console's log (`docker logs medialib-app`) with the result,
  the Tailscale login and the peer address; never a password, signature or
  cookie (SECURITY.md).
- **PostgreSQL 18.7** (D103), pinned by tag and digest (compose file, restore
  test, CI, dev cluster). `deploy/update.sh` now brings `medialib-db` up to a
  changed compose file before the migration (here: a recreate after the
  pre-update dump, a few seconds down); `--rollback` does the same with the
  old file.
- **The database log names who and what** (D103): `log_line_prefix` adds
  the role, the database and the program, and every `medialib` command
  connects as `medialib-<command>` (the console as `medialib-console`, the
  backup jobs as `medialib-dump`, `medialib-base`, `medialib-restore-test`).
- **Cron logs move to `logs/`** (D104), a folder no container mounts, out of
  `backups/` (the database container's) and `out/` (the `tools`
  service's). The rotation and the alert texts follow, and the restore
  test writes `backups/restore-test.json` through a new temp file renamed
  over it, never through a link; the alerts' day memos move from
  `state/backup-alerts/` to `logs/alert-memos/` (at most one alert told
  twice). An existing install changes its crontab once: docs/INSTALL.md, Update, notes per version.
- **The restore test no longer fails on an idle database**: when the live
  WAL position sits exactly on a file boundary, the switch does nothing and
  the file named by the position is the next, empty one, which is archived
  only once something is written. The test now waits for the file of the
  position minus one byte, which holds everything before it.
- A password that can't be encoded (a lone surrogate) and passkey client
  data that is not a JSON object are refused as ordinary failures (logged,
  and the password one counts), instead of dropping the connection.
- **A book whose file is still being built is not finished at the end of
  the file** (D101): an edition can be marked as growing (a nightly
  read-along build that holds the chapters read so far), and while it is, a
  Readest position at 99 % or more moves the reading's progress but no
  longer marks the book Read, dates the reading, or turns To read into
  Read. The publishing tool sets the mark with
  `medialib.web.writes.set_growing` and clears it with the last build.

## [1.1.1] - 2026-12-02

Update with `deploy/update.sh v1.1.1`. No migration.

- **A series is no longer made Abandoned by its seasons** (D100, replaces
  D93 (3)): finishing season watches, in the console or the watch import,
  leaves a series Watched even when an aired season has no watch; Abandoned
  comes only from you (the status, or a dropped watch). `medialib
  series-status` is removed. The Seasons left chip stays, as information.
- `ops/backup-alert.sh` no longer writes "No such file or directory" to the
  job logs the first time a job or check runs (the memo read was silenced
  after its redirection had already failed).

## [1.1.0] - 2026-12-02

Update with `deploy/update.sh v1.1.0`; from an older install, docs/INSTALL.md
(Update) says how to start. Migrations 0018, 0030-0036 and 0038; rebuild
the joplin image if you use the lists. Change the backup cron lines (`>>`, a new hourly
health line) and set `ALERT_COMMAND` in `.env`.

- **Alerts for the backups and the health checks** (`ops/backup-alert.sh`):
  the dump, the base backup and the restore test alert when they fail, and
  an hourly cron line reads `/api/health` and alerts on each failing check
  by name, or when the console does not answer. At most one alert a day per
  job or check, and one note when it works again. `ALERT_COMMAND` in `.env`
  is any command that sends a title and a body; empty, alerts go only to the
  job's log. Cron logs are appended (`>>`) and rotated above 1 MB (D96).
- **healthchecks.io-style pings**: with `secrets/healthchecks.env`
  (`HC_PING_DUMP`, `HC_PING_BASE`, `HC_PING_RESTORE`, `HC_PING_HEALTH`),
  each job pings start, success or fail, so a job that never runs is
  noticed too (D96).
- **The restore test compares and fails loudly**: every way it can stop now
  writes `ok: false`. It checks the dump's audit chain head (saved beside
  each dump) in both restored copies, compares the dump's row counts with
  the PITR copy's, and requires the PITR copy to reach the WAL position
  taken at its start (D97).
- **Pre-update dumps**: `backup-dump.sh --pre-update` writes to
  `backups/pre-update/`, which the 14-day prune never touches (D97).
- **A failed base backup no longer counts**: only finished
  `yyyymmdd-HHMMSS` folders count for the health check, the retention and
  the restore test; a failed run's `.tmp` folder is removed by the next run,
  and two runs can't overlap (D97).
- **`deploy/update.sh <tag>`**: updates an install to a release on `main`
  only, after a pre-update dump, keeps the code before as `app.prev/`,
  migrates, and checks that `/healthz` reports the new revision.
  `update.sh --rollback` goes back one step and names the dump to restore
  when a migration ran. docs/INSTALL.md has a Rollback section now (D98).
- **The image carries its revision**: `REVISION` (written by `update.sh` or
  CI with `git describe`) is copied into the image and shown by `/healthz`,
  `/api/health` and the console's health badge (D98).
- **Security: `TRUSTED_PEERS`** in `.env`: when set, the
  `Tailscale-User-Login` header counts only from those addresses (the one
  Tailscale Serve connects from), which shuts out containers on the app's
  Docker networks (not processes on the host, which arrive from the same
  address); unset, as before (D99).
- **The Joplin lists client is on a network of its own**, so it can't reach
  the console (D99).
- **The app and tools containers run an init** as PID 1: a stop is quick and
  clean instead of a kill after 10 s (D99).
- **CI**: installs are hash-checked (`requirements.lock` and the new
  `requirements-dev.lock`), `tools/uicheck` has a committed
  `package-lock.json`, a `browser-smoke` job runs the browser checks' smoke
  subset on a made-up library, the Joplin client's Node test runs on Node
  22, and `.github/dependabot.yml` watches the pip requirements and the Joplin
  npm lock with version-update pull requests off (D99).
- **AGENTS.md**: the working rules for coding agents: tests, the write rule,
  docs each change touches, worktrees, deploys by tag, the private scan.
- **Docs**: SECURITY.md describes the shared unlock (30 minutes idle, 12
  hours at most, the key in the password hash file, Lock, the host-name
  scope), every container with a route out, the login header's peers, the
  upload limits, the app's rights and what the audit chain detects; the
  Joplin client's npm advisories are recorded as an accepted baseline.
  INSTALL describes the real alert path, the update script and Rollback.
  The README lists the commands. Releases 1.0.1 and 1.0.2 get their tags
  after the fact.

- **The server's health in the console**: a small dot beside the key bar when
  every check of `/api/health` passes, a red "2 checks failing" when some
  fail; click it for the list (failing checks first, with what they found,
  and the revision the server runs). It is read on load, on focus and every
  10 minutes, locked or not; on a phone it shows only when something fails.
  The Sync page's Joplin pills say "late" when the last good run is more
  than 3 hours old, as the health check does.
- **Follows other devices**: a console on screen asks for changes when its
  window gets focus, when it comes back into view and every three minutes,
  so an edit made on the phone shows on the Mac without a reload (an
  unchanged library costs a few hundred bytes). Nothing is redrawn while you
  type or edit, and opening an item's panel also updates its card. The
  library is asked for as the page starts loading.
- **The kept library copy** carries a version and its time: a copy from an
  older console is not drawn (it could show an empty list offline), rows
  you save are written into it, and offline the line says how old it is.
- **Typed work is not lost**: reloading or closing the tab asks first while
  Edit-mode rows or a changed panel form hold unsaved text, and typed Edit
  rows come back after a reload in the same tab.
- **Undo everywhere on the bar**: Mark as read / watched, Edit all…, Add to
  collection… and the panel's status now have Undo (the readings they made
  go again, the status and fields come back); **Delete section** has Undo
  (the section comes back in its place with its items); Move to trash in
  the panel and on a spreadsheet row acts at once, with Undo, instead of
  asking. A message with Undo is no longer pushed out by later messages,
  messages that state a consequence stay longer, counts read "2 moved to
  the trash" and every Undo says "Undone".
- **Dialogs**: every two-button choice puts Cancel on the left and the
  action on the right, delete buttons sit on a row of their own, the
  toolbar says "Edit section", and the Trash says "Deleted items".
- **New section… and New collection…** at the end of the selection bar's
  Move to and Add to collection, so both can be made on a phone too; Add to
  film collection… / Add to series… has a filter box over its list.
- **Phone**: the page bar starts with Filter, the filter box and sort, then
  the status chips; in Edit mode Save and Cancel come first, with one short
  hint. All (with the number shown) is in the selection bar. On touch
  screens buttons, chips, toasts, list checks, summaries and the row
  toggles take a 44 px tap; with a mouse nothing changes. The page bar
  stays put when a filter matches nothing, the page view shows the cover
  beside the title, and the watch form's hints are no longer cut.
- **Fix: the cover grid made the page 6 px wider than the window**, and
  the selection bar covered the shelf's last row.
- **Date read** sorts by the full date, not only the year. In Edit mode a
  new Date read turns the row to Read (Watched) before Save, tinted as a
  change, and the row is saved the way it shows; a date after today is
  refused there, in the reading/watch form and in Edit all.
- **Dates read the same everywhere** ("5 Mar 2015", short "5 Mar" with the
  year when it is not this year); an item's History shows times in your
  own time zone and statuses and formats by their names.
- **Series: a "Seasons left" chip** lists the series with seasons not
  watched yet.
- **Movies say "film collection" and "movies"** throughout a film
  collection's panel and a movie's details; a watch no longer shows its
  import source twice ("on Netflix Netflix").
- **Keyboard**: the filter pane takes the focus when it opens and keeps Tab
  inside it; closing a bar popup or Edit all gives the focus back to the
  button that opened it.
- **Contrast**: darker green, amber and red text on their tints in the
  light theme, and field borders at about 3:1.
- **Fix: Sync › Readest › Synced books** was wider than the screen when a
  document was not matched yet (the book picker set the table's width).
- **Fix: the reader's icons** were blocked by its own content policy; they
  are in the page now.
- **Browser checks** no longer assume the dev library's shape, can run on a
  made-up library (`tools/uicheck/run.py --made-up`, `--smoke` for a CI
  subset; `madeup.py --create` keeps one), and `--perf` fails when a click
  misses its time budget.
- **A source that hangs no longer takes the console down**: adding or filling
  a book, film or series no longer holds one of the server's four database
  connections while it waits on Apple Books, Open Library, Google Books or
  TMDB; Look up and TMDB search take none. A lookup names the sources that
  didn't answer ("Open Library didn't answer…") instead of "No confident
  match", Search is off while a search runs, and `/healthz` answers within
  2 s, saying `"busy"` when every connection is in use (D94).
- **Security: outbound fetches** are https only. Covers come only from the
  providers' image hosts (and Open Library's storage at archive.org), every
  redirect is checked before it is followed, and every download and lookup
  has an overall deadline; lookups to one source no longer wait for another.
  The covers' fetch index survives two writers at once (D92).
- **Security: upload limits**: covers above 40 MP, or that would take too much
  memory to decode, are refused; covers above 12 MP are stored at half size;
  thumbnails never decode an oversized cover, and a bad cover no longer stops
  the start-up warm-up. EPUB uploads read at most 65 bytes of `mimetype` and
  refuse zips with more than 20,000 entries or 2 GB unpacked, checked before
  the zip's directory is read. Temporary upload files cut off by a restart are
  cleared after 2 hours (D92).
- **Security: book files and the reader** (`/api/files/<id>`, `/read`) need
  the owner's Tailscale login; the catalog stays open to the tailnet and
  reading apps keep downloading through OPDS. **Lock ends the whole unlock**:
  renewed and earlier copies of the cookie are refused too, also after a
  restart and in every console on the same state folder. The console's
  content policy allows its own inline scripts by hash, not
  `'unsafe-inline'`. `/kosync/users/create` takes only JSON, and only a try
  with the reading-app user name counts towards its lockout (D92).
- **The password lockout** says how many minutes are left, mentions Touch ID /
  Face ID only when a passkey is set up, and from the third wrong password
  says how many tries are left.
- **Dates**: a reading's or watch's start and finish, and a status change's
  date, can no longer be after today (one day to spare); a season watch can
  no longer count more episodes than the season has (D93).
- **A date read wins** on the server too: Edit mode and Edit all save a row
  with a Read date as Read with one finished reading on that date; Abandoned
  stays Abandoned (D93).
- **Series are Watched or Abandoned by their seasons**: Abandoned when a
  season that had aired by the last watch was skipped, Watched when only
  newer seasons are left. `medialib series-status [--apply]` brings older rows
  in line (dry run first); the "Seasons left" chip counts aired seasons
  (D93, migration 0036).
- **Undo for Delete section and for deleting a reading or watch** keeps the
  section's id and place and the reading's history (new restore routes). An
  Undo of something another device changed since is refused with "Changed
  elsewhere, not undone", and Undo writes show "(undo)" in History (D93).
- **Health**: WAL archiving fails when `archive_mode` is off, when the last
  attempt failed, or when nothing was archived for over 2 hours. A new check,
  "audit chain head kept", fails when rows were taken off the end of the
  audit chain, it was emptied, or its newest row was rewritten;
  `medialib audit-head [--check FILE]` prints or checks the head for the
  backups. `/healthz` and `/api/health` say the revision the server runs
  (`MEDIALIB_REVISION`, or a `REVISION` file at the app's root), and the Sync
  page's "late" hours come from the server (D94).
- **Database rights** (migrations 0033-0035): the app can no longer back-date
  audit history or rename places to watch; titles in other languages and
  Readest document links follow the owner rule and item locks in the
  database too (D94).
- **Data checks and corrections as commands** (D95): `medialib check` lists,
  ids only, watches dated before the season, film or series aired, primary
  editions whose ISBN group is not their language, and editions with several
  ISBNs. `medialib undated-watches` and `medialib extra-editions` (dry run
  unless `--apply`; `--ids` to do exactly what a dry run listed) set aside an
  undated watch beside a dated one, and delete second editions the Yamtrack
  import made beside a CWA edition, as the owner's audited changes.
- **Imports**: one viewing counts once (a dated watch replaces an undated one
  another source imported); the Yamtrack import no longer adds a second
  edition beside a CWA one; a season watch dated before the season aired is
  named in the report (D95).
- **Leftovers go too**: uploading a book's file retires its imported CWA file
  row (`adopt-files` does it for earlier uploads, locked books included);
  `purge-trash` also deletes places on collections deleted more than 30 days
  ago and people no one has credited for 30 days (migration 0038). Sync shows
  review notes whose film or book was deleted for good, and Readest documents
  with no known file.
- **Joplin lists: a line written twice** in one note is no longer half taken:
  neither line is deleted, nothing is added, and the Sync page says "the same
  line twice: make them differ". The Joplin client deletes a planned line
  only where the note has it once (rebuild the joplin image).
- **Tests**: request tests for the provider, unlock, lock, trash and restore
  routes (recorded answers, made-up books), the upload caps, the reading-app
  lockout, the read-only statistics role, and migrations tested on data
  written before them.
- **Pillow 13.0.0** (was 12.3.0): fixes five critical image-decoding
  vulnerabilities (CVE-2026-96639, CVE-2026-112393, CVE-2026-112398,
  CVE-2026-112403, CVE-2026-112900). Resizing uses `Image.Resampling.LANCZOS`.
- **Series suggestions** (migration 0032): Fill missing now also looks for
  the series a book is in: Open Library's series and the book's number in it,
  or a series named in a title ("Eldest (Inheritance, Book 2)"). It is only
  suggested, in the book's panel: **Add to “<your series>”** when you have it
  (the name may be written differently), else **Create series “<name>”** with
  your other books Open Library puts in it, ticked in a list. They go in by
  their numbers. **Suggest series** in the bar (Books) looks a whole selection
  up, ten books at a time, and lists what it found by series to review. Every
  click has Undo; **Not this series** hides a suggestion for that book.
  Publishers' series ("Penguin Classics") are never suggested.
- **Browser checks** answer every lookup from recorded answers
  (`tools/uicheck/recorded/`) and never reach the network.
- **Book series** (migration 0031): select the books and choose **Create
  series…**: name it (a suggestion is ready) and they become one card on the
  shelf, the covers stacked behind the first, with how many there are and how
  many you have read. Its panel lists them in order (by first publication to
  start with) and lets you move them, take one out, rename or delete the
  series; each book's panel says "Book 2 of 4" and shows the one before and
  after. **Add to series…** and **Remove from series** work on a selection.
  Every change has Undo. On Movies the bar adds films to a film collection
  (TMDB's, or one from an import file) and takes them out, but makes none.
  Filters, sorting and the Visuals still count every book.
- **Fix: the selection bar on a phone** was one button per row (a bar centred
  on the screen only had half its width to lay out in); it now uses the
  screen's width.
- **Fix: a Joplin lists test failed after 13 November**: the 24-hour retry of
  the sources compared the run's clock with the database's; it stores the
  run's own clock now.
- **Fix: the info panel's bottom could not be reached**: since the page bar stays
  at the top, the panel was taller than the room under it, so its last lines
  (Move to trash) stayed under the window's edge however far you scrolled. Its
  height now leaves room for both bars; the phone sheet uses the visible height.
- **App icon**: a bookshelf icon (SVG, 32 px, touch icon) linked from the
  console and the reader and served at `/favicon.ico` and
  `/apple-touch-icon.png`, so browser tabs, bookmarks and home screens show it.
- **Joplin "To watch" and "To read" lists** (migration 0030): one note To watch
  and one To read in Joplin, a title per line (a year, an author, (series) or
  a heading help). Every hour each line is matched against the library, then
  TMDB or Apple Books and Open Library, never a guess; what is sure is put on
  your list, and a headless Joplin client (`deploy/joplin`, its own container)
  deletes the line from the note. Lines it can't match stay, and the Sync
  page's Joplin lists says why, with the closest candidates. The client checks
  the sync target before and after every sync, so it never upgrades it, never
  raises the version your apps need, and changes no shared setting; a note being
  edited is left for a later run. Set up: docs/INSTALL.md §6d.
- **The info as a full page**: the expand arrows in the panel show the item as a
  page of its own (cover on the left, details in two columns; a plain page on a
  phone) with its own address to reload or share inside the console (Copy link).
  Reduce, Back or Esc return to the panel where you were. ‹ › work there too.
- **Previous and next from the panel**: the info panel has ‹ › with "3 of 12"
  for the list the shelf shows (its sort and filters), and ← → do the same; the
  shelf's arrow keys take an open panel along. An item that leaves a filtered
  list keeps its neighbours.
- **Edit a collection from its own view**: Edit collection opens a panel to add
  items (search your library, click Add or press Enter), remove them, and put them
  in order (to the top, up, down), rename or delete the collection. Each change is
  saved at once and its message has Undo; dragging covers on the shelf has Undo
  too. A selection on a collection's shelf can be removed from it in one go.
- **Titles in other languages** (migration 0018): a movie or series keeps its
  title in English, Italian and Danish (`catalog.item_title`), from TMDB's
  translations when it is added or filled, or typed in the details editor (one
  field per language; yours are never replaced by TMDB). A **Titles** menu in the
  toolbar shows the shelf, the list, the search and the details in one language
  (English, Italian, Danish or the original), kept in this browser; a missing
  title falls back to the original one when the film was made in that language.
  The filter box and the search find an item by any of its titles, and the
  search names the title it matched. The details list the other titles.
  `medialib titles [--apply]` fetches them for the movies and series already in
  the library (needs the TMDB key).
- **Random order**: a collection can be sorted Random. The order is new each time
  the page or the collection opens and stays put while you browse; Shuffle (in
  place of the sort direction) deals again.
- **Touch ID / Face ID still unlocks after five wrong passwords**: the ten-minute
  lockout now holds back only the password, and a refused passkey does not count
  towards it (the same in the agent and finance consoles). Parallel wrong
  passwords can no longer get past five checks (a try is reserved before the
  check).
- **The page's bar stays in view**: the title, status chips, Filter, sort and
  layout stay under the top bar while the shelf or the Visuals scroll. On a
  phone they are one row that scrolls sideways, Filter first. The filter pane
  stays with its button.
- **A film's collection, from the film**: a film in a collection shows the
  collection's other films under its title, with the one before and after, so
  the next film opens without going back to the shelf.
- **One unlock for the consoles on this host**: the unlock is a signed cookie
  that any console reading the same password file accepts (the agent console's
  unlock sets it as well), instead of a session in this process's memory. It
  lasts 30 minutes from its last use and at most 12 hours; a restart no longer
  locks; a new password ends every unlock. Keep unlocked needs no password
  while the unlock runs, and with a passkey a locked change asks for Touch ID /
  Face ID at once and then goes through.

## [1.0.2] - 2026-11-02

- **Reopening the console**: the page always matches the left pane. The kind and
  the collection were kept apart, so after a movie collection had been opened
  once, reopening on Books showed the movies under the Books pane and filters.
  A kept collection of another kind now gives way to the kept kind, and changing
  kind keeps the collection too.

## [1.0.1] - 2026-10-28

Fewer ways to do the same thing, and more of the list editable.

- **No Select button**: unlocked, every cover has its check, like the list's
  rows (with a mouse it shows on hover; on a touch screen it is always there).
  Click a check to pick a cover; while any is picked, a click on a cover picks
  it too, the shelf-row toggles show, and All / None appear in the toolbar.
  Esc clears the picks. Covers still drag into a new order when none is picked.
- **Edit** has a small spreadsheet picture and works from the grid too (it
  switches to the list, which is the spreadsheet).
- **More cells in Edit for movies and series**: a movie's runtime, the
  original language and Where (the place of the last watch) are now edited
  in the row, pasted from Excel or Sheets and filled down like the others. A
  place needs a watch to go on: give the row a watched date first (one save
  can do both). A runtime you type is yours: TMDB's Fill missing leaves it.

## [1.0.0] - 2026-10-27

The console is complete for its one user: fast on a big library, kind to
mistakes, at home on the phone. From here on, versions follow semantic
versioning strictly (a breaking change to the data or the API is 2.0).

- **Covers in the size the screen needs**: a shelf cover offers 160, 320, 480
  and 640 px and the browser takes what the column width and the screen's
  density need (L covers on a Retina screen are sharp, S covers on a plain
  screen are light); small places (list rows, search, Trash, seasons) take
  160 px. The server makes the four sizes of the chosen covers in the
  background (about 110 KB more per cover), never enlarges a small original,
  and no longer makes thumbnails one at a time behind a single lock.
- **The flying cover** lands as a book (2:3) on a phone too, centred above
  the sheet, and turns sharp (640 px) as soon as that picture is decoded.
- **Opens at once**: the console keeps the last library in the browser and
  draws it before the server answers (read-only until it does: "Connecting…");
  without the server it stays, marked "Offline · the last copy", with Try
  again. Coming back to the tab after a minute away checks for changes and
  redraws only if the library changed and nothing is being edited. The server
  builds `/api/library` again only when something changed (the newest audit
  entry, or a write through it), at most every 30 s otherwise.
- **The book panel is a place**: an open book is in the address
  (`#item=…`): Back (or the iPhone's swipe) closes the panel, Forward opens it
  again on its own shelf, a reload or a link opens the same book (closing it
  then stays in the console). Opened from the keyboard, focus goes to its title.
- **Phone**: the panel is a sheet over a dimmed backdrop (a tap on it closes
  the sheet, after asking if a form is open), its ✕ stays at the top while scrolling, scrolling it doesn't
  scroll the page behind, the selection bar waits behind it; the "Filter this
  list" box takes the room it needs.
- **Undo**: Move to trash, Archive, Unarchive and Move to section offer Undo
  in their message (each item goes back where it was; only what that action
  changed); the bar's "Move to trash" is one click now, and focus goes to
  its Undo. Messages stack above the selection bar (three at most), can be
  dismissed, stay while pointed at or focused, are read by screen readers with
  their action, and errors stay longer.
- **The lock**: three minutes before it, a message and a "Keep unlocked"
  button (Touch ID / Face ID, or the password); renewing keeps open forms
  and typed rows as they are, and the password field keeps what is typed.
- **Fit a column** of a long list measures every row, not only those drawn.
- **Server**: opening a book reads its history through the audit index
  (it read every edition and reading change before); bulk `restore`.
- **Browser checks** in the repository: `tools/uicheck/` runs the console in
  headless Chromium against a copy of the dev database (shelf, keyboard,
  spreadsheet, the review regressions, this release, timings).

## [0.10.0] - 2026-10-27

- **A big library stays quick**: measured at 1,680 items on a slow CPU (4x
  throttle), every click took 1.5 to 2 s because each one rebuilt the whole
  shelf and laid it out again. Now:
  - selecting a cover costs about 0.1 s (was 1.8 s); Select on/off, All,
    None, a row toggle or a list check change only what changed;
  - cover size, a status chip, the filter box, opening and closing a book
    0.25 to 0.35 s (were 0.9 to 1.6 s): the shelf keeps its covers, rebuilds a
    card only when its item changed, and cards out of view cost nothing
    (`content-visibility`), while the hover lift, the shadows and the
    selection ring look as before;
  - grid to list 0.25 s (was 2 to 3 s): a long list draws only the rows on
    and near the screen, in a fixed table layout, with small thumbnails;
  - the shelf boards are placed from the grid's row sizes in one read, and
    only rewritten when they move;
  - pointing at covers no longer tests thousands of nested positioned boxes.
- **Spreadsheet mode**: Escape leaves a cell without throwing the table away;
  Enter goes down a row and Ctrl/Cmd+Enter saves; Cancel asks before
  discarding typed changes (and so do Select and Grid); what was typed
  survives a sort, a filter that hides the row for a while, a redraw, a save
  that failed for some rows (those rows are marked) and the console locking;
  undo works after a redraw;
  "Saved" is only said when it saved; language lists are filled when opened.
- **Locks and double clicks**: an action stopped by the lock runs right after
  unlocking, if the page is still where it was (not after moving to another
  book, cancelling, or 10 minutes); saving a reading, adding a book, a bulk
  action or the table save can't run twice at once (a double click adds one
  reading); a busy cursor shows while something is being saved.
- **Keyboard and focus**: Escape closes the top layer first and never clears
  a selection or a draft from a text field; arrow keys move between covers;
  closing the panel puts focus back on its book; the filter box keeps its
  focus and caret while the shelf follows the typing; Tab reaches every row
  of a long list, which tells screen readers how many rows it has.
- **Smaller things**: a live "12 of 154" count when the shelf is narrowed;
  "Clear the filters" also clears the typed filter and the status chip; the
  typed filter belongs to one shelf; covers that fail to load show their
  title; going from book to book with the panel open no longer replays the
  flight; Visuals opens without waiting for an unused request; "Can't reach
  the library server. Is Tailscale on?" instead of "Load failed", with a
  Try again button; an "Opening the library…" placeholder; toasts are
  announced to screen readers and readable in dark mode; on a phone, form
  fields are 16 px so Safari doesn't zoom into them; the Sort menu saves once.
- **Server**: 160 px thumbnails are made in the background too (list rows);
  thumbnails are decoded at a reduced scale and written as baseline JPEG;
  JSON without spaces.

## [0.9.0] - 2026-10-27

- **Spreadsheet mode in the list's Edit**: select cells by clicking, shift-clicking
  or dragging; Ctrl/Cmd+C copies them as tab-separated text and Ctrl/Cmd+V pastes
  what Excel or Sheets copied (one value fills the whole selection; a block lands
  from the selected cell down and right); Ctrl/Cmd+D fills down, Delete clears,
  Ctrl/Cmd+Z undoes the last grid action, and a Paste button reads the clipboard
  for browsers where the shortcut is not at hand. Pasted text is checked per
  column (status and language by name or code, rating 0-10, dates as
  yyyy / yyyy-mm / yyyy-mm-dd, pages, version, categories by name); a value that
  doesn't fit is marked red and left out. Changed cells are tinted until Save.
- **Faster saves**: a row of the batch is now one transaction (status, date and
  details together, all or nothing): 154 rows with status, rating and date
  changes save in about 1.9 s instead of 3.2 s.

## [0.8.5] - 2026-10-27

- **Saving many rows is fast**: the list's Edit mode sends all its changed rows
  in one request (`POST /api/items/batch`) instead of one to three per row, and
  gets the saved rows back; 150 rows went from about 10 s to half a second.
  Each row is still saved on its own with the same provenance, audit and
  database rules, and one that fails (a rating of 99) doesn't stop the others.
- **No full reload after an edit**: saving in the detail panel (status, rating,
  version, review, readings, cover, EPUB) refreshes just that item's row
  (`GET /api/rows`) instead of loading the whole library again; collections
  still reload it, as they change the shelves too.
- A browser closing an idle connection no longer prints a traceback in the log.

## [0.8.4] - 2026-10-27

- **Faster loading**: the page and the JSON are gzip-compressed (the page
  267 KB to 74 KB, the library 144 KB to 25 KB); `index.html` and the library
  are revalidated with an ETag, so an unchanged one costs a 304 and no body;
  connections are kept alive (HTTP/1.1, `TCP_NODELAY`), so a shelf's covers no
  longer open a connection each; the shelf thumbnails are made in the
  background at start; covers decode off the main thread.

## [0.8.3] - 2026-10-26

- **Filter**: the date and range sections (Read / Watched, Published /
  Released, Rating, Pages / Runtime) have a "Not set" choice: only the items
  without that value, e.g. watched with no date. Moving the slider again
  takes it off.

## [0.8.2] - 2026-10-26

- **List columns**: drag the edge of a column header to change its width,
  double-click it to fit the content; the widths are kept per kind in this
  browser.
- **Filter**: past five values a facet shows the five largest and puts the
  rest in a "+ N more…" dropdown (what you pick shows as a toggle); every
  facet can pick the items without a value ("Not recorded", "No tags", "No
  category").
- **List**: the 🗑 is only on the Edit rows now (it asks, then takes that row
  out and keeps what you typed in the others); the checks are a little
  larger, on the covers too.

## [0.8.1] - 2026-10-26

- **List view**:
  - unlocked, every row has its check (and one at the top for all shown)
    without pressing Select first; the quick-action bar appears as soon as
    something is checked;
  - a 🗑 on each row that asks once more before moving it to the trash;
  - the title opens the details (again: closes them); a click elsewhere on
    a row closes them;
  - **Edit** in the toolbar turns the whole list into fields (it replaces the
    ✎ on each row); **Save** stores only the rows that changed, Cancel or
    Escape drops it all;
  - the Read / Watched date can be edited: it moves the last finished
    reading or watch (and its start, when that was later), or adds one when
    there is none.
- **Edit all…** has the Read / Watched date too (`ended` in `POST /api/bulk`).
- **Places to watch**: SSD and Streaming join the list, and "+ Your own…" in a
  watch's Where adds one of your own for good (`POST /api/platforms`; Other
  stays last). Migration 0017.
- **Grid**: no delete button on the covers any more (deleting one is in the
  list and the details); Select still picks covers to act on together.

## [0.8.0] - 2026-10-26

- **Sections** in the left pane: folders for your books, movies and series.
  An item lives in one section or in the main library; the main shelves show
  what is in none. Two are built in: **Archive** (out of sight, nothing
  deleted) and **Test**; both stay out of the Visuals and search, your own
  sections count everywhere. Migration 0016 (the statistics views leave
  Archive and Test out).
- **Select** (unlocked): a check on every cover (and a column in the list), a
  toggle at the start of each shelf row, All / None.
- **Quick actions** on the selection: Mark as read / watched, Move to a
  section, Archive / Unarchive, Add to a collection, Delete, and **Edit all**:
  one blank row over the shelf where only what you fill in (status, rating,
  category, tags to add, version, language, added date, collection) changes;
  everything else stays as each item has it.
- **Delete from the shelf**: unlocked, a button at the bottom right of each
  cover (it asks once more) moves it to the trash.
- `medialib test-data` fills the Test section with made-up books, movies and
  series (titles start "Test ·"); `--remove` deletes them all again.
- Fixed: a series with seasons in the trash could not be deleted for good (the
  30-day purge stopped on it).
- Fixed: the nightly base backup folder was readable by its owner only, so the
  health check saw an older one ("base backup < 26 h" failed).

## [0.7.0] - 2026-10-26

- **Film collections**: films that belong together (a trilogy, a saga) show
  as one card on the Movies shelf, the films stacked behind the first poster
  with their number on it, the way a series shows its seasons. The card
  opens a panel listing the films in release order, each opening its own
  panel, which links back to its collection. Filters, sorting and Visuals
  still count each film; a collection with one film in view stays a plain
  card; dragging the card moves all its films. Collections come from TMDB
  (filled on import, "+ Add movie" and Fill missing) or from a group the
  owner names in a watch import file (`film_collection`), which replaces
  TMDB's. Migration 0015.

## [0.6.2] - 2026-10-26

- Fixed: `import-watch` could not move a title from a watchlist (To watch) to
  Watched when a later viewing history had it: the correction of a status it
  had written itself as the owner's is now written under that same label.

## [0.6.1] - 2026-10-25

- Fixed: `import-watch` left a title **To watch** when its only watch came
  from the owner's own list (an undated watch of source `owner`), though the
  file said Watched. New entries now get the file's status; a rerun corrects
  a status this importer wrote itself, never one set in the console or by a
  Joplin note.

## [0.6.0] - 2026-10-25

- **Movies and series**: the Database and Visuals pages work for them as they
  do for books. Shelf, list, filters and the detail panel show the director
  or creators, cast, runtime or seasons, countries and posters; a series is
  one card with its seasons listed (each with its poster, episodes and what
  you did with it). Visuals: watched over time (movies or seasons, or
  hours), ratings, directors / creators, genres, where you watched, country,
  original language, the watching calendar, and the library view.
- **Watches per season**: a watch of a series can name its season, the
  episodes seen and where it was watched (Netflix, Prime Video, HBO Max,
  cinema…). Migration 0014.
- **TMDB**: "+ Add movie / series" searches TMDB, and Fill missing fills a
  movie's or series' empty fields from it. Needs a key in
  `secrets/tmdb.key` (empty = off).
- **Import a watch history**: `medialib import-watch FILE.json` (dry run
  unless `--apply`) adds movies and series with their watches, tags and
  collections from a file made from viewing-history exports (DESIGN.md
  §15.3); a second run changes nothing.
- The Filter pane's facets follow the kind: Where you watched, Country and
  Tags for movies and series; Released instead of Published.

## [0.5.1] - 2026-10-25

- List view row editing also covers **categories** (a checklist by group,
  from the button in the Genre cell) and the **Added** date.
- API: `entry.added` (YYYY-MM-DD, not in the future) changes when a book
  entered the library; owner-labelled like every console edit.
- Fixed: adding a finished reading to a book still To read left it To read;
  it now becomes Read.

## [0.5.0] - 2026-10-25

- **Page filter on Visuals**: one filter for every chart and tile on the page
  (status, version, language, category, read and added dates, published,
  rating, pages, EPUB, review), kept apart from the Database filter. The
  per-chart pickers (the time chart's year/month, the library's All / Read /
  Not read chips) are gone. A Read date in the filter also limits which
  readings count. All charts are now counted in the browser from the library
  list, so they follow the filter.
- **Books read over time**: an X-axis range slider at each level (year,
  month, day keep their own range), and Per period / Cumulative.
- **Pies**: authors, genres, languages (and the library's categories,
  languages, versions, authors) as pies by default, 8 colours + Other, with a
  Pie / Bars switch per chart (remembered) and the table view. A value keeps
  its colour while you filter. Slices and legend rows pick their books.
- **Reading calendar**: last 12 months, any single year or all years stacked;
  follows the page filter; click a day for its books.
- The library list carries each book's activity days (dated starts,
  finishes, progress).
- **List view**: only the cover opens a book's panel (a click elsewhere on
  the row does nothing); with the console unlocked, ✎ next to the cover edits
  title, authors, status, rating, pages, language and version in the row
  (Enter saves, Escape cancels; only changed values are written).

## [0.4.0] - 2026-10-25

- **Version of a book**: Paper, Ebook or Audiobook, one click in the book's
  panel (the editor keeps paperback and hardcover), chosen when adding a book
  (an EPUB defaults to Ebook), a small mark on ebook and audiobook covers, a
  Version column and sort in the list. Each reading has a "Read as" (new
  readings take the book's version; Joplin audiobook notes already set it).
- **Opening a book is smoother**: the panel opens at once with the cover and
  title while the details load, the covers glide aside to make room instead
  of jumping, and the book stays on its shelf while its copy flies open.
  Edits no longer redraw the whole shelf (no cover blink), and the panel
  keeps its scroll position.
- **Filter pane**: a Filter button opens a small pane with toggles (version,
  language of the book or original, categories, EPUB, review) showing how
  many books each leaves, and sliders for the read and added dates (by year,
  month or day, narrowed to a year or month), published year, rating and
  pages. Active filters show as removable chips; the choice is remembered.
- **Interactive visuals**: click a bar (a language, category, author, genre,
  rating, decade, version or period) to see its books under the chart, then
  open one or show them all in the Database with the matching filters.
  "Books read over time" replaces the per-year and per-month charts: books
  or pages, per year, month or day, narrowed to a year (and month), scrolling
  sideways when long. The library view gains a Version chart.
- The library list now carries each book's format, latest reading medium and
  finished readings (date, precision, language, pages, medium).

## [0.3.2] - 2026-10-25

- The wood covers the whole page: a wooden top rail, the left pane and the
  shelves on the wood, panels and cards as paper, and a warm palette to
  match. The shelves run from the left pane to the window edge.
- A button at the top left hides the left pane (remembered per browser).
- The cover opening is slower (about 1.6 s).

## [0.3.1] - 2026-10-25

- **Bookcase**: the book area is a wooden case (light wood, walnut in dark
  mode) with a board under every row across the case; pointing at a cover
  lifts and enlarges it; clicking flies the cover to the info panel and opens
  it on its spine (not with Reduce motion).
- **Find link**: the address can be changed from a book's panel (Change
  address), kept over `.env`; the search words go in form-style (`+` for
  spaces).
- Deploy script: on a tagged Tailscale node the owner login is taken from
  the untagged devices, not the node itself (which made the console
  read-only for the owner).

## [0.3.0] - 2026-10-25

- **Trash**: deleting a book moves it to the Trash for 30 days (restore or
  delete now); a daily `purge-trash` then removes it and its files for good.
  A re-import doesn't bring deleted books back.
- **Categories**: two levels, Fiction and Non-fiction with their categories,
  in the left pane, a toolbar picker and the editor. `medialib categorize`
  moves existing books onto the tree from your labels and provider subjects
  (a report says why for each book); new books get theirs on arrival.
- **Metadata fill**: Google Books (with an API key), Apple genres and Open
  Library subjects for categories, title-only search with one row per edition
  and summary products dropped, and **add from an EPUB** (its own metadata,
  cover and file).
- **Read in the browser**: a built-in EPUB reader (foliate-js), plus a
  configurable "find this book" link for books without a file.
- **Visuals**: My reading / The library (categories, original language,
  authors, release decades).
- A light wooden shelf under the covers.
- Migration 0013. Fixed: the reading calendar counted deleted books.

## [0.2.0] - 2026-10-25

Readest and Joplin reach the library directly.

- **Readest**: an OPDS 1.2 catalog (`/opds`: Reading, To read, Recently added,
  Read, All books, search) of the books with an ebook file, and the KOReader
  sync protocol (`/kosync`) for reading positions. Moving into a book marks it
  Reading, the last page marks it Read, starting over after the end is a
  re-read. Copies Readest got from Calibre-Web are recognised by their old
  checksums; others can be linked once in the console. Separate generated
  login for reading apps (DESIGN.md §13.1).
- **Joplin review notes**: `medialib joplin` reads a Joplin sync folder
  (read-only) and writes each note's status, rating, review, dated reading and
  collections, matching the book in the library or through Apple Books + Open
  Library, never by guess (§13.2). `ops/joplin-sync.sh` runs it from cron.
- **Console**: a **Sync** section (Readest login and synced books, Joplin
  feed's last run and notes that need a look); history names Readest and
  Joplin as the source of a change.
- `medialib adopt-files` copies imported Calibre-Web EPUBs into the store.
- Migration 0012 (schema `sync`, `catalog.document_alias`, `ingest.run.summary`).
  Health: the Joplin feed's last run.

## [0.1.0] - 2026-10-24

First release.

- **Database**: PostgreSQL 18.6 schema in 11 forward-only migrations. Media items
  with subtypes (book work → edition → file; movie; series → season →
  episode), contributors with roles, external ids with unique constraints,
  covers, files with sha256 and the KOReader partial MD5.
- **Your side**: status, readings with date precision (re-reads are separate
  readings), rating 0–10, review, tags and genres, shelves with manual order
  and a display preference each.
- **Integrity**: field-level provenance with owner protection in the
  database, a hash-chained append-only audit log, soft delete, least-privilege
  roles (migrator, app, read-only), data checksums.
- **Import** from Yamtrack and Calibre-Web Automated: dry run by default,
  idempotent, a completeness report, and values changed in the console are kept.
- **Metadata fill** for new books: Apple Books (iTunes Search) for the cover
  and basics, Open Library by ISBN for the rest, behind a provider interface.
- **Console**: Database (Apple Books-style shelf with drag reorder,
  collections, sort, Read / To read / Reading filters, detail panel with
  editing, cover and EPUB upload, add a book) and Visuals (per year and
  month, pages, ratings, authors, genres, languages, reading calendar).
  Movies and Series are visible and empty.
- **Operations**: Docker Compose (db + app + tools), WAL archive, dumps,
  nightly base backup, weekly restore test, `/api/health`.

Known limits: the statistics bucket days in one fixed time zone (migration
0007; a setting is planned); a single owner.
