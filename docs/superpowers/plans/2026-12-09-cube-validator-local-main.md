# Cube validator `--local-main` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let validator commands start their own Cube server from
`origin/main`'s `src/cube`, record the tree they served, and write verdicts from
that run while the tree is still `main`'s.

**Architecture:** A new module `scripts/cube_validation/local_main.py` resolves
`origin/main`'s commit and `src/cube` tree, checks the lockfile, exports the
tree with `git archive`, and runs `cubejs-server` as a context manager. The CLI
wraps every Cube-using command in that context when `--local-main` is passed.
Runs and `members.json` record `cube_source: {commit, tree}`, and
`verdicts.not_production` plus `asana_sync.shipped_from_members` accept a run
whose recorded tree equals the current `origin/main:src/cube`.

**Tech Stack:** Python 3.13 stdlib (`subprocess`, `socket`, `secrets`,
`contextlib`), git, Node `cubejs-server` 1.8.x, pytest.

**Spec:**
`docs/superpowers/specs/2026-12-09-cube-validator-local-main-design.md`

## Global Constraints

- Server settings, verbatim: `CUBEJS_DB_TYPE=bigquery`,
  `CUBEJS_DB_BQ_PROJECT_ID=teamster-332318`, `NODE_ENV=production`,
  `CUBEJS_DEV_MODE=false`, `CUBEJS_REFRESH_WORKER=false`, a per-command secret
  from `secrets.token_hex(32)`. No `CUBEJS_PG_SQL_PORT`.
- `cube_source` is written only by the `--local-main` path. Its shape is
  `{"commit": <40-hex>, "tree": <40-hex>}`.
- Refusals raise `pipeline.Refusal` (the CLI prints `refused: <why>`, exit 1).
- Stop only the process group the command started. Never `pkill`, never a port
  kill.
- `PRODUCTION_CUBE_HOST` keeps its 2 copies (`verdicts.py`, `asana_sync.py`) and
  the test holding them equal.
- Tests never start a real Cube server or reach a network: git runs against temp
  repos; the server start is a fake.
- Run tests with
  `uv run pytest tests/scripts/cube_validation/<file> tests/scripts/test_asana_sync.py -q`
  from the worktree. Never bare `uv run pytest`.

## Review Focus

- Another session's Cube already holds 4000 or 3030: this command picks free
  ports for both the API and Cube Store and leaves the other server alone (Task
  2 test `test_serve_picks_free_ports`).
- The command raises mid-run: the server's process group is still stopped (Task
  2 test `test_serve_stops_group_when_body_raises`).
- `origin/main` moves between `compare` and `sort` without touching `src/cube`:
  verdicts are still written, since the tree is the same (Task 4 test
  `test_local_run_passes_when_main_moved_but_tree_did_not`).
- The main checkout has no `src/cube/node_modules`: refuse before starting,
  naming `npm ci` (Task 1 test `test_export_refuses_without_node_modules`).
- `git fetch` fails (offline): refuse rather than compare against a stale
  `origin/main` (Task 1 test `test_main_source_refuses_when_fetch_fails`).

---

### Task 1: Resolve, check and export `main`'s Cube source

**Files:**

- Create: `scripts/cube_validation/local_main.py`
- Test: `tests/scripts/cube_validation/test_local_main.py`

**Interfaces:**

- Produces:
  - `@dataclass(frozen=True) class Source: commit: str; tree: str` with
    `to_json() -> dict` and
    `@classmethod from_json(data: dict | None) -> Source | None`.
  - `main_source(repo: Path, *, fetch: bool = True) -> Source`: runs
    `git -C repo fetch origin main` (when `fetch`), then
    `git rev-parse origin/main` and `git rev-parse origin/main:src/cube`.
  - `main_tree(repo: Path, *, fetch: bool = True) -> str`: the tree alone.
  - `main_checkout(repo: Path) -> Path`: the parent of
    `git rev-parse --path-format=absolute --git-common-dir`.
  - `check_lockfile(repo: Path) -> None`: refuses unless
    `git hash-object <main_checkout>/src/cube/package-lock.json` equals
    `git rev-parse origin/main:src/cube/package-lock.json`.
  - `export(repo: Path, source: Source, cache_root: Path) -> Path`: extracts
    `git archive <commit> src/cube` into
    `cache_root / "local-main" / source.tree` (stripping `src/cube/`), reuses it
    when it already exists, and symlinks `node_modules` to
    `<main_checkout>/src/cube/node_modules`. Returns that directory.

- [ ] **Step 1: Write the failing tests.** Fixture `repo(tmp_path)`: a bare
      `origin`, a clone with a commit holding `src/cube/cube.js`,
      `src/cube/package-lock.json` and `src/cube/model/views/v.yml`, pushed to
      `origin/main`, plus `src/cube/node_modules/.keep` (untracked) in the
      clone.

  ```python
  def test_main_source_reads_commit_and_tree(repo):
      s = local_main.main_source(repo)
      assert s.commit == _git(repo, "rev-parse", "origin/main")
      assert s.tree == _git(repo, "rev-parse", "origin/main:src/cube")

  def test_main_source_refuses_when_fetch_fails(repo):
      _git(repo, "remote", "set-url", "origin", str(repo / "missing"))
      with pytest.raises(pipeline.Refusal, match="fetch"):
          local_main.main_source(repo)

  def test_check_lockfile_refuses_a_lagging_lockfile(repo):
      (repo / "src/cube/package-lock.json").write_text('{"lockfileVersion": 0}')
      with pytest.raises(pipeline.Refusal, match="package-lock.json"):
          local_main.check_lockfile(repo)

  def test_export_writes_main_tree_and_links_node_modules(repo, tmp_path):
      s = local_main.main_source(repo)
      d = local_main.export(repo, s, tmp_path / "cache")
      assert (d / "model/views/v.yml").is_file()
      assert (d / "node_modules").resolve() == (repo / "src/cube/node_modules").resolve()

  def test_export_ignores_uncommitted_edits(repo, tmp_path):
      (repo / "src/cube/model/views/v.yml").write_text("dirty")
      d = local_main.export(repo, local_main.main_source(repo), tmp_path / "cache")
      assert (d / "model/views/v.yml").read_text() != "dirty"

  def test_export_refuses_without_node_modules(repo, tmp_path):
      shutil.rmtree(repo / "src/cube/node_modules")
      with pytest.raises(pipeline.Refusal, match="npm ci"):
          local_main.export(repo, local_main.main_source(repo), tmp_path / "cache")
  ```

- [ ] **Step 2: Run them to verify they fail.** Run:
      `uv run pytest tests/scripts/cube_validation/test_local_main.py -q`.
      Expected: FAIL, `local_main` has no attribute `main_source`.

- [ ] **Step 3: Implement the interfaces above in `local_main.py`.** Git via
      `subprocess.run([...], check=True, capture_output=True, text=True)`; a
      `CalledProcessError` on fetch becomes
      `Refusal("git fetch origin main failed: <stderr>; local-main needs a current origin/main")`.
      Extract with `git archive --format=tar <commit> src/cube` piped into
      `tarfile` (strip the `src/cube/` prefix), into a temp dir renamed into
      place, so a crash never leaves a half-written export.

- [ ] **Step 4: Run the tests to verify they pass.** Same command. Expected: 6
      passed.

- [ ] **Step 5: Commit.**
      `git add scripts/cube_validation/local_main.py tests/scripts/cube_validation/test_local_main.py`,
      message `feat(cube-validation): resolve and export main's Cube source`.

### Task 2: Run `cubejs-server` for one command

**Files:**

- Modify: `scripts/cube_validation/local_main.py`
- Test: `tests/scripts/cube_validation/test_local_main.py`

**Interfaces:**

- Consumes: `Source`, `export` (Task 1).
- Produces:
  - `@dataclass(frozen=True) class LocalCube: url: str; secret: str; source: Source`.
  - `serve(export_dir: Path, source: Source, *, popen=subprocess.Popen, timeout_s: float = 180.0, poll_s: float = 0.5) -> contextlib.AbstractContextManager[LocalCube]`.
    `url` is `http://localhost:<port>/cubejs-api/v1`.

- [ ] **Step 1: Spike, outside the tests.** From the main checkout, start the
      exported tree with the Global Constraints settings and
      `NODE_ENV=production CUBEJS_DEV_MODE=false`. Record in the commit message
      whether it reaches `is listening on <port>` with no external Cube Store,
      and which variable moves Cube Store's port off 3030. If it does not start,
      set `CUBEJS_DEV_MODE=true` and `NODE_ENV` unset in `serve`, and print
      `local-main: developer mode (login checks off): <why>` to stderr on every
      start.

- [ ] **Step 2: Write the failing tests.** A `FakePopen` records `args`, `env`,
      `cwd` and `start_new_session`, and writes lines to the log file passed as
      `stdout`.

  ```python
  def test_serve_starts_with_settings_and_yields_url(tmp_path, source):
      fake = FakePopen(lines=["🚀 Cube API server (1.8.37) is listening on {port}"])
      with local_main.serve(tmp_path, source, popen=fake) as cube:
          assert cube.url == f"http://localhost:{fake.env['PORT']}/cubejs-api/v1"
          assert fake.env["CUBEJS_API_SECRET"] == cube.secret and len(cube.secret) == 64
          assert fake.env["CUBEJS_DB_BQ_PROJECT_ID"] == "teamster-332318"
          assert fake.env["CUBEJS_REFRESH_WORKER"] == "false"
          assert "CUBEJS_PG_SQL_PORT" not in fake.env
          assert fake.start_new_session is True

  def test_serve_picks_free_ports(tmp_path, source):
      held = socket.socket(); held.bind(("127.0.0.1", 0)); held.listen()
      fake = FakePopen(lines=["is listening on {port}"])
      with local_main.serve(tmp_path, source, popen=fake):
          assert int(fake.env["PORT"]) != held.getsockname()[1]
          assert fake.env[CUBESTORE_PORT_VAR] != fake.env["PORT"]

  def test_serve_stops_group_when_body_raises(tmp_path, source, monkeypatch):
      killed = []
      monkeypatch.setattr(local_main.os, "killpg", lambda pgid, sig: killed.append(pgid))
      fake = FakePopen(lines=["is listening on {port}"])
      with pytest.raises(RuntimeError):
          with local_main.serve(tmp_path, source, popen=fake):
              raise RuntimeError
      assert killed == [fake.pid]

  def test_serve_refuses_with_log_tail_on_timeout(tmp_path, source):
      fake = FakePopen(lines=["Error: cannot connect"])
      with pytest.raises(pipeline.Refusal, match="cannot connect"):
          with local_main.serve(tmp_path, source, popen=fake, timeout_s=0.2, poll_s=0.05):
              pass

  def test_serve_refuses_when_server_exits_early(tmp_path, source):
      fake = FakePopen(lines=["boom"], returncode=1)
      with pytest.raises(pipeline.Refusal, match="exited"):
          with local_main.serve(tmp_path, source, popen=fake, timeout_s=5):
              pass
  ```

  `CUBESTORE_PORT_VAR` is the module constant naming the variable Step 1 found.

- [ ] **Step 3: Run them to verify they fail.** Run:
      `uv run pytest tests/scripts/cube_validation/test_local_main.py -q -k serve`.
      Expected: FAIL, no attribute `serve`.

- [ ] **Step 4: Implement `serve`.** Free ports from binding `("127.0.0.1", 0)`
      and closing. Command `["npx", "cubejs-server"]`, `cwd=export_dir`, env
      `os.environ` plus the settings, stdout and stderr to
      `export_dir.parent / f"{source.tree}-{port}.log"`,
      `start_new_session=True`. Poll the log for `is listening on {port}` until
      `timeout_s`; on timeout or a non-None `poll()`, refuse with the last 20
      log lines. In `finally`, `os.killpg(proc.pid, signal.SIGTERM)`, wait 10 s,
      then `SIGKILL`; ignore `ProcessLookupError`.

- [ ] **Step 5: Run the tests to verify they pass.** Same command. Expected: 5
      passed.

- [ ] **Step 6: Commit.** Files `local_main.py` and its test, message
      `feat(cube-validation): run a Cube server for one command`, with the
      spike's finding in the body.

### Task 3: Record `cube_source` on runs and `members.json`

**Files:**

- Modify: `scripts/cube_validation/report.py:102` (`RunResult`),
  `scripts/cube_validation/results.py:486-556` (`compose_run`), `:656`, `:792`
  (save and load), `scripts/cube_validation/compare.py:783-869`
  (`compare(... cube_host)`), `scripts/cube_validation/cli.py:833-860`
  (`_members`)
- Test: `tests/scripts/cube_validation/test_cli.py`,
  `tests/scripts/cube_validation/test_report.py`

**Interfaces:**

- Consumes: `Source.to_json` / `from_json` (Task 1).
- Produces: `RunResult.cube_source: dict | None = None`;
  `compare.compare(..., cube_source: dict | None = None)` and
  `results.compose_run(..., cube_source: dict | None = None)` pass it through;
  `cli._members(cube: Cube, cube_source: dict | None = None) -> int` writes it
  as `members.json["cube_source"]` when given.

- [ ] **Step 1: Write the failing tests.**

  ```python
  def test_run_json_round_trips_cube_source(tmp_path):
      src = {"commit": "a" * 40, "tree": "b" * 40}
      run = dataclasses.replace(_a_run(), cube_source=src)
      assert results.load_run(_save(run, tmp_path)).cube_source == src

  def test_run_json_without_cube_source_loads_none(tmp_path):
      assert results.load_run(_save(_a_run(), tmp_path)).cube_source is None

  def test_members_writes_cube_source_only_when_given(fakes, tmp_path):
      cli._members(fakes.cube, {"commit": "a" * 40, "tree": "b" * 40})
      assert json.loads((tmp_path / "cache/members.json").read_text())["cube_source"]["tree"] == "b" * 40
      cli._members(fakes.cube)
      assert "cube_source" not in json.loads((tmp_path / "cache/members.json").read_text())
  ```

  Use the existing save and load helpers in `results.py` and the `fakes`
  fixture; `_a_run` and `_save` follow whichever helpers `test_report.py` and
  `test_cli.py` already use for run.json.

- [ ] **Step 2: Run to verify they fail.** Run:
      `uv run pytest tests/scripts/cube_validation/test_cli.py tests/scripts/cube_validation/test_report.py -q -k cube_source`.
      Expected: FAIL, unexpected keyword `cube_source`.

- [ ] **Step 3: Add the field and thread it** through `compose_run`, the
      run.json writer at `results.py:656` and reader at `:792`
      (`data.get("cube_source")`), `compare.compare`, and `_members`.

- [ ] **Step 4: Run the new tests and the 2 files whole.** Run:
      `uv run pytest tests/scripts/cube_validation/test_cli.py tests/scripts/cube_validation/test_report.py -q`.
      Expected: all pass.

- [ ] **Step 5: Commit**, message
      `feat(cube-validation): record the Cube source a run served`.

### Task 4: Accept a local-main run in the verdict rule

**Files:**

- Modify: `scripts/cube_validation/verdicts.py:278-300` (`not_production`),
  `:379-386` (its caller in the verdicts writer),
  `scripts/cube_validation/cli.py:519-525`
- Test: `tests/scripts/cube_validation/test_verdicts.py`

**Interfaces:**

- Consumes: `RunResult.cube_source` (Task 3), `local_main.main_tree` (Task 1).
- Produces:
  `not_production(run: RunResult, own: ViewConfig, *, main_tree: Callable[[], str] | None = None) -> str`.
  The verdicts writer and `cli` pass
  `main_tree=lambda: local_main.main_tree(REPO)`, `REPO` being the repository
  that holds the validation file
  (`git -C <file's dir> rev-parse --show-toplevel`).

- [ ] **Step 1: Write the failing tests.** Production host is `cube.test` (the
      module's autouse fixture).

  ```python
  def test_local_run_with_main_tree_passes():
      run = _run(cube_host="localhost:4123", cube_source={"commit": "c" * 40, "tree": "t" * 40})
      assert verdicts.not_production(run, OWN, main_tree=lambda: "t" * 40) == ""

  def test_local_run_passes_when_main_moved_but_tree_did_not():
      run = _run(cube_host="localhost:4123", cube_source={"commit": "old" + "c" * 37, "tree": "t" * 40})
      assert verdicts.not_production(run, OWN, main_tree=lambda: "t" * 40) == ""

  def test_local_run_refuses_when_main_tree_changed():
      run = _run(cube_host="localhost:4123", cube_source={"commit": "c" * 40, "tree": "t" * 40})
      assert "src/cube changed" in verdicts.not_production(run, OWN, main_tree=lambda: "u" * 40)

  def test_local_run_without_cube_source_refuses():
      run = _run(cube_host="localhost:4000", cube_source=None)
      assert "localhost:4000" in verdicts.not_production(run, OWN, main_tree=lambda: "t" * 40)

  def test_production_run_ignores_main_tree():
      run = _run(cube_host="cube.test", cube_source=None)
      assert verdicts.not_production(run, OWN, main_tree=lambda: 1 / 0) == ""
  ```

  `_run` builds a `RunResult` with production facts and recorded `also_facts`,
  as the module's existing `not_production` tests do.

- [ ] **Step 2: Run to verify they fail.** Run:
      `uv run pytest tests/scripts/cube_validation/test_verdicts.py -q -k "local_run or ignores_main_tree"`.
      Expected: FAIL, unexpected keyword `main_tree`.

- [ ] **Step 3: Implement.** Production host: unchanged path. Else, with
      `run.cube_source` and `main_tree`: equal tree goes on to the fact check;
      unequal returns
      `"main's src/cube changed since this run; compare again with --local-main"`.
      Else the existing message. `main_tree` is called only on the local path.

- [ ] **Step 4: Run the whole file.** Run:
      `uv run pytest tests/scripts/cube_validation/test_verdicts.py -q`.
      Expected: all pass.

- [ ] **Step 5: Commit**, message
      `feat(cube-validation): write verdicts from a run of main's Cube source`.

### Task 5: The `--local-main` flag

**Files:**

- Modify: `scripts/cube_validation/cli.py` (`_parser` at 180, `_cube` at 150,
  the `members`, `compare`, `sort`, `explain`, `find-field` and `rebuild-sheet`
  branches of `_dispatch`)
- Test: `tests/scripts/cube_validation/test_cli.py`

**Interfaces:**

- Consumes: `local_main.check_lockfile`, `main_source`, `export`, `serve` (Tasks
  1-2); `cube_source` parameters (Task 3); `not_production(main_tree=)` (Task
  4).
- Produces:
  `_cube_session(args) -> AbstractContextManager[tuple[Cube, str, dict | None]]`,
  yielding the client, the host for `cube_host`, and `cube_source`. Every branch
  that called `_cube(args)` uses it.

- [ ] **Step 1: Write the failing tests.** Patch `cli.local_main.serve` to yield
      `LocalCube("http://localhost:4999/cubejs-api/v1", "s", SOURCE)`, and
      `check_lockfile`, `main_source`, `export` to no-op fakes; unset
      `CUBE_REST_URL` and `CUBE_API_SECRET`.

  ```python
  def test_compare_local_main_needs_no_cube_url_and_records_source(fakes_local, tmp_path):
      assert cli.main(["compare", str(FILE), "--local-main"]) == 0
      run = _latest_run(tmp_path)
      assert run["cube_host"] == "localhost:4999"
      assert run["cube_source"] == SOURCE.to_json()

  def test_local_main_makes_cube_with_the_servers_url_and_secret(fakes_local):
      cli.main(["members", "--local-main"])
      assert fakes_local.made == [("http://localhost:4999/cubejs-api/v1", "s", EMAIL)]

  def test_local_main_refuses_before_serving_on_lockfile(fakes_local, monkeypatch):
      monkeypatch.setattr(cli.local_main, "check_lockfile", _raise(pipeline.Refusal("package-lock.json differs")))
      assert cli.main(["members", "--local-main"]) == 1
      assert fakes_local.served == 0

  def test_every_cube_command_takes_local_main():
      for cmd in ("members", "compare", "sort", "explain", "find-field", "rebuild-sheet"):
          assert "--local-main" in _help(cmd)
  ```

- [ ] **Step 2: Run to verify they fail.** Run:
      `uv run pytest tests/scripts/cube_validation/test_cli.py -q -k local_main`.
      Expected: FAIL, unrecognized `--local-main`.

- [ ] **Step 3: Implement.** A `local_main_flag(p)` helper beside `email(p)` in
      `_parser`, added to the 6 commands. `_cube_session`: without the flag,
      yields `(_cube(args), _cube_host(), None)`. With it: `check_lockfile`,
      `main_source`, `export(repo, source, cache_root())`, then
      `with serve(...)`, yielding `make_cube(url, secret, email)`,
      `f"localhost:{port}"` and `source.to_json()`. Pass `cube_source` into
      `compare.compare` and `_members`; pass `main_tree` to `not_production`.

- [ ] **Step 4: Run the whole file.** Run:
      `uv run pytest tests/scripts/cube_validation/ -q`. Expected: all pass.

- [ ] **Step 5: Commit**, message
      `feat(cube-validation): add --local-main to the Cube commands`.

### Task 6: Same rule in `asana_sync.py`

**Files:**

- Modify: `scripts/asana_sync.py:318-350` (`shipped_from_members`)
- Test: `tests/scripts/test_asana_sync.py`

**Interfaces:**

- Produces:
  `shipped_from_members(path, *, main_tree: Callable[[], str] | None = None)`;
  `main()` passes `main_tree=lambda: _git("rev-parse", "origin/main:src/cube")`,
  after the fetch the sync already runs.

- [ ] **Step 1: Write the failing tests.**

  ```python
  def test_members_from_local_main_with_current_tree_are_read(tmp_path):
      p = _members(tmp_path, LIVE_MEMBER, host="localhost:4123", cube_source={"commit": "c" * 40, "tree": "t" * 40})
      shipped, _ = mod.shipped_from_members(p, main_tree=lambda: "t" * 40)
      assert LIVE_MEMBER in shipped

  def test_members_from_local_main_with_stale_tree_exit(tmp_path):
      p = _members(tmp_path, LIVE_MEMBER, host="localhost:4123", cube_source={"commit": "c" * 40, "tree": "t" * 40})
      with pytest.raises(SystemExit, match="src/cube changed"):
          mod.shipped_from_members(p, main_tree=lambda: "u" * 40)

  def test_members_from_hand_started_local_cube_exit(tmp_path):
      with pytest.raises(SystemExit, match="not production"):
          mod.shipped_from_members(_members(tmp_path, LIVE_MEMBER, host="localhost:4000"), main_tree=lambda: "t" * 40)
  ```

  Extend the file's `_members` helper with optional `host` and `cube_source`.

- [ ] **Step 2: Run to verify they fail.** Run:
      `uv run pytest tests/scripts/test_asana_sync.py -q -k members`. Expected:
      FAIL, unexpected keyword `main_tree`.

- [ ] **Step 3: Implement** the same branch order as Task 4. Update the
      docstring line "Exits too unless its `cube_host` is PRODUCTION_CUBE_HOST"
      to name the local-main case.

- [ ] **Step 4: Run the sync tests and the host-equality test.** Run:
      `uv run pytest tests/scripts/test_asana_sync.py tests/scripts/cube_validation/test_verdicts.py -q`.
      Expected: all pass.

- [ ] **Step 5: Commit**, message
      `feat(scripts): read members.json from a local Cube serving main`.

### Task 7: Docs and a live run

**Files:**

- Modify: `.claude/skills/cube-validation/SKILL.md` (_Running a command_),
  `docs/guides/cube-validation.md`, `scripts/CLAUDE.md` (the `cube_validation/`
  and `asana_sync.py` catalog rows)

- [ ] **Step 1: Write the docs.** Read each file with the Read tool first. Say:
      what `--local-main` does, that it needs no `CUBE_REST_URL` or
      `CUBE_API_SECRET`, that the runner still goes through the pytest secrets
      fixture for Tableau, that verdicts are written while `main`'s `src/cube`
      is unchanged, and that the Cube Cloud deploy check is not done (link
      #6701's follow-up once filed).

- [ ] **Step 2: Lint.** Run
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <the 3 files> </dev/null`
      from the worktree. Expected: no issues except prettier formatting, which
      the commit hook applies.

- [ ] **Step 3: Live run.** In `/workspaces/teamster`, a throwaway
      `tests/test_zz_cube_validation_local_main.py` runs
      `cli.main(["members", "--local-main"])` from this worktree's package with
      `CUBE_VALIDATION_EMAIL` set, via
      `uv run --project <worktree> pytest tests/test_zz_cube_validation_local_main.py -s --tb=short`.
      Expected: `N members written`, and `members.json` holds `cube_source`
      whose `tree` equals `git rev-parse origin/main:src/cube`. Then confirm no
      `cubejs-server` from this run is left (`ss -ltnp` shows nothing on its
      port). Delete the runner.

- [ ] **Step 4: Commit**, message
      `docs(cube-validation): document --local-main`.

## Revision 2026-12-09: cell queries keep Cube's row limit

Added at the analyst's request. The DDI prep found that `_cube_sql`
(`scripts/cube_validation/pipeline.py:811`) drops Cube's trailing `LIMIT 10000`
only for row queries, and `cell_query` (`pipeline.py:267`) sets no limit. A
comparison with more than 10,000 cells silently loses its lowest-ranked cells on
the Cube side; `pct_students_at_level__dki_standards_bars` has 14,691.

### Task 8: Drop Cube's row limit from cell queries

**Files:**

- Modify: `scripts/cube_validation/pipeline.py:811` (`_cube_sql`)
- Test: the test file that already covers `_cube_sql` or `cell_query` (find it
  with `grep -rn "_cube_sql\|cell_query" tests/scripts/cube_validation/`)

**Interfaces:**

- Consumes: `cube_client.drop_limit` (unchanged).
- Produces: `_cube_sql(...)` returns SQL with no trailing `LIMIT <n>` for cell
  and row queries alike.

- [ ] **Step 1: Write the failing test**
      `test_cell_sql_drops_cubes_default_limit`: a fake Cube whose `compiled`
      returns SQL ending in `LIMIT 10000`;
      `_cube_sql(cfg, cube, cell_query(...), schools)` (no `rows=True`) returns
      SQL that does not end in `LIMIT 10000`, and the row path still drops it.
- [ ] **Step 2: Run it to verify it fails.** Expected: the returned SQL ends in
      `LIMIT 10000`.
- [ ] **Step 3: Implement.** `_cube_sql` returns `drop_limit(bound)` on both
      paths; remove the `rows` branch only if nothing else reads it. A comment
      says why: Cube's default limit would drop the lowest-ranked cells.
- [ ] **Step 4: Run the package tests.**
      `uv run pytest tests/scripts/cube_validation/ -q`. Expected: all pass. A
      test that pinned the limit on cell SQL is updated, and the commit body
      names it.
- [ ] **Step 5: Commit**, message
      `fix(cube-validation): drop Cube's row limit from cell queries`.
