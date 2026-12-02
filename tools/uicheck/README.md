# Browser checks

The console's behaviour and speed, checked in headless Chromium against a copy
of the development database, or of a made-up library (`--made-up`). `tests/` checks the server and the database; these
check what only a browser shows: the shelf, selection, the spreadsheet mode,
the keyboard, the phone sheet, the cached library, and how long clicks take.

| Script | What it checks |
|---|---|
| `checks/shelf.js` | grid, boards, sort, size, Select mode, bulk bar, detail, drag-to-reorder, chips, filter box, the windowed list, Edit drafts |
| `checks/keyboard.js` | Escape and Enter, arrow keys, counts, broken covers, focus, double submits, the lock |
| `checks/regressions.js` | row toggles after a sort, card reuse after a reload, kept actions after unlocking, list scroll and Tab, undo, drafts across filters |
| `checks/spreadsheet.js` | Edit mode as a spreadsheet: paste, fill, copy, undo, save |
| `checks/release-1.0.js` | toasts and Undo, srcset, history and reload, the flight's sharp face, the cached library, Keep unlocked, column fit, the phone sheet |
| `checks/reopen.js` | closing and reopening: the kind in the pane, the shelf and the items on the page agree |
| `checks/titles-random.js` | 1.1.0: the Random order (new per opening, steady while browsing, Shuffle), titles in other languages (shown, filtered, searched, listed and edited) |
| `checks/collection-edit.js` | D70: a collection's editor (add by search, Enter, up, down, to the top, remove, Undo of each), Remove from collection on a selection, rename, delete, 375 px |
| `checks/panel-nav.js` | D71: ‹ › and "3 of 12", ← →, the address replaced, the ends, the shelf's arrow keys taking the panel along, an item leaving a filtered list, the list layout, the phone sheet |
| `checks/full-page.js` | D72: expand and reduce, `#page=` and its history entry, Back / Forward / Esc, the shelf's scroll kept, ‹ › on the page, a link into the page, ✕ from it, two columns, the phone page |
| `checks/panel-bottom.js` | the panel's last line (Move to trash) can be scrolled into view: wide screen at the top and scrolled, a narrower window, the phone sheet |
| `checks/joplin-lists.js` | D73: the Sync page's Joplin lists (lines left with why and candidates, added items, a failed client run, a conflict copy, 375 px) |
| `checks/series.js` | D76-D81: Create series… on a selection (the name asked, the order shown, a move named), Undo; one card; the series' panel (order ⤒ ↑ ↓, remove, rename, delete, each with Undo); a book's "Book 2 of 3" and strip; Add to / Remove from series; ‹ › counting the card once; the page view; the list layout; a section; filter box and search; the trash keeping a place; Movies' film collection; an older kept library; 375 px; locked |
| `checks/series-suggest.js` | D83-D87: Fill missing suggests a series (never applies it); a book's panel: Create series at once and with a list to tick (kept through a redraw), Add to your series by its number, Not this series, each with Undo; the bar's Suggest series and its review list (yours first, by number, untick, Undo); a failing lookup stops the run; Movies; 375 px; locked. Its books are made up; Open Library answers from `recorded/` |
| `checks/phone-touch.js` | the phone page bar (Filter, filter box, sort, chips first; Save/Cancel first in Edit mode, one short hint), All N in the selection bar, 44 px touch targets under a coarse pointer (desktop density kept; the row toggle's tap off the first cover), no sideways pan, the last row above the selection bar, the page view's cover, the watch form's hints, contrast ratios; 375 touch and 1280, light and dark |
| `checks/undo-bar.js` | Undo for Mark as read/watched, Edit all, Add to collection and Delete section; Move to trash at once with Undo; a message with Undo kept, counts and "Undone"; Cancel before the action in every two-button choice; 375 and 1280, light and dark |
| `checks/bar-popups.js` | "film collection" and "movies" words on Movies, the import chip not repeating the place watched, New section… / New collection… in the bar's popups, the film collection picker's filter box, focus kept in the filter pane and Edit all and given back to the opener; 375 and 1280, light and dark |
| `checks/fresh.js` | two devices: a console on screen follows edits made elsewhere (focus, return, timer), never redrawn while editing, a panel refreshing its card; the kept copy (version, time, saved rows, its age offline, another version ignored); the early library request; a re-check never undoes an unlock or a lock, a failed first load retries by itself; leaving with typed work asks, typed rows come back after a reload (also hidden while it loads, or offline at first), a tab switch leaves them as they are; 375 and 1280, light and dark |
| `checks/dates.js` | Date read sorted by the full date, Edit mode's "a date read wins" (also on a row being read), no dates after today (cell, form, Edit all), one full and one short date form, History in local time and in words, the Series "Seasons left" chip; 375 and 1280, light and dark |
| `checks/health-sync.js` | the top bar's health badge (failing and all well, locked and unlocked, focus and the 10-minute re-read, the preview, the revision), Sync pills late after 3 h, a To watch line written twice, Readest's table with a document not matched yet and a long title with no spaces, the reader's icons under its CSP; 375 and 1280, light and dark |
| `checks/add-form.js` | Add a book when the sources don't answer: the ones that didn't are named instead of "No confident match", Search off while a search runs (no second request); 1400 and 375 |
| `checks/perf.js` | click timings with budgets: `run.py --perf 10 4` clones the library 10x and slows the CPU 4x, times each click three times on Books and on Movies (film collections folded), and fails when a step's median misses its budget (below); `SERIES=3` first makes book series of every three books by one author (each clone its own) and times opening one |

## Running

```bash
python3 tools/devdb.py start                  # the dev database, with a library in it (medialib)
cd tools/uicheck && npm ci && npx playwright install chromium && cd -   # npm ci: Playwright from package-lock.json
.venv/bin/python tools/uicheck/run.py         # every check; or name some: run.py shelf keyboard
.venv/bin/python tools/uicheck/run.py --perf 10 4
.venv/bin/python tools/uicheck/run.py --made-up shelf keyboard   # on a made-up library instead
.venv/bin/python tools/uicheck/run.py --smoke # the smoke subset on a made-up library
```

Lookups never reach the network: `run.py` points the console at `recorded/`
(`MEDIALIB_HTTP_RECORDED`, lists of `{url, body}`), and a URL not recorded
is an error in the page. Nothing may be connected to the template database while the checks run (a
copy needs it alone): stop a dev console on it first. Each script gets its own copy of the dev database (`--template`, default
`medialib`) with the test items, its own console on a free port and a
throw-away password; the copy is dropped afterwards. The covers come from
`media/` (or `--media`; thumbnails missing there are made on the way).

## A made-up library

`--made-up` (and `--smoke`) first builds a library of its own on the dev
cluster, with no real data in it: `madeup.py` bootstraps and migrates a new
database as production does, then adds about 50 books (several authors, read /
reading / to read / paused / abandoned, re-reads and two reads in one year, five
languages, two book series), 18 movies (a TMDB-style film collection and one of
the owner's), 6 TV series with seasons and season watches (one with seasons
left), a section, the Archive, a collection of books and one of movies, and
covers drawn with Pillow (a coloured rectangle with the title). Every name is
invented. The items go in through the console's own write functions
(`medialib.web.writes`), so the database's rules and the audit hold. Its Books
are sorted by Date read and its Movies kept as a list, as a real library may be:
the checks must not assume otherwise. Each check then gets a copy of it (plus
`medialib test-data`, as on the dev library); the database and its covers (a
temporary folder) go again at the end.

To keep one (for screenshots, or to try a check by hand):

```bash
.venv/bin/python tools/uicheck/madeup.py --create madeup_shots --media out/madeup-media
.venv/bin/python tools/uicheck/run.py --template madeup_shots --media out/madeup-media shelf
.venv/bin/python tools/uicheck/madeup.py --drop madeup_shots   # then remove out/madeup-media by hand
```

`--media` must be a folder of its own (`out/` is git-ignored; in CI,
`.ci-media/`), never the library's `media/`.

## The smoke subset (CI)

`run.py --smoke` runs `SMOKE` in `run.py` on a made-up library: shelf,
keyboard, panel-bottom, full-page, series, panel-nav, reopen, regressions,
collection-edit and spreadsheet. They pass on any library and wait for what
the page shows, so they can run in a public CI on made-up data only (nothing of
the owner's library leaves the machine). The rest stay a by-hand run before a
release, on the dev library and on `--made-up`: release-1.0 and
release-1.0-fixes time the cover's flight and the offline copy with fixed waits
(flaky on a slow shared runner), titles-random tests a random order,
series-suggest, joplin-lists and topbar-collection answer from recorded or
mocked data that a CI run adds little to, and perf measures speed (below). All
of them pass on `--made-up` as well.

In CI there is no dev cluster: when `MEDIALIB_DB_HOST` is set (with
`MEDIALIB_DB_PORT` and `MEDIALIB_SECRETS_DIR`, as the test job sets them for a
Postgres service), `run.py` uses that server as it is and does not start
`tools/devdb.py`; only `--made-up` / `--smoke` make sense there. CI's
`browser-smoke` job does this: Node, `npm ci --ignore-scripts` in `tools/uicheck` (Playwright from the committed
`package-lock.json`) and `npx playwright install --with-deps chromium`, then `python tools/uicheck/run.py --smoke`.

## Writing a check that runs on any library

The dev library, the owner's and the made-up one differ in size, sort order,
layout and content, so a check finds what it needs instead of assuming it:

- a book series or film collection is one card (`.book.group`, id `c:<id>`):
  count cards through `foldCollections()`, pick cards of one item
  (`#grid > .book:not(.group)`), select them with `[id="b-…"]`, and compare
  addresses decoded (`decodeURIComponent(location.hash)`);
- a shelf may be kept as a list or sorted by any key: switch to the grid where
  cards are checked, and set the sort the check relies on;
- a list over 150 rows draws only the rows near the screen (`LWIN`): scroll to
  the row or narrow the list with the filter box first; clone the library until
  it is long enough when the windowed list itself is checked;
- not every item has a cover: take cards whose picture loaded, and skip (`SKIP
  …`) with a note when there are none;
- when exact values matter, make the items in the check (`api.addManual`, with
  invented titles) and read the server by id;
- wait for what the page should show (`waitForFunction`, `waitForSelector`),
  not for a fixed time.

`helpers.js` has the common ones (`toGrid`, `plainCards`, `card`,
`shownCards`, `cloneLibrary`, `toRow`, `coveredCards`).

## Timing budgets (perf)

Each step's median main-thread time (of three) must stay within two budgets:
a multiple of the same run's full redraw of the grid ("layout grid": every
card built again; for example a pick at most 0.8x it, opening the panel 10x),
with a floor of THROTTLE x 50 ms for a small library, and a ceiling of
THROTTLE x (150 ms + 1.2 ms per card) for every step, the redraw included.
Measured on 3 shared CPUs at `--perf 10 4`, the steps used at most about half
of their multiple and under a quarter of the ceiling, so a busy machine
does not fail the run but a pick that redraws the whole shelf does (it costs
about one full redraw). Change the `RATIO` table in `checks/perf.js` when a step
is meant to do more.

## Chromium without root

In a container without Chromium's system libraries (no root), unpack them
instead: `apt-get download` the packages Playwright lists, `dpkg-deb -x` them
into a folder, and run with `LD_LIBRARY_PATH` pointing at its `usr/lib/x86_64-linux-gnu`
and `FONTCONFIG_FILE` at a fonts.conf that lists a fonts folder.
