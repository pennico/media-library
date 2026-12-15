# Contributing

Thanks for your interest in media-library. Please read the
[Code of Conduct](CODE_OF_CONDUCT.md) first.

## Ground rules

- **The database enforces the rules.** A new rule is a constraint, domain or
  trigger in a new migration, with a test in `tests/test_schema.py` that
  shows the database refusing bad data. Never edit an applied migration.
- **Every write goes through `db.write_tx`** with a source and a client, so
  provenance, owner protection and the audit stay intact.
- **The import is lossless.** A new source field is either mapped or listed
  as dropped in `medialib/importer/fields.py`, with the reason.
- **Few dependencies, pinned with hashes** (`requirements.lock`). The page
  (`web/index.html`) is one file with no build step.
- **No site specifics or library data in the repository.** Hostnames,
  ports, paths and personal data belong in `.env` or in `private/` (ignored).
  CI runs `scripts/scan-private.sh` on the tree and on the new commits
  (messages, added lines; author and committer must be GitHub noreply
  addresses).

## Development

See the README. Tests need PostgreSQL 18: either the dev cluster
(`tools/devdb.py`) or any server you point `MEDIALIB_DB_HOST`,
`MEDIALIB_DB_PORT` and `MEDIALIB_SECRETS_DIR` at. The importer tests that need
a real Yamtrack/CWA snapshot in `data/` skip without it.

```bash
pytest -q tests/
scripts/scan-private.sh
scripts/scan-private.sh --history origin/main..HEAD   # your commits: messages, added lines, noreply identities
```

## CI

- **Hash-checked installs.** CI installs with `pip install --require-hashes
  -r requirements.lock -r requirements-dev.lock`. `requirements.lock` holds
  the hashes of the files for the image's platform (Python 3.13, Linux
  x86_64); `requirements-dev.lock` (pytest and what it needs) every file
  PyPI has for each version. To change a pin, edit `requirements.txt` or
  `requirements-dev.txt`, then write the new versions and their sha256
  values into the lock (`pip download --no-deps <name>==<version>` and
  `pip hash <file>`, or the hashes PyPI lists for that version), and check
  in a fresh venv that the install above still works.
- **Dependency audit.** `.github/workflows/audit.yml` runs `pip-audit` on
  the three locks (push, pull request, weekly) and fails on any advisory.
  Fix it by moving the pin; an advisory that cannot be fixed yet is
  accepted by adding its id to `ACCEPTED` in that workflow and the reason
  to SECURITY.md. pip-audit itself comes from `requirements-audit.lock`
  (regenerate with the `uv pip compile` command at its top). Locally:
  `pip-audit -r requirements.lock -r requirements-dev.lock --no-deps
  --disable-pip`.
- **Browser checks.** `tools/uicheck` installs Playwright with `npm ci` from
  its committed `package-lock.json`. The `browser-smoke` job runs
  `tools/uicheck/run.py --smoke` on a made-up library. Locally, "all
  browser checks green" means `run.py` (dev library) and `run.py
  --made-up`.
- **Node test.** `node --test tests/joplin_strip.test.mjs` (Node 22.5+);
  pytest runs it and skips it when Node or `node:sqlite` is missing.
- Actions are pinned by commit SHA (the tag in a comment); bump them by
  hand.

## Release checklist

1. `CHANGELOG.md`: rename `[Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD` (the
   tag's version) and put an empty `## [Unreleased]` above it. `release.yml`
   takes the draft's notes from that section.
2. Bump the version in `medialib/__init__.py` (`__version__`) and the
   README's status line to the same X.Y.Z.
3. **DESIGN claims touched by this change**: read the DESIGN.md sections the
   release changed and correct what is no longer true.
4. Check upstream foliate-js and zip.js once per release (for a newer
   commit or a security fix) and record the date and what you found in
   `web/vendor/foliate-js/VENDORED.md`.
5. Run `npm audit --omit=dev` on `deploy/joplin` and record the numbers in
   SECURITY.md (the accepted baseline).
6. Tests, both browser-check runs and `scripts/scan-private.sh` (tree and
   `--history`) green on the exact commit.
7. Tag that commit on `main` (`git tag -a vX.Y.Z`) and push the tag:
   `release.yml` scans again and drafts the GitHub release; publish it by
   hand. Each security fix gets a release of its own.

## Pull requests

1. Fork, create a branch, and make your change with a minimal diff.
2. Add or update tests for the behaviour you changed.
3. Open a PR against `main` describing what changed and how you tested it.
   CI must be green.
