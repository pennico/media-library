# Security policy

## Reporting a vulnerability

Please report security issues **privately** through GitHub's private
vulnerability reporting:
[Security tab → "Report a vulnerability"](https://github.com/pennico/media-library/security/advisories/new).
Only the maintainer can see the report.

Please don't open a public issue with security details. If the form is
unavailable, open an issue that only asks for a private channel. You can
expect an acknowledgement within a week. Fixes go to `main` and into a new
tagged release; there are no maintained release branches. The latest tag is
the supported version, and each security fix gets a tag of its own.

## Security model

The console holds one person's library: reviews, ratings and reading
history. It is built to be reachable only from your own devices.

**Who can see it.** Anyone on your tailnet who can reach the published port
can read the library and its statistics. Don't publish it with Tailscale
Funnel. Reads (catalog, item detail including review text, covers,
statistics) are open to every tailnet peer (D20). Book files
(`/api/files/<id>`) and the reader page (`/read`) need the owner's Tailscale
login, with no unlock (D92). Reading apps fetch files through
`/opds/files/<id>` with the owner's login plus the reading-app password
(D30).

**Who can send the login header.** The server takes `Tailscale-User-Login`
as the caller's identity. Tailscale Serve sets it, but any process that
reaches `127.0.0.1:8099` can send it too: other containers on the app's
networks, every process on the host, and containers on the host network.
Set `TRUSTED_PEERS` in `.env` (IPs or networks, comma-separated) to the
address Tailscale Serve connects from: then the header counts only from those
peers, and from any other it is ignored. That shuts out containers that reach
the app over its Docker networks, **not** what runs on the host: Docker
publishes the port through the bridge's gateway, so Serve, host processes and
host-network containers all arrive from the same address and still count.
Keep the host itself trusted only with what you would let act as the owner.
A wrong entry stops the start, so a typo can't open or close access
unnoticed; a right entry that is not Serve's address locks the owner out of
writes, so look it up first (the console keeps no access log, only the
login trail below:
`docker inspect medialib-app --format '{{range .NetworkSettings.Networks}}{{.Gateway}} {{end}}'` lists the gateways; a host-side connection comes from one of them).
Unset, every peer that reaches the port counts. The Joplin client
(`deploy/joplin`) is on a network of its own and can't reach the app.

**In the browser.** The console keeps the last copy of the library listing
(`/api/library`: titles, people, statuses, ratings, dates, tags; no review
text, no files, no secrets) in the browser's Cache Storage, to draw it at
once on the next visit. It holds what that browser could already read; clear
the site's data to remove it. Unlocks are never stored there.

**Who can write.** Every write needs all of these:

- the `Tailscale-User-Login` header that Tailscale Serve adds equal to
  `OWNER_LOGIN`;
- a live unlock, from the scrypt **password** hash in a file or a
  **passkey** (WebAuthn ES256: origin, single-use challenge, relying-party
  hash, user verification, signature and counter checked);
- the unlock cookie (`__Host-` prefix, HttpOnly, Secure, SameSite=Strict);
- the `X-Console-Action` header, which another site can't send without a
  CORS preflight that the server never answers;
- a same-origin `Origin`.

**The unlock** is a signed cookie, not a session in the server's memory.
It is signed with a key derived from the console password hash file
(HMAC(hash file, 'console-unlock-v1')). Anyone who can read that file can
mint an unlock, so treat it as a key: readable only by the consoles, and
backed up like one. A new password ends every unlock. An unlock lasts 30
minutes from its last use (each use renews it) and at most 12 hours from
Touch ID or the password; Keep unlocked renews it without the password
within those 12 hours. A restart does not lock.

- **Shared with other consoles.** Any console that reads the same password
  file accepts the same cookie (D27), so one unlock opens all of them.
- **The cookie goes to every service on the same host name.** Browsers send
  it to every port of that name, so every console published on the host name
  shares it. Give each trust zone its own host name where Tailscale allows
  it.
- **Lock** ends that unlock and every renewed or earlier copy of its cookie
  (D92). The end is recorded in the state folder (`ended-unlocks.json`, kept
  until the 12-hour cap), so it survives a restart and reaches every
  media-library process that uses the same state folder. With a shared unlock
  folder (`CONSOLE_UNLOCK_DIR`, D105) the list is kept there instead, so a Lock
  in any console that uses the folder (agent-console, a finance console) ends
  the unlock in all of them; without it, other consoles keep their own list.
- **The signing key.** Without a shared unlock folder the cookie is signed with
  a key derived from the password file. With one, the key is a random 32-byte
  file `key` in that folder, made by the first console that needs it, combined
  with the password file (D105): reading the password hash is no longer enough
  to make a cookie, and deleting `key` ends every unlock.
- **Lockout.** Five wrong passwords in 10 minutes block the password for 10
  minutes. A passkey still unlocks during a password lockout, and a refused
  passkey does not count towards it.
- **The login trail.** Every unlock, passkey login and Lock writes one line
  to the app's stderr (the container log, `docker logs medialib-app`): UTC
  time, `auth`, what (`unlock`, `passkey`, `lock`), the result (`ok`, `fail`,
  `refused` with a reason such as `locked-out` or `not-owner`, or
  `no-unlock`), the Tailscale login the console trusted (`-` when none) and
  the peer address, for example
  `2026-01-01T10:00:00Z auth unlock fail login=owner@example.test peer=192.0.2.1 fails=2`.
  Never the password, the passkey's signature or the cookie; values from the
  request are cut to printable characters without spaces, so a header can't
  add a line or a field. Data changes are in the audit log; nothing else of a
  request is logged. Container logs go when the container is recreated: keep
  them elsewhere if you need them longer.

**Reading apps** (`/opds`, `/kosync`) can't unlock, so they use their own
login: a user name and a generated password in a file, never the console
password, because the KOReader sync protocol sends md5(password) with every
request (Basic auth also works). The `Tailscale-User-Login` header must still
be `OWNER_LOGIN`. Twenty failed logins in 10 minutes block them for 10
minutes; a refused try counts only when it names the configured reading-app
user. `/kosync/users/create` accepts only `application/json` (or `+json`)
bodies, so a cross-site form can't send it (a preflight is never answered).
These paths have no cookie, so they skip the Origin and `X-Console-Action`
checks;
they can read the catalog and files and store reading positions, which move
a book's status. The console shows the password only after unlocking.

**The EPUB reader** (`/read`) runs under its own Content-Security-Policy:
scripts only from the server (`script-src 'self'`, no inline), book sections
in blob: frames that inherit it, so scripts inside an EPUB don't run. EPUB
metadata is read in memory with entity-free XML parsing and size caps.

**Content-Security-Policy of the console**: `script-src 'self'` plus the
sha256 of each inline script of `web/index.html` (computed by the server when
it reads the page), no `'unsafe-inline'` for scripts; `style-src` keeps
`'unsafe-inline'`. The reader page keeps its own, stricter policy.

**Deleting for good** goes through one database function with the table
owner's rights; the app role still has no hard DELETE, and the audit log
keeps what was removed.

**Joplin notes** come in as a read-only tar stream of the sync folder; the
app gets no credentials for wherever Joplin syncs to. The optional To watch /
To read lists use a separate container with the Joplin CLI (`deploy/joplin`):
it alone holds a login for the sync target (a Docker secret, and the CLI's own
profile, which has no keychain: use a login that sees only the Joplin folder),
has a read-only filesystem and no capabilities, changes only the two list
notes, and refuses to sync when it would change anything the owner's devices
share (DESIGN.md §22).

**What the app can do.** The app container has a read-only filesystem, no
capabilities and no Docker socket, and runs as the install user. It connects
as `ml_app`, which can read and write the catalog and library but cannot
change the schema, truncate, or edit the audit log. Its rights are narrow:

- no EXECUTE on `audit.record_external` (migration 0033), so it can't
  back-date history; the retired history import needs a one-off grant, run
  by hand and revoked after the run;
- UPDATE on `library.platform` only for the `position` column (0035);
- `catalog.item_title` and `catalog.document_alias` are under the owner
  rule and the item lock, like the other catalog tables (0034);
- no DELETE on `catalog.person`: `catalog.purge_people(days)` (SECURITY
  DEFINER) deletes only people no contribution names, and refuses a wait
  under 1 day; `catalog.uncredited_people(days)` is a plain read (0038).

Statistics use `ml_readonly`. The database has no host port and sits on an
internal network with no route out.

**Containers with a route out**, and what they call:

| Container | Calls |
|---|---|
| `app` (the console) | Apple Books (iTunes Search), Open Library and its cover storage at archive.org, Google Books (with a key), TMDB (with a key); cover and poster downloads from those |
| `tools` (one-off imports, fills, categories) | the same providers |
| `joplin` (optional, `deploy/joplin`) | only the Joplin sync target, on a network of its own |

`db` has none. If you narrow the app's egress, it needs https to
itunes.apple.com, openlibrary.org, www.googleapis.com, api.themoviedb.org,
the cover hosts below, archive.org and *.us.archive.org.

**Outbound requests.** The app fetches outward only over https. Cover images
come only from image.tmdb.org, covers.openlibrary.org, *.mzstatic.com and
books.google.com, and may be redirected only to those or to archive.org /
*.archive.org (Open Library's cover storage). Every redirect hop is checked
before it is followed, and plain http and file:// are refused, so a
provider-given or redirected address can't reach the server's own network or
files. Metadata lookups (Apple, Open Library, Google Books, TMDB) are https
to any host. Each fetch has an overall deadline (covers 60 s, lookups 15 s)
read against the clock, so a slow or hostile server can't hold a request
open (`medialib/outbound.py`, D92).

**In the database.** Writes must name their source and client; a trigger
refuses automated changes to values the owner set; every change to `catalog.*`
and `library.*` lands in an append-only, hash-chained `audit.change`
(`audit.verify()`). `ingest.*` and `sync.*` are feed bookkeeping and not
audited; what they cause in the catalog and library is. The data commands
(`undated-watches`, `extra-editions`, `adopt-files`, `retired-files`) write as the owner's
source, so the audit shows them as the owner's approved changes.

What the chain shows: `audit.verify()` detects a row changed or removed in
the middle while later hashes were left alone. On its own it does **not**
detect rows deleted at the end, an emptied table, or a chain recomputed from
some row on. Those are caught by comparing the head kept outside the
database: the health check's state file (`state/audit-head.json`, check
"audit chain head kept"), the head saved with each dump, and the weekly
restore test, which checks it in both restored copies (D94).

**Uploads.** Covers (JPEG/PNG/WebP, 15 MB) must open and verify in Pillow
as one of those formats; EPUBs (500 MB) are checked to be real EPUB containers and stored by
sha256, never by the uploaded name.

- Covers: only JPEG, PNG and WebP are opened. A cover is refused above 40
  MP, or when one decode would need more than 128 MB; that limit is lower for
  WebP (about 6 MP) and colour PNG (16 MP). Covers above 12 MP are stored at
  half size. Thumbnails check the size before decoding, and decodes above 32
  MB run one at a time.
- EPUBs: at most 20,000 entries (checked from the zip's end record before
  parsing), a central directory of at most 4 MB, at most 2 GB declared
  unpacked size, and `mimetype` read with a 64-byte bound.
- Upload temp files cut off by a restart are swept after 2 hours.

**Secrets** are files passed as Docker secrets, never environment values.
No secret is in this repository; CI scans for private patterns.

**Supply chain.** Python dependencies are installed from lock files with
every file checked against its hash (`requirements.lock`, and
`requirements-dev.lock` in CI); the browser checks install Playwright from a
committed `package-lock.json`. GitHub Actions are pinned by commit SHA. The
database image is pinned by tag and digest (`postgres:18.7-bookworm@sha256:…`,
D103); the app's Python base image by tag, and `deploy/update.sh` builds
with `--pull`, so each update takes the newest image of that tag.
`.github/dependabot.yml` watches `requirements.txt` / `requirements-dev.txt`
(Dependabot reads no `.lock` names, so the hash locks are regenerated by
hand) and `deploy/joplin`'s npm lock, with version-update pull requests off;
versions move by hand. Because Dependabot does not see the locks, the
`Dependency audit` workflow (`.github/workflows/audit.yml`) runs `pip-audit`
on them on every push and pull request and weekly, and fails on any known
advisory; an accepted one is listed there by id with its reason here.
Accepted today:

- **CVE-2026-137940** (GHSA-rr9w-vmjp-9cg9, Pillow 13.0.0, moderate), since
  2026-12-23, until a fixed Pillow is released and pinned. An `ImageMath`
  integer division of a crafted 32-bit TIFF can crash the process. Nothing here
  uses `ImageMath`, and covers are opened as JPEG, PNG or WebP only
  (`medialib/covers.py`, `FORMATS`).

**The Joplin client's npm tree** (`deploy/joplin`, Joplin CLI 3.7.1) has
known advisories. Its version is held to what the owner's Joplin apps accept
(D74), so they are accepted until a newer CLI is allowed; it runs with a
read-only filesystem, no capabilities and a login that sees only the Joplin
folder. Baseline, `npm audit --omit=dev` on 2026-12-13: 63 advisories,
critical 4 (cross-spawn, form-data, request, tar), high 25, moderate 31,
low 3. Run it again with each release and record the new numbers here.

## In scope

- writing without the owner login, an unlock, the header or a same-origin
  `Origin`;
- an unlock that outlives Lock, its 30-minute idle end or its 12-hour cap;
- a login header that counts from a peer outside `TRUSTED_PEERS` when it is
  set;
- an outbound fetch that reaches a host or scheme outside the rules above;
- reaching the database or files outside the app's roles and folders;
- getting around the owner protection or the audit chain;
- script injection through library data the page renders (titles, reviews,
  provider metadata);
- unsafe handling of uploaded covers or EPUBs;
- passkey verification flaws;
- using `/opds` or `/kosync` without the reading-app login, or reaching
  anything beyond the catalog, the files and positions through them;
- crafted Joplin notes or sync folders that write outside what a note may
  change.
