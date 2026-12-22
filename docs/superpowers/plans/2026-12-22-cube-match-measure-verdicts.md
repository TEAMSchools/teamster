# cube-match measure verdicts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give each Cube measure a `pass` / `fail` / `blocked` / `in_progress`
verdict from cube-match, stored in its Cube YAML `meta.validation`, reset by CI
when its SQL or mart changes.

**Architecture:** The run records per-sheet facts it already computes; a new
`verdicts.py` turns them into sheet and measure verdicts; a new `model_meta.py`
fingerprints measures offline through `src/cube/compile-sql.js` and reads and
writes the `validation` block; `cli.py` writes result entries and YAML verdicts
after a production run and adds `reset`; a schema test fails on stale verdicts;
`asana_sync.py` reads the YAML.

**Tech Stack:** Python 3 (`uv run`), PyYAML, ruamel.yaml, Node (Cube
`@cubejs-backend/server-core`), pytest.

**Spec:**
`docs/superpowers/specs/2026-12-22-cube-match-measure-verdicts-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-cube-match-member-verdicts`.
  Every `git` call is `git -C <worktree>`; every command runs with `uv run` from
  the worktree. IDE Pyright errors on worktree files are expected noise.
- Tests: `uv run pytest <touched test files>` only, never bare `uv run pytest`.
- States, exactly: `pass`, `fail`, `blocked`, `in_progress`. Severity order for
  combining: `fail` > `in_progress` > `blocked` > `pass`.
- Only `target == "production"` with production's `cube_host` writes verdicts.
- No student values, cell keys or names in result files, YAML, commits or
  GitHub. Counts under 10 stay masked (`report.mask`).
- `meta.validation` keys, exactly: `state`, `checked_on`, `dashboards`,
  `sql_fingerprints`, `mart_fingerprint`.
- The YAML writer changes nothing outside the `validation` block.
- Never commit `/workspaces/teamster/tests/test_zz_cube_match_*.py`.
- Stage named files only (`git add <path>`), never `-A`.

## Review Focus

- A measure on a view override (`- name: <member>` with `meta:`) must carry the
  same `validation` block there, or `/v1/meta` serves the view without it. Test
  in Task 4.
- A `--sheet` run must not erase earlier sheet entries in the result file. Test
  in Task 5.
- A cube whose `sql:` is `SELECT * FROM kipptaf_marts.<t> WHERE ...` (the
  bounded-range exception) must still resolve its mart file. Test in Task 4.
- A measure exposed through a `prefix: true` join resolves to the right cube
  measure (`<prefix>_<member>`). Test in Task 4.
- A run whose checkout differs from `origin/main` in the model or mart files
  writes no verdict and says why. Test in Task 5.

---

### Task 1: The run records per-sheet facts

**Files:**

- Modify: `scripts/cube_match/run.py` (`RunResult`, `_Ctx.explain`, `_combos`,
  `_drill_matching`)
- Test: `tests/scripts/cube_match/test_run.py`

**Interfaces:**

- Produces on `RunResult`:
  - `combos_differing_by_sheet: dict[str, int]`: unexplained differing
    combinations per sheet.
  - `matching_hidden_by_sheet: dict[str, int]`: step 6 hidden cells per sheet.
  - `rule_hits: dict[str, set[str]]`: per sheet, the ids of rules that covered
    at least 1 differing student in any step (default, filter, combination).

- [ ] **Step 1: Write failing tests** in `test_run.py`, reusing `_dashboard`,
      `_sheet`, `_sc_rule`, `FakeWarehouse`:
  - `test_rule_hits_name_the_rule_that_covered_a_sheet`: the run from
    `test_rule_explains_a_difference_and_reports_its_size` has
    `r.rule_hits == {"BAN 1": {"sc"}}`.
  - `test_a_clean_run_records_no_hits_or_hidden_cells`: the run from
    `test_a_clean_dashboard_is_validated` has `r.rule_hits == {}`,
    `r.combos_differing_by_sheet.get("BAN 1", 0) == 0`,
    `r.matching_hidden_by_sheet.get("BAN 1", 0) == 0`.
  - `test_differing_combinations_are_counted_per_sheet`: with a fake that makes
    every combination differ unexplained,
    `r.combos_differing_by_sheet["BAN 1"] == r.combos_differing`.
- [ ] **Step 2:** `uv run pytest tests/scripts/cube_match/test_run.py -q`.
      Expected: the 3 new tests fail on missing attributes.
- [ ] **Step 3:** Add the 3 fields (default empty dicts). Record `rule_hits` in
      `_Ctx.explain` for every call, sized or not, from `results` with
      `students > 0`, under the lock. Increment the per-sheet counters where
      `_combos` adds to `combos_differing` and `_drill_matching` adds to
      `matching_hidden`.
- [ ] **Step 4:** Rerun the file. Expected: all pass.
- [ ] **Step 5:** Commit
      `feat(cube-match): record per-sheet combinations, rule hits and hidden cells`.

### Task 2: No default tracking, and Missing in Cube

**Files:**

- Modify: `scripts/cube_match/run.py` (drop the `filter_drift` call and the
  `published_filters` parameter; rename `cube_gaps` to `missing_in_cube`),
  `scripts/cube_match/freshness.py` (delete `filter_drift`),
  `scripts/cube_match/compare.py` (`effective_values`),
  `scripts/cube_match/dashfile.py` (`FilterMap`),
  `scripts/cube_match/report.py`, `scripts/cube_match/cli.py` (stop reading
  published filters for `check`)
- Test: `tests/scripts/cube_match/test_run.py`, `test_freshness.py`,
  `test_compare.py`, `test_dashfile.py`

**Interfaces:**

- Produces:
  - `FilterMap.missing_in_cube: str | None = None`: `"not_needed"` or None;
    `FilterMap.reason: str = ""`. `dashfile` refuses `not_needed` with no reason
    and `not_needed` on a filter that has a `member`.
  - `RunResult.missing_in_cube: dict[str, list[str]]`: per sheet, captions with
    no Cube member and not `not_needed`.
  - `compare.effective_values(sheet, overrides=None, testing=None, year_filter="Academic Year", today: date | None = None)`:
    when the `year_filter` filter has a member and no `values`, it starts at the
    current academic year: `today.year if today.month >= 7 else today.year - 1`.
  - `compare.current_academic_year(today: date) -> int`.

- [ ] **Step 1: Write failing tests:**
  - `test_year_filter_with_no_values_starts_at_the_current_year`: on 2026-12-22
    the year is 2026; on 2027-06-30 it is 2026; on 2027-07-01 it is 2027.
  - `test_a_filter_with_no_values_starts_at_every_value`: no key for it in
    `effective_values`.
  - `test_missing_in_cube_lists_filters_with_no_member`; a `not_needed` filter
    is left out.
  - `test_not_needed_needs_a_reason` (dashfile raises).
  - `test_report_says_missing_in_cube`: the rendered report holds
    `Missing in Cube: Has IEP` and not `Cube can't filter by`.
  - Delete the `filter_drift` tests in `test_freshness.py` and any `test_run.py`
    test that expects a drift `not_checked` entry.
- [ ] **Step 2:** Run the 4 test files. Expected: new tests fail.
- [ ] **Step 3:** Implement. `result_json` writes `missing_in_cube` in place of
      `cube_gaps`; the Asana and docs text in `publish.py` follows the rename.
- [ ] **Step 4:** `uv run pytest tests/scripts/cube_match -q`. Expected: all
      pass.
- [ ] **Step 5:** Commit
      `feat(cube-match): drop default tracking; name Missing in Cube filters`.

### Task 3: Sheet and measure verdicts

**Files:**

- Create: `scripts/cube_match/verdicts.py`
- Test: `tests/scripts/cube_match/test_verdicts.py`

**Interfaces:**

- Consumes: `RunResult` (Task 1 fields plus `not_checked`, `to_reconfirm`,
  `no_formulas`, `default`, `filters`, `served`, `unexplained`, `rules`,
  `steps_reached`), `Dashboard`, `Sheet`, `report._rows_ok`.
- Produces:

```python
STATES = ("fail", "in_progress", "blocked", "pass")  # worst first

@dataclass(frozen=True)
class SheetVerdict:
    sheet: str
    state: str            # "pass" | "fail" | "blocked"
    reasons: tuple[str, ...]

def sheet_verdicts(d: Dashboard, r: RunResult) -> dict[str, SheetVerdict]
def measures_of(sheet: Sheet) -> list[str]           # sheet.cube_query["measures"]
def combine(states: Iterable[str | None]) -> str     # None = no current entry
def measure_states(d: Dashboard, current: dict[str, str]) -> dict[str, str]
    # current: sheet name -> its current entry's state; covers every
    # unskipped sheet; a sheet missing from `current` reads in_progress
```

Reason codes, exactly. Blocked: `not_checked`, `workbook_date_unread`,
`formula_stale`, `formula_draft`, `no_formulas`, `rule_out_of_range`,
`owner_question`, `run_stopped_early`. Fail: `default_cells`, `filter_values`,
`combinations`, `served`, `empty_side`, `hidden_at_student_level`,
`fix_pending`.

Rules from the spec, _Sheet verdict_: `fail` beats `blocked`; a `not_checked`
entry whose `where` is the sheet name blocks that sheet;
`("formulas", "Tableau error: workbook date not read")` blocks every sheet with
`workbook_date_unread`; other `("sheets", ...)` and `("formulas", ...)` entries
block nothing; `formula_draft` when any of the sheet's formulas has
`confirmed_on == "draft"`; `formula_stale` when one is in `r.to_reconfirm`;
`run_stopped_early` when `r.steps_reached < 4`; a rule in `r.rule_hits[sheet]`
of kind `cube_fix` or `source_fix` gives `fix_pending`, of kind `owner_question`
gives `owner_question`, and one with `in_range` false in `r.rules` gives
`rule_out_of_range`.

- [ ] **Step 1: Write failing tests** in `test_verdicts.py` (build `RunResult`
      and `Dashboard` directly; import `run`, `dashfile`, `verdicts` from
      `cube_match`):
  - `test_a_clean_sheet_passes`: state `pass`, reasons `()`.
  - `test_a_draft_formula_blocks`: reasons contain `formula_draft`.
  - `test_unread_workbook_date_blocks_every_sheet`.
  - `test_a_partial_run_note_blocks_nothing`:
    `not_checked=[("sheets", "partial run: ...")]` leaves a clean sheet `pass`.
  - `test_a_cube_fix_rule_hit_fails_the_sheet`: `fix_pending`, state `fail`.
  - `test_a_deliberate_rule_hit_still_passes`.
  - `test_fail_beats_blocked`: draft formula plus unexplained cells is `fail`.
  - `test_hidden_student_differences_fail`.
  - `test_combine_orders_states`: `combine(["pass", "blocked"]) == "blocked"`,
    `combine(["pass", None]) == "in_progress"`,
    `combine(["blocked", "fail"]) == "fail"`, `combine([]) == "in_progress"`.
  - `test_a_measure_waits_for_every_sheet_showing_it`: 2 sheets show `v.m`,
    `current` has only 1 (`pass`); `measure_states` gives `in_progress`.
  - `test_a_skipped_sheet_never_holds_a_measure`.
- [ ] **Step 2:** `uv run pytest tests/scripts/cube_match/test_verdicts.py -q`.
      Expected: fail, module missing.
- [ ] **Step 3:** Implement the module. `report.validated()` stays unchanged.
- [ ] **Step 4:** Rerun. Expected: all pass.
- [ ] **Step 5:** Commit `feat(cube-match): sheet and measure verdicts`.

### Task 4: Fingerprints and the `validation` block

**Files:**

- Modify: `src/cube/compile-sql.js` (accept `{"queries": [...]}` and print
  `{"sqls": [...]}`, 1 compile for all; the single-`query` form stays)
- Create: `scripts/cube_match/model_meta.py`
- Test: `tests/scripts/cube_match/test_model_meta.py`, fixture model under
  `tests/scripts/cube_match/fixtures/model_meta/` (1 cube, 1 view with a
  `prefix: true` join and a measure override, 1 mart `.sql`)

**Interfaces:**

```python
FIXED_CONTEXT = {"groups": ["student"], "allowed_student_abbreviations": ["FINGERPRINT"]}

@dataclass(frozen=True)
class Located:
    view_member: str      # "<view>.<exposed>"
    cube: str
    measure: str
    cube_file: Path
    view_file: Path
    has_override: bool
    mart_file: Path | None

def locate(view_member: str, model_dir: Path, marts_dir: Path) -> Located
def sql_fingerprints(view_members: list[str], cube_dir: Path) -> dict[str, str]
    # sha256 of whitespace-normalized SQL, first 16 hex; 1 node call
def mart_fingerprint(path: Path) -> str          # `git hash-object <path>`
def read_validation(loc: Located) -> dict | None
def write_validation(loc: Located, block: dict | None) -> None
    # writes the cube measure's meta.validation, and the view override's
    # when has_override; None removes it
def stale(model_dir: Path, marts_dir: Path, cube_dir: Path) -> list[tuple[Located, str]]
    # every measure whose state is pass, fail or blocked and whose stored
    # fingerprint differs; the str says "sql" or "mart"
def differs_from_main(paths: list[Path], repo: Path) -> list[Path]
    # `git diff --quiet origin/main -- <path>` per path
```

Resolve view members with the same rule as `_view_member_to_qualified_name` in
`tests/cube/test_cube_schema.py` (`prefix: true` → `<last join segment>_<m>`).
Resolve the mart with the `kipptaf_marts\.(\w+)` pattern on the cube's
`sql_table` or `sql`, then the file `<table>.sql` under `marts_dir`. Write with
ruamel round trip using `scripts/sync_cube_descriptions.py`'s settings
(`preserve_quotes`, `width=80`, `indent(mapping=2, sequence=4, offset=2)`).

- [ ] **Step 1: Write failing tests:**
  - `test_locate_resolves_a_prefixed_join_member`.
  - `test_locate_finds_the_mart_behind_a_bounded_sql_cube`.
  - `test_write_then_read_round_trips_the_block`.
  - `test_write_touches_nothing_outside_the_block`: the fixture file's diff
    after a write is only the added lines; for each of
    `src/cube/model/cubes/student_assessments/*.yml`, a ruamel load and dump
    with no change gives identical bytes.
  - `test_write_copies_the_block_into_a_view_override`.
  - `test_write_none_removes_the_block`.
  - `test_stale_names_a_changed_mart` (store a wrong `mart_fingerprint`).
  - `test_sql_fingerprints_compile_offline`: skip unless
    `src/cube/node_modules/@cubejs-backend` exists; 2 real Literacy members give
    2 distinct 16-character values, stable across 2 calls.
- [ ] **Step 2:**
      `uv run pytest tests/scripts/cube_match/test_model_meta.py -q`. Expected:
      fail, module missing.
- [ ] **Step 3:** Implement `compile-sql.js` batch mode, then the module.
- [ ] **Step 4:** Rerun with `npm ci --prefix src/cube` done once. Expected: all
      pass, none skipped. Also run
      `uv run pytest tests/cube/test_cube_dry_run.py -k compile_sql_reaches_rows`
      to show the single-query form still works.
- [ ] **Step 5:** Commit
      `feat(cube-match): fingerprint measures and write their validation block`.

### Task 5: Results merge, verdict writing and `reset`

**Files:**

- Modify: `scripts/cube_match/report.py` (`result_json` gains `entries`),
  `scripts/cube_match/cli.py` (`_check`, new `_reset`)
- Create: `scripts/cube_match/results.py`
- Test: `tests/scripts/cube_match/test_results.py`,
  `tests/scripts/cube_match/test_publish_cli.py`

**Interfaces:**

```python
def entries(d: Dashboard, r: RunResult, verdicts: dict[str, SheetVerdict],
            fingerprints: dict[str, str], mart_fps: dict[str, str],
            today: str) -> dict[str, dict]
    # per checked sheet: {"checked_on", "state", "reasons", "measures",
    #  "sliced_by", "missing_in_cube", "fingerprints": {member: fp},
    #  "mart_fingerprints": {member: fp}}
def merge(old: dict | None, new_entries: dict[str, dict], run_json: dict) -> dict
    # old["entries"] kept for sheets this run did not check
def current_states(result: dict, fingerprints: dict[str, str],
                   mart_fps: dict[str, str]) -> dict[str, str]
    # sheet -> state, only for entries whose stored fingerprints all match
def apply_to_model(d: Dashboard, states: dict[str, str], dashboard_key: str,
                   today: str, model_dir: Path, marts_dir: Path,
                   cube_dir: Path) -> list[tuple[str, str, str]]
    # writes each measure's dashboards[dashboard_key] and recomputes state;
    # returns (view_member, old state or "", new state)
```

`sliced_by` is the sheet's cube query dimensions plus every filter with a Cube
member; `missing_in_cube` is the run's list for the sheet. `_check` with
`target == "production"`: refuse to write verdicts (print the paths) when
`differs_from_main` returns any model or mart path; else write the merged result
file (partial runs too; the file's `validated` stays false after a partial run)
and the YAML verdicts, and print each measure whose state changed. `reset`: for
each `stale()` measure set `state: in_progress`, keep `dashboards` and
`checked_on`, print the list; exit 0.

- [ ] **Step 1: Write failing tests:**
  - `test_merge_keeps_entries_for_sheets_not_checked`.
  - `test_an_entry_under_an_old_fingerprint_is_not_current`.
  - `test_entries_hold_no_cell_keys_or_students` (mirror
    `test_result_json_holds_no_cell_keys`).
  - `test_a_partial_production_check_writes_the_result_file` (fake Tableau,
    Cube, warehouse as in `test_publish_cli.py`; model writes go to a temp copy
    of the fixture model).
  - `test_check_refuses_verdicts_when_the_model_differs_from_main`.
  - `test_reset_marks_stale_measures_in_progress`.
- [ ] **Step 2:** Run both test files. Expected: new tests fail.
- [ ] **Step 3:** Implement `results.py`, then wire `cli.py`.
- [ ] **Step 4:** Run `uv run pytest tests/scripts/cube_match -q`. Expected: all
      pass.
- [ ] **Step 5:** Commit
      `feat(cube-match): write measure verdicts after a production check, and reset`.

### Task 6: Check by measure, `--pending`, and `status`

**Files:**

- Modify: `scripts/cube_match/cli.py`, `scripts/cube_match/results.py`
- Test: `tests/scripts/cube_match/test_results.py`,
  `tests/scripts/cube_match/test_publish_cli.py`

**Interfaces:**

```python
def sheets_for(d: Dashboard, measures: list[str]) -> list[str]
    # unskipped sheets whose cube_query measures include any of them;
    # an unknown measure raises ValueError naming it
def pending(d: Dashboard, result: dict | None, fingerprints: dict[str, str],
            mart_fps: dict[str, str]) -> list[str]
    # unskipped sheets with no current entry
def status_text(d: Dashboard, result: dict | None, fingerprints: dict[str, str],
                mart_fps: dict[str, str]) -> str
```

`check` gains `--measure` (repeatable) and `--pending`; with both, the run takes
the intersection; either one alone, or `--sheet`, makes a partial run.
`status <file>` reads the result file and fingerprints offline and prints, per
measure, worst first:
`<view.member>  <state>  <done>/<total> sheets  <reason codes>`, then the sheets
still to run; then a `Missing in Cube` section with each caption once and the
sheets that need it. It runs no BigQuery query and needs no credentials beyond
the local Cube packages.

- [ ] **Step 1: Write failing tests:**
  - `test_sheets_for_picks_every_sheet_showing_the_measure`.
  - `test_sheets_for_rejects_an_unknown_measure`.
  - `test_pending_skips_sheets_with_a_current_entry`.
  - `test_pending_returns_a_sheet_checked_under_an_old_fingerprint`.
  - `test_status_lists_missing_in_cube_once_per_caption`.
  - `test_check_measure_runs_only_its_sheets` (fake run; assert the sheet names
    handed to `run.run`).
- [ ] **Step 2:** Run both test files. Expected: new tests fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `uv run pytest tests/scripts/cube_match -q`. Expected: all
      pass.
- [ ] **Step 5:** Commit
      `feat(cube-match): check by measure, run only pending sheets, and status`.

### Task 7: CI fails on a stale verdict

**Files:**

- Modify: `tests/cube/test_cube_schema.py`,
  `.github/workflows/cube-model-check.yaml`

**Interfaces:** Consumes `model_meta.stale`, loaded through
`importlib.util.spec_from_file_location` as
`tests/scripts/cube_match/conftest.py` does.

- [ ] **Step 1:** Add `test_validated_measures_rest_on_current_sql` (fails
      listing each stale measure and the command
      `uv run python -m scripts.cube_match reset`) and
      `test_validation_blocks_agree_with_their_view_override`.
- [ ] **Step 2:** Prove it fails: temporarily store a wrong `mart_fingerprint`
      on 1 fixture measure, run
      `uv run pytest tests/cube/test_cube_schema.py -k validated -q`, see the
      failure name it, revert.
- [ ] **Step 3:** Workflow: add `src/dbt/kipptaf/models/marts/**/*.sql` and
      `scripts/cube_match/**` to `paths`. Lint with
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .github/workflows/cube-model-check.yaml </dev/null`.
- [ ] **Step 4:** Run `uv run pytest tests/cube/test_cube_schema.py -q`.
      Expected: pass.
- [ ] **Step 5:** Commit
      `test(cube): fail on a measure verdict resting on changed SQL`.

### Task 8: `asana_sync` reads verdicts from the YAML

**Files:**

- Modify: `scripts/asana_sync.py`
- Test: `tests/scripts/test_asana_sync.py`

**Interfaces:**

```python
def read_model_verdicts(files: list[tuple[str, str]]) -> dict[str, str]
    # (path, text) of cube and view YAML on origin/main ->
    # "<view>.<exposed>" and bare "<exposed>" -> state
def want_validated(names: list[str], verdicts: dict[str, str]) -> tuple[bool, list[str]]
    # ok when every name has state pass; failing = names not pass
```

`read_results` and `result_files_on_main` are removed with their tests;
`model_files_on_main()` replaces the latter (`git ls-tree` on `src/cube/model/`
at `origin/main`). A `dimension` row never gets `validated` and loses it when
present.

- [ ] **Step 1:** Write failing tests:
      `test_read_model_verdicts_maps_view_members_to_states`,
      `test_a_row_is_validated_only_when_every_measure_passes`,
      `test_a_dimension_row_loses_the_validated_tag`.
- [ ] **Step 2:** `uv run pytest tests/scripts/test_asana_sync.py -q`. Expected:
      new tests fail.
- [ ] **Step 3:** Implement; update the module docstring's step 5.
- [ ] **Step 4:** Rerun. Expected: all pass.
- [ ] **Step 5:** Commit
      `feat(asana-sync): tag validated rows from Cube YAML verdicts`.

### Task 9: Rules, skills and catalog

**Files:**

- Modify: `.claude/rules/cube-authoring.md`,
  `.claude/skills/cube-match/SKILL.md`, `.claude/skills/cube-builder/SKILL.md`,
  `scripts/CLAUDE.md`

- [ ] **Step 1:** Make each edit the spec's _Rules and docs_ names, word for
      word in intent: `validation` as the second allowed `meta` key, written
      only by cube-match; the 3-group formula sort in cube-match _Setup_ step 3,
      _A run_ step 2 and cube-builder _Build_ step 5; cube-builder _Build_ step
      8 and _Close-out_ step 2 on YAML verdicts; the `asana_sync.py` and
      `cube_match/` catalog rows. From the spec's revision: cube-match _Setup_
      step 3 says `values` is an optional starting slice, not the published
      default; "Cube can't filter by" becomes Missing in Cube, with
      `missing_in_cube: not_needed`; _A run_ starts with `status` and runs
      `check --pending` (or `--measure`) instead of a full check.
- [ ] **Step 2:** Lint:
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <the 4 files> </dev/null`.
      Expected: no issues.
- [ ] **Step 3:** Commit
      `docs(cube-match): measure verdicts in the rules and skills`.

## After the plan

Not in this branch: merge it into #6962's branch, then run
`check src/cube/match/lit_dashboard.yml --sheet <each confirmed sheet>` in
production and commit the result file and YAML verdicts there.
