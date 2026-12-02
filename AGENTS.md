# Working rules

For coding agents and people working on this repository. Read README.md,
CONTRIBUTING.md and the parts of DESIGN.md you touch first. Site-specific
rules (where a site deploys from, its paths, its private patterns) live in
`private/AGENTS.md`, which is git-ignored.

## Tests

```bash
( eval "$(.venv/bin/python tools/devdb.py env)"; .venv/bin/python -m pytest -q tests/ )
.venv/bin/python tools/uicheck/run.py              # browser checks on a copy of the dev database
.venv/bin/python tools/uicheck/run.py --made-up    # the same on a made-up library
node --test tests/joplin_strip.test.mjs            # the Joplin client's line strip (Node 22.5+; pytest runs it too)
```

- Run pytest in a subshell, as above: the dev cluster's environment sets
  `LD_LIBRARY_PATH`, which can break the browser that `run.py` starts in the
  same shell.
- "All browser checks green" means both `run.py` and `run.py --made-up`.
  CI runs `run.py --smoke`, a subset on made-up data.
- A fix comes with a test that fails before it and passes after.
- `shellcheck` every shell script you change.

## Code rules

- **Every write goes through `medialib.db.write_tx(conn, source, client)`.**
  The database refuses writes that don't say where the values come from and
  who writes, and never lets an automated source change a value the owner
  set.
- **A new rule is a migration** (constraint, domain or trigger) with a test
  that shows the database refusing bad data. Never edit an applied
  migration.
- **Data corrections are `medialib` commands**, not migrations and not SQL
  by hand: a dry run unless `--apply`, writing through `db.write_tx` with
  their own client name (for example `medialib undated-watches`).
- **No private data**: no host names, paths, addresses, accounts, names or
  library data in the repository. Tests use made-up data and documentation
  address ranges.

## Docs each change touches

| Change | Docs |
|---|---|
| a design decision, or a default taken | a row in `DECISIONS.md` (next free number) |
| anything a user or operator notices | a bullet in `CHANGELOG.md` under `[Unreleased]` |
| behaviour `DESIGN.md` describes | correct those claims in the same change |
| rights, limits, outbound calls, the unlock | `SECURITY.md` |
| `ops/`, `deploy/`, a new `.env` key, secret or cron line | `docs/INSTALL.md` (and `deploy/env.example`) |

Add to or correct other people's entries in the shared docs; don't reword
them.

## Git and deploys

- Parallel work goes in its own `git worktree` and branch. Never move the
  `HEAD` of a clone a site deploys from.
- A site deploys only tags on `main`, with `deploy/update.sh <tag>` (it
  takes a pre-update dump first); never a working tree, never `HEAD` by
  hand.
- Before every push: `scripts/scan-private.sh` and
  `scripts/scan-private.sh --history origin/main..HEAD`. Both must report no
  private patterns. Never print a match.
- Releases follow the checklist in CONTRIBUTING.md.
