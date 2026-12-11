# Cube validation sheet coverage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** `validate` names every published sheet with no comparison and no
recorded reason, the verdicts carry it, and `asana_sync.py` withholds
`validated` until there are none.

**Architecture:** A new `scripts/cube_validation/sheet_coverage.py` holds the
pure rules (published worksheets, the dashboard's files, gaps, saved state) and
the `validate` step. `config.py` reads an optional `not_compared:` list.
`verdicts.build` copies the gaps; `asana_sync.py` reads them.

**Tech Stack:** Python 3, PyYAML, tableauserverclient (through the existing
`tableau.Tableau` and `rebuild.WorkbookCache`), pytest.

**Spec:**
`docs/superpowers/specs/2026-12-11-cube-validation-sheet-coverage-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-cube-validation-validate-command`.
  Never touch the main checkout's copy.
- Suite: `uv run --with duckdb pytest tests/scripts/cube_validation -q` (and
  `uv run pytest tests/scripts/test_asana_sync.py -q` for Task 4). Never bare
  `uv run pytest`.
- One test per rule; no CLI-level copy of a rule. A CLI test checks wiring only.
- Every file in `src/cube/validation/*.yml` must keep loading. Do not edit
  `src/cube/validation/ddi_suite.yml` or anything under `src/cube/validation/`.
- Coverage never fails a command: any error prints `Sheets not checked: <why>`
  and the command goes on.
- Sheets are matched by name only, across the dashboard's workbooks.
- A Tableau error on any workbook saves nothing: a partial list would hide gaps.
- Comments and docstrings follow `.claude/rules/comments.md` (constraint and
  why; no measurements or history). Docstrings: `src/teamster/CLAUDE.md` format,
  as the package already does.
- Stage files by name; commit with `git commit -F <scratchpad file>`; messages
  end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- A sibling validation file that fails to load: coverage skips it with one
  stderr line naming it, and still checks the rest (Task 1 test).
- A verdicts file with no `sheets` key (every file written before this branch):
  `asana_sync.py` reads it as not checked, so not validated (Task 4 test).
- A comparison with no `workbook` or `sheet`: adds no workbook and covers no
  sheet, and raises nothing (Task 1 test).
- One workbook erring on Tableau while another answers: nothing is saved, the
  old `coverage.json` stays, and the line says which workbook (Task 2 test).
- A `not_compared` entry naming a sheet a comparison also names, or one not
  published: printed under `Stale not_compared entries:`, never a refusal (Task
  1 test).

---

### Task 1: Coverage rules and the `not_compared` key

**Files:**

- Create: `scripts/cube_validation/sheet_coverage.py`
- Modify: `scripts/cube_validation/config.py` (`ViewConfig`, `load_view_config`)
- Test: `tests/scripts/cube_validation/test_sheet_coverage.py`,
  `tests/scripts/cube_validation/test_config.py`

**Interfaces:**

- Produces (config.py):
  - `@dataclass(frozen=True) class NotCompared: sheet: str; why: str`
  - `ViewConfig.not_compared: list[NotCompared] = field(default_factory=list)`,
    read from the optional top-level `not_compared:` list. Each item needs
    `sheet` and `why`, both non-empty strings; any other key is refused with the
    loader's usual `ConfigError` naming the key path.
- Produces (sheet_coverage.py):
  - `FILE = "coverage.json"`
  - `@dataclass(frozen=True) class Coverage: checked: str; workbooks: dict[str, list[str]]`
    (`checked` is ISO 8601 UTC; `workbooks` maps workbook luid to its sorted
    published worksheet names).
  - `published_worksheets(twb_xml: str, views: Iterable[str]) -> set[str]`:
    `tableau.published_sheets(twb_xml, views)` narrowed to the names of the
    workbook's `<worksheet>` elements.
  - `dashboard_files(path: Path, cfg: ViewConfig) -> list[ViewConfig]`: `cfg`
    first, then every other `*.yml` in `path.parent` whose `asana_dashboard`
    equals `cfg.asana_dashboard`, sorted by file name; `[cfg]` when
    `cfg.asana_dashboard` is None. A file that raises `config.ConfigError` or a
    YAML error is skipped with
    `print(f"{p.name}: skipped for sheet coverage: {exc}", file=sys.stderr)`.
  - `workbooks(configs: list[ViewConfig]) -> list[str]`: sorted unique
    `comparison.workbook` over all comparisons with both `workbook` and `sheet`.
  - `covered(configs: list[ViewConfig]) -> set[str]`: every comparison's `sheet`
    (any `confirmed`) plus every `not_compared` sheet.
  - `gaps(cov: Coverage, configs: list[ViewConfig]) -> list[str]`: sorted
    published worksheets (union over `cov.workbooks`) not in `covered`.
  - `stale_entries(cov: Coverage, configs: list[ViewConfig]) -> list[str]`:
    sorted `not_compared` sheets that are unpublished or also named by a
    comparison.
  - `save(cache_root: Path, key: str, cov: Coverage) -> Path` writes
    `cache_root / key / FILE` as JSON `{"checked", "workbooks"}`;
    `load(cache_root: Path, key: str) -> Coverage | None` reads it (None when
    absent or unreadable).

- [ ] **Step 1: Write the failing tests** in `test_sheet_coverage.py`, one per
      rule, with a small inline `.twb` string (2 worksheets on a published
      dashboard, 1 worksheet on an unpublished dashboard, 1 dashboard name):
  - `test_published_worksheets_leaves_out_dashboards_and_unpublished_sheets`
  - `test_dashboard_files_reads_siblings_sharing_the_asana_dashboard` (a sibling
    with another gid and one with none are left out)
  - `test_dashboard_files_is_the_file_alone_without_an_asana_dashboard`
  - `test_dashboard_files_skips_a_sibling_that_fails_to_load` (stderr names it)
  - `test_workbooks_ignores_comparisons_without_workbook_or_sheet`
  - `test_gaps_count_an_off_comparison_and_a_not_compared_sheet_as_covered`
  - `test_gaps_follow_todays_comparisons_not_the_saved_check` (add a comparison
    after `save`: its sheet leaves `gaps`)
  - `test_stale_entries_name_unpublished_and_compared_sheets`
  - `test_save_then_load_round_trips` and `test_load_is_none_without_a_file`
- [ ] **Step 2: Write the failing config tests** in `test_config.py`:
      `test_not_compared_reads_sheet_and_why`,
      `test_not_compared_refuses_an_empty_why`,
      `test_not_compared_refuses_an_unknown_key`, and
      `test_every_committed_validation_file_still_loads` (if no such test
      exists: `load_view_config` on each `src/cube/validation/*.yml`).
- [ ] **Step 3: Run them to see them fail.**
      `uv run --with duckdb pytest tests/scripts/cube_validation/test_sheet_coverage.py tests/scripts/cube_validation/test_config.py -q`
      Expected: FAIL (no module `coverage`, no `not_compared`).
- [ ] **Step 4: Implement** `NotCompared` and its loading in `config.py`, then
      `sheet_coverage.py` with the module docstring carrying the why
      (measure-first files missed published sheets; gaps are computed from
      today's files so a new comparison clears its sheet without Tableau).
- [ ] **Step 5: Run the 2 files, then the whole suite.** Expected: PASS.
- [ ] **Step 6: Commit** `feat(cube): sheet coverage rules and not_compared`.

### Task 2: The `validate` step

**Files:**

- Modify: `scripts/cube_validation/sheet_coverage.py`,
  `scripts/cube_validation/cli.py` (`_validate`)
- Test: `tests/scripts/cube_validation/test_sheet_coverage.py`,
  `tests/scripts/cube_validation/test_validate_command.py`

**Interfaces:**

- Consumes: Task 1's `dashboard_files`, `workbooks`, `published_worksheets`,
  `gaps`, `stale_entries`, `save`, `Coverage`; `rebuild.WorkbookCache(tbl)`
  (`views(luid)`, `twb(luid)`, both raising `TSC.ServerResponseError`).
- Produces:
  - `coverage_lines(cov: Coverage, configs: list[ViewConfig]) -> list[str]`:
    `Every published sheet is covered.` or `Sheets not covered: N` then
    `  <sheet>` per gap; then, when any, `Stale not_compared entries: N` and
    `  <sheet>` each.
  - `coverage_step(path: Path, cfg: ViewConfig, *, session: Callable[[], ContextManager[tableau.Tableau]], cache_root: Path, now: Callable[[], datetime]) -> Coverage | None`:
    builds the dashboard's files, opens one Tableau session, reads each
    workbook's views and file, saves under `cfg.key`, prints `coverage_lines`,
    returns the saved `Coverage`. No workbook prints
    `Sheets not checked: no comparison names a workbook.`; a Tableau error
    prints `Sheets not checked: workbook <luid>: <code> <summary>` and saves
    nothing; any other `Exception` prints
    `Sheets not checked: <TypeName>: <text>`. Returns None in each case.
  - In `cli._validate`: after the decisions block and before
    `print("== Sort ==")`, `print("== Sheets ==")` then
    `sheet_sheet_coverage.coverage_step(args.view, cfg, session=tableau_session, cache_root=root, now=utcnow)`.
    It is outside the `try` whose refusals end the command.

- [ ] **Step 1: Write the failing unit tests** in `test_sheet_coverage.py`,
      using `test_cli.FakeTableau` (import as the other tests do) or a local
      fake:
  - `test_coverage_step_saves_and_prints_the_gaps`
  - `test_coverage_step_saves_nothing_when_one_workbook_errs` (an existing
    `coverage.json` is unchanged; the line names the luid)
  - `test_coverage_step_says_why_with_no_workbook`
  - `test_coverage_lines_list_stale_not_compared_entries`
- [ ] **Step 2: Write the failing wiring test** in `test_validate_command.py`:
      `test_validate_checks_sheets_before_the_sort` (with the `local_main`
      fixture: output has `== Sheets ==` before `== Sort ==`, and the run's
      `coverage.json` exists before the verdicts write; a Tableau error still
      exits 0).
- [ ] **Step 3: Run them to see them fail.** Expected: FAIL.
- [ ] **Step 4: Implement** `coverage_lines`, `coverage_step` and the `cli`
      call; update `cli.py`'s module docstring and `_validate`'s docstring step
      list.
- [ ] **Step 5: Run the 2 files, then the whole suite.** Expected: PASS.
- [ ] **Step 6: Commit**
      `feat(cube): validate lists published sheets not covered`.

### Task 3: Verdicts carry the sheets

**Files:**

- Modify: `scripts/cube_validation/verdicts.py` (`build`, `write`),
  `scripts/cube_validation/sheet_coverage.py`
- Test: `tests/scripts/cube_validation/test_verdicts.py`,
  `tests/scripts/cube_validation/test_sheet_coverage.py`

**Interfaces:**

- Consumes: Task 1's `load`, `gaps`, `dashboard_files`.
- Produces:
  - `sheet_coverage.sheets_verdict(cfg: ViewConfig, cache_root: Path, base: Path) -> dict | None`:
    None when `load(cache_root, cfg.key)` is None; else
    `{"checked": cov.checked, "not_covered": gaps(cov, dashboard_files(base / f"{cfg.key}.yml", cfg))}`.
  - `verdicts.build(cfg, run, loaded, *, sheets: dict | None = None) -> dict`
    adds the key `"sheets": sheets` after `"members"`. `verdicts.write` passes
    `sheets=sheet_coverage.sheets_verdict(cfg, cache_root, base)`.

- [ ] **Step 1: Write the failing tests:**
      `test_sheets_verdict_is_none_without_a_saved_check` and
      `test_sheets_verdict_lists_todays_gaps` (test_sheet_coverage.py);
      `test_build_carries_sheets` and `test_write_carries_the_saved_sheet_check`
      (test_verdicts.py; the second saves a `Coverage` in the cache and checks
      the written JSON's `sheets`).
- [ ] **Step 2: Run them to see them fail.** Expected: FAIL.
- [ ] **Step 3: Implement** `sheets_verdict` and the `build`/`write` change.
      Update the existing tests that compare `build`'s whole output to expect
      `"sheets": None`.
- [ ] **Step 4: Run the 2 files, then the whole suite.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(cube): verdicts carry the sheet coverage`.

### Task 4: `asana_sync.py` withholds `validated`

**Files:**

- Modify: `scripts/asana_sync.py` (`read_verdicts`, `want_validated`, its caller
  near the `# 5. validated` block, the report at the end, the module docstring's
  step 5)
- Test: `tests/scripts/test_asana_sync.py`

**Interfaces:**

- Produces:
  - `read_verdicts(files)` returns a 6th item,
    `uncovered: dict[str, list[str]]`: per dashboard gid, the keys of its files
    whose `sheets` is missing, null, or has a non-empty `not_covered`, each as
    `"<key>: not checked"` or `"<key>: N sheets not covered"`. A `sheets` value
    that is not null and not a mapping with a list `not_covered` makes the file
    malformed.
  - `want_validated(names, dashboards, by_dash, uncovered=None)`: a dashboard in
    `uncovered` cannot make `covered` true. `uncovered=None` behaves as `{}`.
  - The report prints, when any,
    `Not validated: a dashboard's published sheets are not all covered (dashboard: files) (N):`
    then one line per dashboard gid with its `uncovered` entries.

- [ ] **Step 1: Write the failing tests:**
      `test_read_verdicts_reads_a_file_without_sheets_as_not_checked`,
      `test_read_verdicts_lists_a_file_with_sheets_not_covered`,
      `test_read_verdicts_marks_a_malformed_sheets_value`,
      `test_want_validated_needs_the_dashboards_sheets_covered`. Update every
      existing test that unpacks `read_verdicts` or builds verdict JSON so it
      passes `"sheets": {"checked": "...", "not_covered": []}` where it expects
      `validated`.
- [ ] **Step 2: Run them to see them fail.**
      `uv run pytest tests/scripts/test_asana_sync.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the 4 changes listed above.
- [ ] **Step 4: Run** `uv run pytest tests/scripts/test_asana_sync.py -q` and
      the cube_validation suite. Expected: PASS.
- [ ] **Step 5: Commit**
      `feat(cube): asana_sync waits for every published sheet before validated`.

### Task 5: Runbook, guide and builder

**Files:**

- Modify: `.claude/skills/cube-validation/SKILL.md`,
  `docs/guides/cube-validation.md`, `.claude/skills/cube-builder/SKILL.md`
  (_Sheet map_), `docs/guides/cube-dashboard-build.md`, `scripts/CLAUDE.md` (the
  `cube_validation/` row: one clause)

- [ ] **Step 1: Runbook.** Read the runbook with the Read tool. In its step list
      for `validate`, add the `== Sheets ==` output and what to do: add a
      comparison for each uncovered sheet, or a `not_compared` entry with its
      why; fix each stale entry. Add "no sheet left uncovered" to the done
      condition. Name the `not_compared` key shape
      (`- {sheet: <name>, why: <reason>}`).
- [ ] **Step 2: Guide.** Add a section "Sheet coverage" in
      `docs/guides/cube-validation.md`: why (a file built measure-first covered
      one sheet per measure; a sheet's own filters, gates and table calcs can
      differ), what counts as covered, that gaps are computed from today's
      files, and that the Asana `validated` tag waits for none.
- [ ] **Step 3: Builder.** In cube-builder's _Sheet map_ and the dashboard build
      guide, one sentence each: every sheet on the map ends as a comparison or a
      `not_compared` entry, and `validate` checks it.
- [ ] **Step 4: Check.**
      `uv run --group docs mkdocs build 2>&1 | grep -c WARNING` stays at the
      baseline (94), and
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
      shows no rule findings.
- [ ] **Step 5: Commit** `docs(cube): sheet coverage in the runbook and guides`.
