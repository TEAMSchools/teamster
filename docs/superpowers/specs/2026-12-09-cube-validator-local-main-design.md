# Cube validator: verdicts from a local Cube serving main

Refs #6701.

## Why

The validator writes verdicts only from runs against production Cube Cloud
(`verdicts.not_production`, and `asana_sync.py --members` for `members.json`).
The check exists so a verdict never vouches for a model that isn't merged, and
it uses Cube Cloud's host as its proof. Cube Cloud's API is on hold after a
security incident, so no validation (DDI, Literacy, STAT) can write verdicts.

What the check needs to prove is that the queried model is `main`'s. The
validator can prove that itself if it starts the server from `main`'s code and
records what it served.

## Goals

- A validator command run with `--local-main` starts its own Cube server from
  `origin/main`'s `src/cube`, uses it, and stops it.
- Its run records which code it served. Verdicts are written from that run when
  the recorded code is still `main`'s.
- BigQuery spend stays priced and capped exactly as today.

## Non-goals

- Checking that Cube Cloud deployed the validated commit. That needs Cloud's
  API: a follow-up issue, filed when the keys return, compares Cloud's and the
  local server's compiled SQL fingerprints for each comparison.
- Making local the default. Cube Cloud stays the default route.
- Testing row-level security or emulation. The validator signs as one
  network-grant email, as today.

## Anti-goals

- A verdict from a model that is not on `main`: a hand-started server, a dirty
  tree, or a branch.
- Any BigQuery query the dry-run pricing does not see.
- Stopping another session's Cube server. The command stops only the process it
  started.

## Approaches

- **A. Each command starts and stops its own server (picked).** The validator
  always knows what it queried, and nothing outlives the command. Cost: each
  command pays server start and first-query compile, about a minute.
- **B. A `serve-main` command starts a shared server and writes a manifest.**
  One start per session, but a dead server, a leftover manifest or a reused port
  can break the proof between commands.
- **C. Cube hashes its own model and publishes it through `/meta`.** Would also
  give Cloud the check later, but adds to the production model, and Cube may not
  let model code read files at compile time. Too risky for a stopgap.

## Design

### The flag

`--local-main` on every command that builds a Cube client: `members`, `compare`,
`sort`, `explain`, `find-field`, `rebuild-sheet`. With it, the command needs
neither `CUBE_REST_URL` nor `CUBE_API_SECRET`. Without it, nothing changes.

### Starting the server

1. `git fetch origin main`, then read `commit = origin/main` and
   `tree = origin/main:src/cube` (`git rev-parse`).
2. Refuse unless the main checkout's `src/cube/package-lock.json` matches
   `origin/main`'s blob: the export borrows that checkout's `node_modules`, so a
   lagging lockfile would run another Cube version.
3. Export `origin/main`'s `src/cube` with `git archive` into the validator's
   cache, keyed by `tree`, and symlink `node_modules` to the main checkout's.
4. Start `npx cubejs-server` in the export on a free port, with:
   `CUBEJS_DB_TYPE=bigquery`, `CUBEJS_DB_BQ_PROJECT_ID=teamster-332318`, a
   secret made in-process for this command, login checks on
   (`NODE_ENV=production`, `CUBEJS_DEV_MODE=false`), and
   `CUBEJS_REFRESH_WORKER=false`. BigQuery auth is the machine's Application
   Default Credentials. No SQL API port.
5. Wait for the listening line in its log (with a timeout that refuses and
   prints the log's tail), point the Cube client at it, and stop the process on
   exit, success or not.

### Recording what it served

The run (`run.json`) and `members.json` record `cube_source: {commit, tree}`
beside `cube_host`. Only the `--local-main` path writes `cube_source`. A run
against a hand-started local server has none.

### The verdict rule

`not_production` accepts a run when either:

- `cube_host` is `PRODUCTION_CUBE_HOST`, as today, or
- `cube_source` is present and its `tree` equals `origin/main:src/cube` at the
  time of writing, after a fetch.

Otherwise it refuses, naming the reason: no recorded source, or `main`'s
`src/cube` changed since the run (compare again with `--local-main`). The fact
check (`from_production`) is unchanged.

`asana_sync.py --members` applies the same rule to `members.json`. Both copies
of `PRODUCTION_CUBE_HOST` stay, and the test that holds them equal stays.

### Spend

Unchanged. Comparisons compile through `/sql`, which runs nothing in BigQuery.
The validator dry-runs every query and every `priced_load` before running it,
and refuses a comparison Cube would answer from a pre-aggregation before
anything loads, so the local server never builds a rollup.

## Left to the builder

- Port choice, timeouts, export cleanup and the cache layout.
- Whether login-checks-on starts cleanly locally with no external Cube Store.
  Spike this first. If it doesn't, fall back to developer mode and say so in the
  run's output.
- Docs: the `cube-validation` skill's _Running a command_ and
  `docs/guides/cube-validation.md`.

## Done when

- `compare --local-main`, then `sort --local-main`, writes verdicts for a
  validation file.
- A run against a hand-started local server, or one whose recorded tree no
  longer matches `main`, is refused with its reason.
- A lockfile mismatch refuses before any server starts.
- Tests cover the 3 refusals and the accepted case. The server start is mocked.

## Revision 2026-12-09: final review

The whole-branch review changed the design in these places:

- Step 2 also refuses when the main checkout's `node_modules` was not installed
  from that lockfile: npm's `node_modules/.package-lock.json` must pin the same
  version of `@cubejs-backend/server` and every other direct dependency.
- Step 3 exports into a new folder for every command and deletes it when the
  command ends. A folder reused by `tree` could be edited between commands and
  then served under `main`'s tree.
- Step 4 execs the export's `node_modules/.bin/cubejs-server` instead of
  `npx cubejs-server`, so nothing comes from the registry. The server inherits
  no `CUBEJS_*`, `CUBESTORE_*` or `PORT` setting from the validator. It runs in
  its own session with a parent-death signal on Linux, and SIGTERM or SIGHUP to
  the validator stops it.
- `compare --local-main` with nothing to compare composes `run.json` again when
  the tree it served differs from the run's, so a run of an older tree of `main`
  does not refuse its verdicts for good.
- `sort` of a run with `cube_source` writes verdicts only when its own session
  served the same tree, since it queries Cube again. `decide`, `reapply` and
  `record-answers` query no Cube and keep the rule above.

## Revision 2026-12-09: PR review

- `tree` is no longer the tree id of `origin/main:src/cube`. It is the sha1 of
  the mode, blob id and path of every file under `src/cube` the server may read,
  sorted, from `git ls-tree -r <commit> src/cube`. Files are left out by
  exclusion: `validation/`, `mcp/`, and `*.test.js`, `*.live.js` and `*.md`
  outside `model/`, so a new file anywhere else is covered at once. Cube
  compiles only the `.js`, `.yml`, `.yaml`, `.jinja` and `.py` files in
  `model/`, at any depth; every file there counts anyway, failing closed.
  Merging a validation file no longer makes every other local run and
  `members.json` stale. The key stays `tree`; `--local-main`, the verdict check
  and `asana_sync.py --members` read the same fingerprint. The export still
  copies the whole of `src/cube`.
- Main's fingerprint is fetched at most once per command and never reused across
  commands; a `--local-main` command takes it from its own session's fetch. A
  verdict write after Cube queries (`sort`) fetches it again just before, since
  main's served files may move during a long sort.
- `sort --local-main` of a local run checks the run's tree against main's right
  after the fetch, before the export and the server.
- A kept formula check records the Cube it ran on (`computed_on`). For a run of
  the production marts, a sort keeps checks and rewrites `run.json`, and a
  compose files a kept check, only when that Cube may vouch for the run:
  production Cube or a `--local-main` server, of the run's own tree for a
  `--local-main` run. A check that records no Cube files nothing, and a sort
  composes the run again when it files a cell no standing check files.
- That rule takes any recorded tree, since keeping and composing have no main
  tree at hand. The verdict write applies the stricter one it shares with the
  sort check: each comparison whose cells `run.json` files on a formula check's
  word needs a kept check computed on production Cube or on main's current
  fingerprint, else verdicts are left as they are.
- So that one sort clears that refusal, a sort that may keep drops each kept
  check of production facts computed neither on production Cube nor on the tree
  the sort serves, composes the run again without its cells, and runs the check
  again on its own Cube. `sort --comparison` drops only its own comparisons'
  checks, since it runs no other. Each refusal names the command that clears it:
  `compare`, then sort, when a stopped compare left the run not composed from
  its latest results.
