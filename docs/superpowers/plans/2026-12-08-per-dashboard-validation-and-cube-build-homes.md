# Per-dashboard validation files and Asana homes for Cube builds Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let several validation files share one Cube view with fully separate
state, and make a Cube dashboard build keep 1 task per piece of work in Asana,
with rows ticked only when production Cube serves their members.

**Architecture:** The validator gains `ViewConfig.key` (the file stem) and keys
every piece of saved state by it instead of `view`. `scripts/asana_sync.py`
comes in from #6472, reads rows at any depth below a dashboard task, takes
status from the nearest work item, and can read production members from
`members.json`. The status page generator (another repo) reads any depth.
`cube-builder` and `cube-validation` gain the kickoff, work-issue split, sweep
and close-out steps.

**Tech Stack:** Python 3 (validator package `scripts/cube_validation/`, pytest),
a `uv run --with requests` script, Markdown skills and docs, a stdlib-only
generator in `cristinabaldor/semantic-layer-dashboard`.

**Spec:**
`docs/superpowers/specs/2026-12-08-per-dashboard-validation-and-cube-build-homes-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-per-dashboard-validation`.
  Every `git` call uses `git -C <worktree>`; every command runs from the
  worktree with `uv run`. Never bare `python` or bare `uv run pytest`.
- Validator tests: `uv run pytest tests/scripts/cube_validation -q`. Sync tests:
  `uv run --with requests pytest tests/scripts/test_asana_sync.py -q`.
- Validation file naming rule: the dashboard's gap-catalog slug (`ddi_suite`,
  `lit_dashboard`, `college_admission_readiness_assessment_tracker`,
  `state_testing_analysis_tool`), plus `__<suffix>` when a dashboard needs more
  than one file.
- Issue titles: hub `feat(cube): build <dashboard> in Cube`; validate
  `test(cube): validate <dashboard> in Cube`; work issue
  `feat(dbt): <what> · <table>` or `feat(cube): <what> · <table>`; owner review
  `Validate <dashboard> in Cube: owner review <YYYY-MM-DD>`.
- This plan makes no live Asana or GitHub writes except opening the 2 PRs and
  closing #6472. Every Asana change lands as skill text.
- `asana_sync.py` stays manual, run by the analyst with their own `ASANA_PAT`.
  No token is stored anywhere.
- Asana and GitHub text carry field names, member names and counts only; never a
  student's or staff member's name, number or row.
- Comments and docstrings follow `.claude/rules/comments.md`: the constraint and
  the why, no measurements or history.
- Before each push:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
  from the worktree; fix lint findings, leave formatting to the commit hook.
- Commit messages end with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- An existing file whose stem equals its `view:` (every test's `v.yml`, DDI's
  file before its rename) loads and finds its existing runs, explanations and
  reviews unchanged. Test: Task 1 and Task 2.
- 2 files on one view with the same comparison ids, compared at the same moment,
  write 2 different scratch tables. Test: Task 3.
- A review across `lit_dashboard__expectations.yml` and
  `lit_dashboard__goals.yml` is named `lit_dashboard`; across 2 dashboards it
  falls back to the domain slug. Test: Task 4.
- A row directly under the hub, under a legacy `PR (dbt): …` placeholder at
  depth 1, or under a promoted synced PR at depth 1 gets the status the spec
  gives it. Test: Task 8.
- A `--members` file that is missing, unreadable or lists no view member stops
  the run before any write, as an empty `origin/main` read does. Test: Task 9.

---

## Track A: the validator

### Task 1: `ViewConfig.key`

**Files:**

- Modify: `scripts/cube_validation/config.py` (`ViewConfig` at ~272,
  `load_view_config` at ~866, its `ViewConfig(` call at ~924)
- Test: `tests/scripts/cube_validation/test_config.py`

**Interfaces:**

- Produces: `ViewConfig.key: str`, always set. `load_view_config(path)` sets it
  to `Path(path).stem`; a `ViewConfig` built without `key` gets `key == view`
  (set in `__post_init__` with `object.__setattr__`, since the class is frozen).

- [ ] **Step 1: Write the failing tests**

```python
def test_key_is_the_file_stem(tmp_path):
    path = tmp_path / "lit_dashboard.yml"
    path.write_text(MINIMAL_YML)  # an existing minimal file text in this module
    cfg = load_view_config(path)
    assert cfg.key == "lit_dashboard"
    assert cfg.view == "v"

def test_key_defaults_to_the_view_when_built_directly():
    cfg = ViewConfig(view="v", fact="f", comparisons=[])
    assert cfg.key == "v"

def test_a_file_named_for_its_view_keeps_the_view_as_key(tmp_path):
    path = tmp_path / "v.yml"
    path.write_text(MINIMAL_YML)
    assert load_view_config(path).key == "v"
```

Use whichever minimal valid YAML `test_config.py` already builds; name it in the
test, do not add a new fixture file.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/scripts/cube_validation/test_config.py -q -k key`
Expected: FAIL with `AttributeError: 'ViewConfig' object has no attribute 'key'`

- [ ] **Step 3: Add `key: str = ""` as the last field of `ViewConfig`, a
      `__post_init__` that sets it to `view` when empty, and pass
      `key=path.stem` in `load_view_config`'s constructor call.** Update the
      `load_view_config` docstring's `path` line to
      `src/cube/validation/<dashboard>.yml`.

- [ ] **Step 4: Run the whole validator suite**

Run: `uv run pytest tests/scripts/cube_validation -q` Expected: all pass

- [ ] **Step 5: Commit**

```bash
git -C <worktree> add scripts/cube_validation/config.py tests/scripts/cube_validation/test_config.py
git -C <worktree> commit -m "feat(cube-validation): name each validation file's state by its file"
```

### Task 2: run cache, formula store and checkpoints by key

**Files:**

- Modify: `scripts/cube_validation/report.py` (`run_dir` ~447, line ~501),
  `scripts/cube_validation/results.py` (`RunResult` ~550, lines ~635, ~814),
  `scripts/cube_validation/compare.py` (~717, ~725, ~758, ~861, ~944),
  `scripts/cube_validation/sort.py` (~1853, ~1965),
  `scripts/cube_validation/checkpoints.py` (`find_unfinished` ~157),
  `scripts/cube_validation/cli.py` (~458, ~610)
- Test: `tests/scripts/cube_validation/test_cli.py`,
  `tests/scripts/cube_validation/test_report.py`

**Interfaces:**

- Consumes: `ViewConfig.key` (Task 1).
- Produces: `report.run_dir(root: Path, key: str, moment: Build) -> Path`
  (parameter renamed from `view`); `RunResult.key: str` (set from `cfg.key`
  wherever `RunResult.view` is set; `view` stays for Cube and display);
  `checkpoints.find_unfinished(root, key, fact)`. Every `cache_root / cfg.view`
  and `latest.folder(cache_root / cfg.view, …)` becomes `… / cfg.key`.

- [ ] **Step 1: Write the failing test** in `test_cli.py`. Give `_file` a `name`
      parameter (default `"v"`, writing `tmp_path / f"{name}.yml"`), then:

```python
def test_two_files_on_one_view_keep_their_own_runs(fakes, tmp_path):
    a = _file(tmp_path, name="ddi_suite")
    b = _file(tmp_path, name="lit_dashboard")
    assert cli.main(["compare", str(a)]) == 0
    assert cli.main(["compare", str(b)]) == 0
    assert list((tmp_path / "cache" / "ddi_suite").glob("*/run.json"))
    assert list((tmp_path / "cache" / "lit_dashboard").glob("*/run.json"))
    assert not (tmp_path / "cache" / "v").exists()
```

Also assert, with the default `name`, that the existing `_latest_run` (which
reads `cache/v`) still finds the run: the Review Focus line for files named for
their view.

- [ ] **Step 2: Run it to verify it fails**

Run:
`uv run pytest tests/scripts/cube_validation/test_cli.py -q -k two_files_on_one_view`
Expected: FAIL: both runs land under `cache/v`

- [ ] **Step 3: Switch each listed call site from the view to the key.** Cube
      member names, `cell_query`, `member_name`, error text and the `result.md`
      title keep `view`.

- [ ] **Step 4: Run the validator suite**

Run: `uv run pytest tests/scripts/cube_validation -q` Expected: all pass

- [ ] **Step 5: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "feat(cube-validation): keep each validation file's runs in its own folder"
```

### Task 3: scratch tables by key

**Files:**

- Modify: `scripts/cube_validation/saved.py` (`table_id` ~30, `labels` ~53),
  callers `compare.py:466-468` and `explain.py:1217-1219`
- Test: `tests/scripts/cube_validation/test_saved.py`

**Interfaces:**

- Consumes: `ViewConfig.key`.
- Produces: `saved.table_id(key: str, build: Build, comparison_id: str) -> str`
  and `saved.labels(key: str, build, comparison_id, fingerprint) -> dict`, whose
  label `"view"` is replaced by `"validation_file": _label(key)`. Callers pass
  `cfg.key`. `explain.require_saved` compares against the same `labels(...)`
  output, so a table saved before this change is refused and `compare` saves it
  again.

- [ ] **Step 1: Write the failing test**

```python
def test_two_keys_on_one_moment_and_comparison_get_two_tables():
    build = <the Build fixture test_saved.py already uses>
    assert saved.table_id("ddi_suite", build, "c1") != saved.table_id("lit_dashboard", build, "c1")
    assert saved.labels("ddi_suite", build, "c1", "fp")["validation_file"] == "ddi_suite"
    assert "view" not in saved.labels("ddi_suite", build, "c1", "fp")
```

- [ ] **Step 2: Run it to verify it fails**

Run: `uv run pytest tests/scripts/cube_validation/test_saved.py -q` Expected:
FAIL on the `validation_file` label

- [ ] **Step 3: Rename the parameter, swap the label, and pass `cfg.key` from
      both callers.** Update the docstrings' `view:` argument lines.

- [ ] **Step 4: Run the validator suite**

Run: `uv run pytest tests/scripts/cube_validation -q` Expected: all pass (update
any existing `test_saved.py` / `test_cli.py` assertion that reads the old `view`
label)

- [ ] **Step 5: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "feat(cube-validation): name scratch tables for their validation file"
```

### Task 4: explanations, reviews and review dicts by key

**Files:**

- Modify: `scripts/cube_validation/explain.py` (`explanations_dir` ~105, callers
  `cli.py:531,541`, `explain.py:2247`), `scripts/cube_validation/review.py`
  (dicts ~70-138, `review_file` ~188), `scripts/cube_validation/answers.py`
  (~635-636), `scripts/cube_validation/report.py` (dict keys ~844, ~1049-1158,
  ~1424-1428, ~1516-1518)
- Test: `tests/scripts/cube_validation/test_explain.py`,
  `tests/scripts/cube_validation/test_cli.py`

**Interfaces:**

- Consumes: `ViewConfig.key`, `RunResult.key`.
- Produces: `explain.explanations_dir(view_file: Path, key: str) -> Path`
  returning `view_file.parent / "explanations" / key` (the legacy `proofs/`
  fallback keyed the same way).
  `review.review_file(view_files, configs, domain) -> Path` names the file: the
  shared prefix before `__` when every config's `key` has the same prefix, else
  `_slug(domain)`. Every dict in `review.py`, `answers.py` and `report.py` that
  pairs runs with configs keys on `key`; text shown to the owner keeps
  `run.view`.

- [ ] **Step 1: Write the failing tests**

```python
# test_explain.py
def test_explanations_live_under_the_file_key(tmp_path):
    assert explain.explanations_dir(tmp_path / "lit_dashboard.yml", "lit_dashboard") == (
        tmp_path / "explanations" / "lit_dashboard"
    )

# test_cli.py
def test_review_of_one_dashboards_two_files_is_named_for_the_dashboard(tmp_path):
    files = [tmp_path / "lit_dashboard__expectations.yml", tmp_path / "lit_dashboard__goals.yml"]
    cfgs = [ViewConfig(view="a", fact="f", comparisons=[], key="lit_dashboard__expectations"),
            ViewConfig(view="b", fact="f", comparisons=[], key="lit_dashboard__goals")]
    assert review.review_file(files, cfgs, "Assessments").name == "lit_dashboard.json"

def test_review_across_two_dashboards_falls_back_to_the_domain(tmp_path):
    files = [tmp_path / "ddi_suite.yml", tmp_path / "lit_dashboard.yml"]
    cfgs = [ViewConfig(view="v", fact="f", comparisons=[], key="ddi_suite"),
            ViewConfig(view="v", fact="f", comparisons=[], key="lit_dashboard")]
    assert review.review_file(files, cfgs, "Assessments").name == "assessments.json"
```

- [ ] **Step 2: Run them to verify they fail**

Run:
`uv run pytest tests/scripts/cube_validation -q -k "file_key or named_for_the_dashboard or falls_back_to_the_domain"`
Expected: FAIL

- [ ] **Step 3: Switch `explanations_dir`, `review_file` and every listed dict
      key to the key.** A single-file review is named `f"{key}.json"`.

- [ ] **Step 4: Run the validator suite**

Run: `uv run pytest tests/scripts/cube_validation -q` Expected: all pass

- [ ] **Step 5: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "feat(cube-validation): keep explanations and owner reviews per validation file"
```

### Task 5: 2 files on 1 view through the whole cycle

**Files:**

- Test: `tests/scripts/cube_validation/test_cli.py`
- Modify: whichever validator module the test shows still keys by view

**Interfaces:**

- Consumes: Tasks 1-4.

- [ ] **Step 1: Write the test** that runs `compare`, `sort --no-trace`,
      `explain` (on a bucket with a hand-written explanation file under
      `explanations/ddi_suite/`), and `ask-owner --domain Assessments` for
      `ddi_suite.yml` and `lit_dashboard.yml`, both `view: v`, and asserts:
  - `cache/ddi_suite/` and `cache/lit_dashboard/` each hold their own
    `run.json`, `sort.json` and `latest/` files, and `cache/v/` does not exist;
  - the explanation under `explanations/ddi_suite/` appears in `ddi_suite`'s
    sort and not in `lit_dashboard`'s;
  - `reviews/ddi_suite.json` and `reviews/lit_dashboard.json` both exist and
    differ;
  - every scratch table name in `fakes.bq` starts with one of the 2 keys.

- [ ] **Step 2: Run it**

Run: `uv run pytest tests/scripts/cube_validation/test_cli.py -q -k whole_cycle`
Expected: PASS. If it fails, the failure names the state still keyed by view:
fix that module, then rerun.

- [ ] **Step 3: Run the validator suite**

Run: `uv run pytest tests/scripts/cube_validation -q` Expected: all pass

- [ ] **Step 4: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "test(cube-validation): run 2 dashboards on 1 view through the whole cycle"
```

### Task 6: validation docs and skills

**Files:**

- Modify: `docs/guides/cube-validation.md` (lines ~32, ~94, ~100, ~190),
  `.claude/skills/cube-validation/SKILL.md` (lines ~6, ~14, ~42, ~77, ~507,
  ~762, ~773-774), `.claude/skills/cube-builder/SKILL.md` (_Build_, the
  `src/cube/validation/<view>.yml` paragraph)

- [ ] **Step 1: Replace every `<view>.yml`, `explanations/<view>/` and
      `reviews/<view>` path with `<dashboard>`**, and state the naming rule once
      in the `cube-validation` skill (Global Constraints wording), with the
      guide pointing to it.

- [ ] **Step 2: Add a "Renaming an existing validation file" step to the
      `cube-validation` skill**, run once on a branch rebased onto `main` after
      this merges: `git mv` the YAML file, `explanations/<view>/` and its
      `reviews/<view>*` files to the new key; then
      `mv ~/.cache/cube-validation/<view> ~/.cache/cube-validation/<key>`.

- [ ] **Step 3: Verify nothing still names the old path**

Run:
`rg -n 'validation/<view>|explanations/<view>|reviews/<view>' docs/guides .claude/skills`
Expected: no output

Run:
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix docs/guides/cube-validation.md .claude/skills/cube-validation/SKILL.md .claude/skills/cube-builder/SKILL.md </dev/null`
Expected: no lint issues (formatting is the hook's)

- [ ] **Step 4: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "docs(cube-validation): name validation files for their dashboard"
```

## Track B: Asana

### Task 7: fold in `asana_sync.py` from #6472

**Files:**

- Create: `scripts/asana_sync.py`, `tests/scripts/test_asana_sync.py` (from
  `origin/cristinabaldor/docs/claude-asana-dashboard-build-plans`)
- Modify: `scripts/CLAUDE.md` (add #6472's `asana_sync.py` table row)

- [ ] **Step 1: Bring the 2 files over**

```bash
git -C <worktree> checkout origin/cristinabaldor/docs/claude-asana-dashboard-build-plans -- scripts/asana_sync.py tests/scripts/test_asana_sync.py
```

Add the `asana_sync.py` row to the script table in `scripts/CLAUDE.md` with
#6472's wording. Do not bring `scripts/asana_migrate.py`.

- [ ] **Step 2: Run the sync tests**

Run: `uv run --with requests pytest tests/scripts/test_asana_sync.py -q`
Expected: all pass

- [ ] **Step 3: Commit**

```bash
git -C <worktree> add scripts/asana_sync.py tests/scripts/test_asana_sync.py scripts/CLAUDE.md
git -C <worktree> commit -m "feat(scripts): bring in the Asana sync from #6472"
```

### Task 8: rows at any depth, status from the nearest work item

**Files:**

- Modify: `scripts/asana_sync.py` (`rows_under` ~177, the fetch in `main`
  ~617-625, docstring "Rows are" list)
- Test: `tests/scripts/test_asana_sync.py`

**Interfaces:**

- Produces:
  - `HUB_OR_VALIDATE = re.compile(r"(?i)\b(build|validate) .+ in cube$")`,
    matched against the text after `#NNNN | <type>(<scope>): `.
  - `is_work_item(task) -> bool`: a synced `#NNNN |` task whose title does not
    match `HUB_OR_VALIDATE`, or a legacy `PR (dbt|Cube): …` placeholder.
  - `rows_under(dashboard, tree) -> tuple[list[tuple[row, parent | None]], list[untagged]]`,
    where `tree` maps a task gid to its subtasks at every depth below the
    dashboard (table tasks are not descended). `parent` is the row's nearest
    ancestor for which `is_work_item` is true, or `None`.
  - Rows whose `parent` is set take `want_status_pr(parent=…)`; rows with `None`
    take `want_status(...)` with their `Needs:` line. `pr_type` already reads
    `feat(dbt): …` work issue titles.
  - `main` fetches each dashboard's subtree recursively (any subtask with
    `num_subtasks`, except table tasks).

- [ ] **Step 1: Write the failing tests**

```python
def test_row_under_a_work_issue_under_the_hub_takes_the_issue_status(mod):
    hub = task("#6461 | feat(cube): build Literacy Dashboard in Cube")
    work = task("#7001 | feat(dbt): add tier · fct_x", completed=False)
    row = task("pct_tier", tags=["measure"])
    rows, _ = mod.rows_under({"gid": "D"}, {"D": [hub], hub["gid"]: [work], work["gid"]: [row]})
    assert rows == [(row, work)]
    assert mod.want_status_pr(live=False, parent=work, parent_blockers=[]) == "needs-data"

def test_row_directly_under_the_hub_has_no_work_parent(mod):
    hub = task("#6461 | feat(cube): build Literacy Dashboard in Cube")
    row = task("pct_tier", tags=["measure"], notes="Needs: cube")
    rows, _ = mod.rows_under({"gid": "D"}, {"D": [hub], hub["gid"]: [row]})
    assert rows == [(row, None)]

def test_validate_task_is_not_a_work_item_but_an_owner_review_is(mod):
    assert not mod.is_work_item(task("#6641 | test(cube): validate CARAT in Cube"))
    assert mod.is_work_item(task("#7100 | Validate CARAT in Cube: owner review 2026-12-08"))

def test_legacy_layouts_keep_their_status(mod):
    placeholder = task("PR (dbt): add tier · fct_x")
    promoted = task("#6280 | feat(cube): add bucket")
    r1, r2 = task("a", tags=["measure"]), task("b", tags=["dimension"])
    rows, _ = mod.rows_under({"gid": "D"}, {"D": [placeholder, promoted],
                                           placeholder["gid"]: [r1], promoted["gid"]: [r2]})
    assert rows == [(r1, placeholder), (r2, promoted)]
```

`task(name, tags=(), notes="", completed=False)` is a small helper building the
dict shape the existing tests use, with a unique `gid`. Existing tests that call
`rows_under(dashboard, children, grandchildren)` move to the tree form.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run --with requests pytest tests/scripts/test_asana_sync.py -q`
Expected: FAIL on the new tests

- [ ] **Step 3: Implement `HUB_OR_VALIDATE`, `is_work_item`, the tree form of
      `rows_under` and the recursive fetch.** Update the module docstring's
      "Rows are" list to the new layout and the legacy ones.

- [ ] **Step 4: Run the sync tests**

Run: `uv run --with requests pytest tests/scripts/test_asana_sync.py -q`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "feat(scripts): read build rows at any depth below a dashboard"
```

### Task 9: `--members`, the production member list

**Files:**

- Modify: `scripts/asana_sync.py` (the "shipped Cube members on main" block
  ~500-520, `main` arguments, docstring usage and step 2)
- Test: `tests/scripts/test_asana_sync.py`

**Interfaces:**

- Produces: `shipped_from_members(path: Path) -> set[str]`: reads `members.json`
  (`{"members": [{"name": "<view>.<member>", "view": true, …}]}`) and returns,
  for each entry with `view` true, both `name` and the part after its first `.`,
  the same shape the `origin/main` reader builds. `main` uses it when
  `--members <path>` is passed and prints
  `Cube members on views (production, <path>): <n>`.

- [ ] **Step 1: Write the failing tests**

```python
def test_members_file_gives_view_members_only(mod, tmp_path):
    p = tmp_path / "members.json"
    p.write_text(json.dumps({"members": [
        {"name": "scores_view.pct_tier", "view": True},
        {"name": "fct_scores.pct_tier", "view": False}]}))
    assert mod.shipped_from_members(p) == {"scores_view.pct_tier", "pct_tier"}

@pytest.mark.parametrize("text", [None, "not json", '{"members": []}'])
def test_unusable_members_file_stops_before_any_write(mod, monkeypatch, tmp_path, text):
    p = tmp_path / "members.json"
    if text is not None:
        p.write_text(text)
    with pytest.raises(SystemExit):
        mod.main(["--only", "D", "--members", str(p), "--apply"])
    # assert no write happened, as test_empty_cube_read_stops_before_any_write does
```

- [ ] **Step 2: Run them to verify they fail**

Run:
`uv run --with requests pytest tests/scripts/test_asana_sync.py -q -k members`
Expected: FAIL

- [ ] **Step 3: Implement `shipped_from_members` and the `--members` branch in
      `main`.** Without `--members`, the `origin/main` reader runs as today. A
      missing file, bad JSON or 0 view members exits with a message naming the
      file, before any Asana call that writes.

- [ ] **Step 4: Run the sync tests**

Run: `uv run --with requests pytest tests/scripts/test_asana_sync.py -q`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "feat(scripts): tick rows from production Cube's member list"
```

### Task 10: the status page generator reads any depth (other repo)

**Files (in `cristinabaldor/semantic-layer-dashboard`):**

- Modify: `generate_dashboard.py` (`fetch_project`, `linked_rows`, module
  docstring "What it reads")
- Test: `tests/test_generate_dashboard.py`

**Interfaces:**

- Produces: `fetch_project` attaches `subtasks` recursively below every
  dashboard task (table tasks keep today's depth). `linked_rows` counts every
  `measure`- or `dimension`-tagged task at any depth below a dashboard (outside
  table tasks) for that dashboard and for each dashboard its `Used by:` links,
  once each. Status still comes from tags.

- [ ] **Step 1: Clone and branch**

```bash
git clone https://github.com/cristinabaldor/semantic-layer-dashboard ~/src/semantic-layer-dashboard
git -C ~/src/semantic-layer-dashboard checkout -b cristinabaldor/feat/claude-rows-at-any-depth
```

- [ ] **Step 2: Write the failing test**

```python
def test_rows_three_levels_below_a_dashboard_count():
    row = {"gid": "R", "name": "pct_tier", "tags": [{"name": "measure"}], "notes": "", "subtasks": []}
    work = {"gid": "W", "name": "#7001 | feat(dbt): add tier · fct_x", "tags": [], "subtasks": [row]}
    hub = {"gid": "H", "name": "#6461 | feat(cube): build Literacy Dashboard in Cube", "tags": [], "subtasks": [work]}
    dash = {"gid": "D", "name": "Literacy Dashboard", "tags": [{"name": "dashboard"}],
            "section": "1 · Assessments", "notes": "x", "subtasks": [hub]}
    assert [m["gid"] for m in gd.linked_rows([dash])["D"]["measures"]] == ["R"]
```

- [ ] **Step 3: Run it to verify it fails**

Run (from `~/src/semantic-layer-dashboard`):
`uv run --with pytest python -m pytest tests -q` Expected: FAIL: `KeyError: 'D'`
or an empty list

- [ ] **Step 4: Implement the recursive fetch and the any-depth row walk.**

- [ ] **Step 5: Run the tests**

Run: `uv run --with pytest python -m pytest tests -q` Expected: all pass

- [ ] **Step 6: Commit, push and open the PR** with
      `mcp__github__create_pull_request` (owner `cristinabaldor`, repo
      `semantic-layer-dashboard`, base `main`). The body says it must merge
      before teamster#6648 merges, and refs `TEAMSchools/teamster#6648`.

### Task 11: `cube-builder`: kickoff, work issues, sweep, close-out

**Files:**

- Modify: `.claude/skills/cube-builder/SKILL.md`

The spec's _Track B: who puts each task there_ is the content; this task puts it
in the skill. Do not bring #6472's version of this file: it carries the
placeholder layout.

- [ ] **Step 1: Update the description and _Rules_.** The trigger adds "recreate
      <dashboard> in Cube". The Asana rule becomes: Asana mirrors the approved
      plan (hub, validate and work issue tasks under the dashboard, rows under
      work issues); each change is shown in the hub draft first and made after
      approval; never create `PR (dbt|Cube): …` or "Confirm" tasks.

- [ ] **Step 2: Add _Kickoff_ before _Inventory_**: find the dashboard task;
      reuse or draft the hub and validate issues (titles from Global
      Constraints); open after approval; wait for the synced tasks and make the
      dashboard task their parent.

- [ ] **Step 3: Rewrite _Inventory_ step 6** to read the rows under the
      dashboard's tree (work issues, hub, `Already in Cube`, deferred rows),
      falling back to table tasks and blocked-by builds for a dashboard not laid
      out yet.

- [ ] **Step 4: Add the work-issue split to _Plan_** (spec's 4 steps: group by
      PR type and table, owner and due date, open as sub-issues with
      `Refs #<hub>`, then set Asana assignee, due date, blocked-by and rows),
      including the shared-build rule and the move-not-copy rule for rows.

- [ ] **Step 5: Add _Sweep_** (start of each session, end of each step; the Type
      field decides PR vs issue; a parented task is never moved; ask for
      `asana_sync.py --only <gid> --apply` after rows change) and _Close-out_
      (`members`, then
      `asana_sync.py --only <gid> --members ~/.cache/cube-validation/members.json --apply`,
      complete work issue tasks whose rows are all done, list rows not live,
      report ready for _Finish_). _Build_ PRs say `Closes #<work issue>`.

- [ ] **Step 6: Update _Finish_**: the validate issue already exists; run the
      `cube-validation` runbook against it.

- [ ] **Step 7: Verify**

Run: `rg -n 'PR \(dbt\|Cube\)|Confirm' .claude/skills/cube-builder/SKILL.md`
Expected: only the "never create" rule

Run:
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .claude/skills/cube-builder/SKILL.md </dev/null`
Expected: no lint issues

- [ ] **Step 8: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "feat(skills): open hub, validate and work issues when a Cube build starts"
```

### Task 12: `cube-validation`, the Asana conventions file

**Files:**

- Modify: `.claude/skills/cube-validation/SKILL.md` (the `ask-owner` posting
  step ~749-816), `.claude/context/claude_ai_Asana.md`

- [ ] **Step 1: `cube-validation`**: the owner review is posted as a new issue,
      a sub-issue of the validate issue, titled per Global Constraints, with
      `Refs #<validate>`; run the cube-builder _Sweep_ for the validate task at
      the start and end of each wave.

- [ ] **Step 2: `claude_ai_Asana.md`**: replace "PR tasks are subtasks of their
      issue task (parent resolved via `Closes/Fixes/Refs #N`)" with: the sync
      creates every `#NNNN |` task top-level in TEAMster and never sets a
      parent; a task moved by hand keeps its parent; Cube build tasks are placed
      by cube-builder's _Sweep_ (point there, do not restate it).

- [ ] **Step 3: Verify**

Run: `rg -n -i 'parent resolved via' .claude docs/guides` Expected: no output

Run:
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .claude/skills/cube-validation/SKILL.md .claude/context/claude_ai_Asana.md </dev/null`
Expected: no lint issues

- [ ] **Step 4: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "docs(skills): post owner reviews under the validate issue"
```

### Task 13: open the PR, close #6472

- [ ] **Step 1: Push** `git -C <worktree> push`.
- [ ] **Step 2: Open the PR** with `mcp__github__create_pull_request` from
      `.github/pull_request_template.md`. The body says Literacy, DDI and CARAT
      rename their files on rebase, the generator PR (Task 10) merges first, and
      `Refs #6648` (the branch is linked, so merging closes #6648).
- [ ] **Step 3: Close #6472** as `not_planned` with a comment: replaced by the
      new PR; `asana_sync.py` moved there; the placeholder layout is dropped.
- [ ] **Step 4: Check** the returned PR title and body match what was sent.
