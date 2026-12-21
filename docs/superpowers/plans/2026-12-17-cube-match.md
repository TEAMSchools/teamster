# cube-match Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A small toolkit and skill that show, in under 15 minutes per
dashboard, that Cube matches a Tableau dashboard: every formula matched, and the
data matching to a stated confidence.

**Architecture:** A Python package, `scripts/cube_match/`, does the repeatable
work: read workbooks, compile Cube queries, run one BigQuery query per check
holding both sides, sample filter combinations, apply rules, and write the
report and result file. One YAML file per dashboard in `src/cube/match/` holds
the sheets, the confirmed formulas and the rules. The `cube-match` skill tells
Claude how to drive it with the analyst.

**Tech Stack:** Python 3.14, `google-cloud-bigquery`, `tableauserverclient`,
`pyjwt`, `pyyaml` (all already installed; add no dependency), pytest.

**Spec:** `docs/superpowers/specs/2026-12-17-cube-match-design.md`

## Global Constraints

- Nothing imported from, copied from, or edited in `scripts/cube_validation/`,
  `src/cube/validation/`, `tests/scripts/cube_validation/`, or the
  `cube-validation` and `cube-validation-answers` skills. Reading them for ideas
  is fine.
- Tableau writes go to the `TEMP-CB` project only.
- Runs never export from Tableau; a run reads only the workbook's last-published
  date. Exports happen in `setup`.
- Anything written under `src/cube/match/` or printed for posting is aggregate:
  counts under 10 read `<10`. No student or staff values, names or emails.
  Owners are named by role.
- Cell match: exact at the decimals the sheet displays, on the sheet's display
  scale (a percent sheet compares percent values).
- 60 sampled combinations; a combination landing on fewer than 10 students is
  redrawn and noted; fewer than 60 possible combinations means check them all.
- Confidence line, with 0 unexplained differences in the sample: "At 95%
  confidence, fewer than 5% of filter combinations of 10 or more students
  differ." The bound is 3 / n (rule of three).
- Drill: about 20 sampled students per differing cluster; 30 random matching
  cells for the agreement check.
- Mid-write rerun: if any table a check reads was modified in the last 5
  minutes, rerun that check once.
- Run budget: 15 minutes. Steps 1 (default cells) and 2 (each filter) always
  finish.
- Cube compiles as a viewer with network-wide access.
- Credentialed commands (`members`, `setup`, `check`) run through a throwaway
  pytest runner in the main checkout, where the secrets fixture loads Tableau
  and `CUBE_API_SECRET`. `workbook` and `publish` need no credentials.
- Docstrings follow Google style (`src/teamster/CLAUDE.md`). Comments follow
  `.claude/rules/comments.md`.
- Always `uv run`; never bare `python`.

## Review Focus

1. **Blank vs 0.** Cube can show 0 where the dashboard shows nothing (a group
   with no students). Expected: the cell is reported as differing, and its
   cluster is labeled "0 vs blank" so the analyst rules on it in one line. Both
   blank is a match. Test in Task 6.
2. **Display scale and rounding.** A percent sheet shows 22.5% for 0.225, and
   values like 0.22499999 come back from floating math. Expected: both sides are
   rounded in BigQuery with the same `ROUND` at the sheet's decimals on its
   display scale, so 22.5% matches 0.225 and float noise never shows as a
   difference. Test in Task 6.
3. **Keys that differ only by spaces or case** ("School " vs "School", "camden"
   vs "Camden"). Expected: keys are joined after `TRIM`, and a case-only
   mismatch is reported as its own cluster, "keys differ only by case", not as
   dashboard-only plus Cube-only rows. Tests in Tasks 6 and 9.
4. **Cube answers from a rollup.** Expected: the check re-compiles with the
   view's raw member filter; if Cube still uses a rollup, the sheet is reported
   "not checked: Cube used a rollup" and the run goes on. Test in Task 1.
5. **A side with no rows** (a filter value present only in Cube, or an empty
   sheet). Expected: reported as "no dashboard rows" or "no Cube rows" for that
   check, never a crash or a divide by zero. Test in Task 6.

---

## File Structure

| File                                   | Responsibility                                                                              |
| -------------------------------------- | ------------------------------------------------------------------------------------------- |
| `scripts/cube_match/__init__.py`       | Package docstring only                                                                      |
| `scripts/cube_match/__main__.py`       | `python -m scripts.cube_match` entry: calls `cli.main`                                      |
| `scripts/cube_match/cli.py`            | Commands: `members`, `workbook`, `setup`, `check`, `publish`                                |
| `scripts/cube_match/cube.py`           | Cube REST: token, members, compile (with binding), load                                     |
| `scripts/cube_match/warehouse.py`      | BigQuery: run a query, bytes billed, table last-modified times                              |
| `scripts/cube_match/dashfile.py`       | The dashboard YAML: dataclasses, load, validate, save                                       |
| `scripts/cube_match/workbook.py`       | Offline workbook reading: sheets, filters, parameters, calculations                         |
| `scripts/cube_match/tableau.py`        | Tableau: sign-in, download, publish an unhidden `TEMP-CB` copy, export, last-published date |
| `scripts/cube_match/compare.py`        | The one-query SQL and the cell comparison                                                   |
| `scripts/cube_match/rules.py`          | Apply a rule to a side; count its rows                                                      |
| `scripts/cube_match/sample.py`         | Draw combinations; the confidence line                                                      |
| `scripts/cube_match/clusters.py`       | Group differing cells; drill to students                                                    |
| `scripts/cube_match/freshness.py`      | Formulas to reconfirm; served-vs-logic check                                                |
| `scripts/cube_match/run.py`            | A run in budgeted steps                                                                     |
| `scripts/cube_match/report.py`         | Terminal report, result JSON, masking                                                       |
| `scripts/cube_match/setup_sheets.py`   | Setup: export sheets, check each sheet's SQL against them                                   |
| `scripts/cube_match/publish.py`        | Docs page, `ai_context` drafts, Asana text                                                  |
| `src/cube/match/README.md`             | What the folder holds; points at the skill                                                  |
| `src/cube/match/results/.gitkeep`      | Results folder                                                                              |
| `.claude/skills/cube-match/SKILL.md`   | The skill                                                                                   |
| `docs/guides/cube-match.md`            | Published guide for analysts                                                                |
| `docs/cube-match/index.md`             | Index of dashboard pages (generated pages sit beside it)                                    |
| `tests/scripts/cube_match/conftest.py` | Loads the package as top-level `cube_match`                                                 |
| `tests/scripts/cube_match/test_*.py`   | One test file per module                                                                    |

Tests load the package the way `tests/scripts/` packages must (its `__init__.py`
shadows `scripts`): register `cube_match` in `sys.modules` from
`scripts/cube_match/__init__.py` with `importlib.util.spec_from_file_location`
before importing submodules. Write this loader fresh.

Run tests with
`uv run pytest tests/scripts/cube_match -q -p no:cacheprovider 2>&1 | tail -n 15`
from the worktree.

---

### Task 1: Cube client

**Files:**

- Create: `scripts/cube_match/__init__.py`, `scripts/cube_match/cube.py`
- Create: `tests/scripts/cube_match/conftest.py`,
  `tests/scripts/cube_match/test_cube.py`

**Interfaces:**

- Produces:
  - `class CubeError(RuntimeError)`
  - `@dataclass(frozen=True) class Compiled: sql: str; rollups: list[str]`
  - `class Cube(base_url: str, secret: str, email: str, fetch: Callable = ...)`
    - `members() -> dict[str, dict]`: `/meta`, keyed by full member name
      (`view.member`), each with `type`, `kind` (`measure`/`dimension`) and
      `sql_text` (the member's definition text as `/meta` gives it)
    - `compile(query: dict, raw_member: str | None = None) -> Compiled`: `/sql`,
      params bound into the SQL as BigQuery literals, trailing `LIMIT` dropped;
      when the first compile uses a rollup and `raw_member` is given, compiles
      again with `{"member": raw_member, "operator": "set"}` added to `filters`
    - `load(query: dict) -> list[dict]`: `/load` rows
  - `def mint_token(secret: str, email: str, now: int, ttl: int = 300) -> str`:
    HS256 via `pyjwt`, payload `{"email": email, "iat": now, "exp": now + ttl}`
  - `def bind(sql: str, params: list) -> str`: inline each `?` outside quoted
    literals

- [ ] **Step 1: Write the failing tests** in `test_cube.py`, with a fake `fetch`
      returning canned JSON:
  - `test_token_carries_email_and_expiry`: decoded payload has `email` and
    `exp - iat == 300`
  - `test_bind_skips_question_marks_inside_quotes`:
    `bind("a = ? AND b = '?'", ["x"]) == "a = 'x' AND b = '?'"`
  - `test_bind_refuses_count_mismatch`: raises `CubeError`
  - `test_compile_drops_limit`: compiled SQL from `... LIMIT 10000` ends without
    `LIMIT`
  - `test_compile_retries_without_rollup`: first `/sql` answer lists a rollup,
    second does not; the second request's query holds the `set` filter on
    `raw_member`; result `rollups == []`
  - `test_compile_reports_rollup_it_cannot_avoid`: both answers list a rollup;
    `Compiled.rollups` is non-empty (the caller reports "not checked")
  - `test_continue_wait_is_polled`: a `{"error": "Continue wait"}` answer is
    retried until rows arrive
- [ ] **Step 2: Run them and confirm they fail** (module missing)
- [ ] **Step 3: Implement `cube.py`** with the signatures above. The
      `Authorization` header is the raw token, no `Bearer`. Only `https` or
      loopback `http` base URLs are accepted.
- [ ] **Step 4: Run the tests and confirm they pass**
- [ ] **Step 5: Commit**
      (`feat(cube-match): Cube REST client with rollup-free compile`)

### Task 2: Warehouse helper

**Files:**

- Create: `scripts/cube_match/warehouse.py`,
  `tests/scripts/cube_match/test_warehouse.py`

**Interfaces:**

- Produces:
  - `@dataclass class QueryResult: rows: list[dict]; bytes_billed: int; seconds: float`
  - `class Warehouse(client: bigquery.Client | None = None, project: str = "teamster-332318")`
    - `run(sql: str) -> QueryResult`
    - `modified(tables: list[str]) -> dict[str, datetime]`: last-modified per
      `dataset.table`, from each dataset's `__TABLES__` (free)
    - `tables_in(sql: str) -> list[str]`: `dataset.table` names referenced
      (regex over backticked and bare `kipptaf_*` references is enough)
  - `def run_settled(wh: Warehouse, sql: str, now: Callable[[], datetime]) -> QueryResult`:
    runs once; if any table in `tables_in(sql)` was modified within 5 minutes of
    the query start, runs once more and returns the second result

- [ ] **Step 1: Write the failing tests** with a fake client:
  - `test_run_returns_rows_and_bytes`
  - `test_tables_in_finds_both_sides`: SQL reading
    `kipptaf_tableau.rpt_tableau__dibels_dashboard` and
    `` `teamster-332318`.kipptaf_marts.fct_x `` returns both
  - `test_run_settled_reruns_once_after_recent_write`: a table modified 2
    minutes ago means 2 runs; 10 minutes ago means 1
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit**
      (`feat(cube-match): BigQuery helper with mid-write rerun`)

### Task 3: The dashboard file

**Files:**

- Create: `scripts/cube_match/dashfile.py`,
  `tests/scripts/cube_match/test_dashfile.py`

**Interfaces:**

- Produces dataclasses and functions:
  - `FilterMap(caption: str, column: str | None, member: str | None, values: list | None)`:
    `member None` means "no Cube member"; `values` is the published default
  - `Formula(number: str, dashboard: str, cube: str, confirmed_on: str, workbook_published: str, member_text: dict[str, str])`
  - `Sheet(name: str, measure: str, cube_query: dict, sql: str, keys: list[str], decimals: int, percent: bool, filters: list[FilterMap], formulas: list[Formula], rows_sql: str, student_column: str, cube_rows_query: dict, student_member: str, skip: str | None = None)`:
    `sql` returns columns `keys` plus `value`; `rows_sql` returns `keys`, the
    student column and the per-student value columns behind each cell (the
    students the cell counts); `cube_rows_query` is the Cube query for the same
    rows (the sheet's dimensions plus `student_member` and the value members);
    `skip` is the one-line reason a sheet is left out
  - `Rule(id: str, text: str, higher: Literal["dashboard","cube"], students: str, expected: tuple[int, int], kind: Literal["deliberate","dashboard_fix","cube_fix","source_fix","owner_question"], task: str | None, sheets: list[str])`:
    `students` is a SQL query over marts or dashboard tables returning one
    column, `student`, the students the rule covers (for example those whose
    only enrollment this year is self-contained)
  - `Dashboard(key: str, workbook: str, views: list[str], owner_role: str, asana_task: str, raw_members: dict[str, str], sheets: list[Sheet], rules: list[Rule])`:
    `raw_members` maps view to the member `Cube.compile` uses to avoid rollups
  - `load(path: Path) -> Dashboard`, `save(d: Dashboard, path: Path) -> None`,
    `validate(d: Dashboard) -> list[str]`: problems as plain sentences, empty
    when fine

- [ ] **Step 1: Write the failing tests**:
  - `test_round_trip`: `save` then `load` gives an equal `Dashboard`
  - `test_rule_without_task_is_a_problem_unless_deliberate`
  - `test_rule_query_must_not_hold_digits_like_an_id`: a `students` query
    containing a run of 6 or more digits reports a problem (student ids must not
    be committed)
  - `test_owner_role_not_an_email`: `owner_role` with `@` reports a problem
  - `test_sheet_keys_must_be_columns_of_its_cube_query_dimensions_count`: a
    sheet with 2 keys and 3 Cube dimensions reports a problem
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement** with `yaml.safe_load` / `yaml.safe_dump`
      (`sort_keys=False`)
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit** (`feat(cube-match): dashboard file model`)

### Task 4: Workbook reader

**Files:**

- Create: `scripts/cube_match/workbook.py`,
  `tests/scripts/cube_match/test_workbook.py`,
  `tests/scripts/cube_match/fixtures/small.twb`

**Interfaces:**

- Produces:
  - `@dataclass class SheetInfo: name: str; dashboards: list[str]; filters: list[dict]; parameters: list[str]; fields: list[str]; calcs: dict[str, str]`:
    each filter dict has `caption`, `field`, `kind` (`categorical`/`range`),
    `values`
  - `read(twb_xml: str) -> list[SheetInfo]`: only sheets on a published
    (non-hidden) dashboard
  - `unhide(twb_xml: str, sheets: list[str]) -> str`: removes `hidden='true'`
    from those worksheets' `<window>` elements only

- [ ] **Step 1: Write the failing tests** against a hand-made `small.twb` with 1
      dashboard, 2 sheets (one hidden inside the dashboard), a categorical
      filter, a parameter and a calculated field:
  - `test_reads_sheets_on_published_dashboards`
  - `test_filter_values_and_kind`
  - `test_calc_formula_text`
  - `test_unhide_touches_only_named_windows`: the other window keeps
    `hidden='true'`
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement** with `xml.etree.ElementTree`
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit** (`feat(cube-match): offline workbook reader`)

### Task 5: Tableau client

**Files:**

- Create: `scripts/cube_match/tableau.py`,
  `tests/scripts/cube_match/test_tableau.py`

**Interfaces:**

- Consumes: `workbook.unhide`
- Produces `class Tableau(server, sign_in: Callable[[], Any])`:
  - `sign_in_from_env() -> TSC.Server` (module function): reads
    `TABLEAU_SERVER_ADDRESS`, `TABLEAU_SITE_ID`, `TABLEAU_TOKEN_NAME`,
    `TABLEAU_PERSONAL_ACCESS_TOKEN`; error names missing variables, never values
  - `published_at(workbook: str) -> datetime`
  - `download(workbook: str) -> str`: workbook XML, without its extract
  - `publish_copy(workbook: str, sheets: list[str]) -> str`: unhides `sheets`,
    publishes to `TEMP-CB` with Overwrite as `<workbook name> (cube-match)`,
    returns the copy's id; refuses any other project
  - `export(copy: str, sheet: str, filters: dict[str, str | list[str]]) -> list[dict[str, str]]`:
    CSV rows with view filters applied; reads `%null%` as `None`
  - Every call retries once with a new sign-in when Tableau ends the session,
    then raises `SessionEnded`

- [ ] **Step 1: Write the failing tests** with a fake server:
  - `test_publish_copy_only_to_temp_cb`
  - `test_export_reads_exported_null_as_none`
  - `test_session_end_retries_once_then_raises`
  - `test_sign_in_names_missing_variables_only`
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit** (`feat(cube-match): Tableau client for setup`)

### Task 6: The one-query comparison

**Files:**

- Create: `scripts/cube_match/compare.py`,
  `tests/scripts/cube_match/test_compare.py`

**Interfaces:**

- Consumes: `Compiled`, `Sheet`, `QueryResult`
- Produces:
  - `@dataclass class Cell: key: tuple; dashboard: float | None; cube: float | None; status: Literal["match","differ","dashboard_only","cube_only","zero_vs_blank"]`
  - `cell_sql(sheet: Sheet, cube_sql: str, cube_columns: dict[str, str], extra_where: str = "", group_by: list[str] | None = None) -> str`:
    `WITH dash AS (<sheet.sql + extra_where>), cube_side AS (<cube_sql>)` joined
    `FULL OUTER JOIN` on `TRIM` of each key, both values rounded with
    `ROUND(value * 100 if percent else value, decimals)`; `cube_columns` maps
    each key and `value` to Cube's output column names. Never name a CTE or
    column `cube` (a reserved word in BigQuery).
  - `cells(result: QueryResult) -> list[Cell]`
  - `summary(cells: list[Cell]) -> dict[str, int]`: count per status; a sheet
    with no rows on a side reports `no_dashboard_rows` or `no_cube_rows`

- [ ] **Step 1: Write the failing tests** (pure SQL text and fake results; no
      BigQuery):
  - `test_percent_sheet_compares_on_display_scale`: dashboard 0.225, Cube
    0.22499999, `percent=True`, `decimals=1` gives `match`
  - `test_both_blank_is_a_match`
  - `test_zero_vs_blank_has_its_own_status`
  - `test_keys_are_trimmed_in_the_join`: SQL contains `TRIM(` for each key
  - `test_no_rows_on_one_side_is_reported_not_raised`
  - `test_group_by_adds_filter_column_to_both_sides`
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit** (`feat(cube-match): one-query cell comparison`)

### Task 7: Student differences and rules

A cell is explained when every student behind its difference is covered by a
rule. This works the same for counts, rates and averages, so no arithmetic on
rates is needed. (This refines the spec's "apply the rule as a filter, compare
again": same intent, checked per student instead of by re-aggregating.)

**Files:**

- Create: `scripts/cube_match/rules.py`,
  `tests/scripts/cube_match/test_rules.py`

**Interfaces:**

- Consumes: `Rule`, `Sheet`, `Compiled`, `Warehouse`
- Produces:
  - `rows_diff_sql(sheet: Sheet, cube_rows_sql: str, cube_columns: dict[str, str]) -> str`:
    one query, both sides at student grain, `FULL OUTER JOIN` on the trimmed
    keys and the student; each row labeled `dashboard_only`, `cube_only`,
    `value_differs` or `same`; returns only rows not `same`
  - `@dataclass class StudentDiff: key: tuple; student: str; kind: str` (local
    only, never written to a file)
  - `covered(rule: Rule, diffs: list[StudentDiff], rule_students: set[str]) -> set[str]`
  - `@dataclass class RuleResult: rule: str; students: int; in_range: bool; cells_explained: int`
  - `explain(sheet: Sheet, differing: list[Cell], diffs: list[StudentDiff], rules: list[Rule], rule_students: dict[str, set[str]]) -> tuple[list[Cell], list[RuleResult]]`:
    returns the cells still unexplained and each rule's result; a cell whose
    differing students are all covered is explained

- [ ] **Step 1: Write the failing tests**:
  - `test_rows_diff_labels_each_kind`
  - `test_cell_explained_only_when_every_student_is_covered`: 3 differing
    students, a rule covering 2 leaves the cell unexplained
  - `test_rule_outside_expected_range_is_flagged`: `students=55`,
    `expected=(20, 40)` gives `in_range False`
  - `test_rule_only_applies_to_its_sheets`
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit** (`feat(cube-match): student differences and rules`)

### Task 8: Sampling and the confidence line

**Files:**

- Create: `scripts/cube_match/sample.py`,
  `tests/scripts/cube_match/test_sample.py`

**Interfaces:**

- Consumes: `Sheet`, `FilterMap`
- Produces:
  - `@dataclass(frozen=True) class Combo: sheet: str; values: dict[str, str]`
  - `possible(sheets: list[Sheet]) -> int`
  - `draw(sheets: list[Sheet], n: int = 60, seed: int | None = None, regions: list[str] = ("Newark", "Camden", "Miami", "Paterson")) -> list[Combo]`:
    at least one per sheet and per region (when a sheet has a region filter),
    the rest uniform; all combinations when `possible < n`; mapped filters only
  - `redraw(combo: Combo, students: int, rng) -> Combo | None`: a new combo when
    `students < 10`
  - `confidence_line(n: int, unexplained: int) -> str`: for 0 unexplained, the
    exact Global Constraints sentence with `3 / n` as the percent (60 gives 5%);
    for 1 or more, "Not validated: <k> of <n> sampled combinations differ with
    no rule explaining them."

- [ ] **Step 1: Write the failing tests**:
  - `test_draws_cover_every_sheet_and_region`
  - `test_small_dashboards_check_everything`: `possible=12` gives 12 combos
  - `test_confidence_line_for_60`: exact sentence with "fewer than 5%"
  - `test_confidence_line_with_a_difference_says_not_validated`
  - `test_unmapped_filters_are_never_sampled`
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit**
      (`feat(cube-match): stratified sampling and confidence line`)

### Task 9: Clusters and drill

**Files:**

- Create: `scripts/cube_match/clusters.py`,
  `tests/scripts/cube_match/test_clusters.py`

**Interfaces:**

- Consumes: `Cell`, `Sheet`, `StudentDiff`
- Produces:
  - `@dataclass class Cluster: label: str; sheet: str; cells: list[Cell]`
  - `group(sheet: Sheet, cells: list[Cell]) -> list[Cluster]`: labels in
    priority order: "every cell off" (points at the mapping), "keys differ only
    by case", "0 vs blank", "one <key> value" (all cells share one value of a
    key), "constant gap" (every cell off by the same amount), else "scattered"
  - `drill(cluster: Cluster, diffs: list[StudentDiff], n: int = 20, seed: int | None = None) -> dict`:
    counts per kind for the cluster's cells and up to `n` sampled students, for
    the terminal only (the student diffs come from Task 7's one query)
  - `matching_sample(cells: list[Cell], n: int = 30, seed: int | None = None) -> list[Cell]`

- [ ] **Step 1: Write the failing tests**:
  - `test_every_cell_off_points_at_mapping`
  - `test_case_only_key_mismatch_is_its_own_cluster`
  - `test_one_school_cluster`
  - `test_drill_samples_at_most_20_students`
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit** (`feat(cube-match): clusters and student drill`)

### Task 10: Freshness and served numbers

**Files:**

- Create: `scripts/cube_match/freshness.py`,
  `tests/scripts/cube_match/test_freshness.py`

**Interfaces:**

- Consumes: `Dashboard`, `Formula`, `Cube.members`, `Cube.load`,
  `Tableau.published_at`, `Cell`
- Produces:
  - `to_reconfirm(d: Dashboard, published: datetime, members: dict[str, dict]) -> list[Formula]`:
    formulas whose `workbook_published` is older than `published`, or whose
    `member_text` differs from the member's current `sql_text`
  - `@dataclass class Served: sheet: str; differing: int; rollup_refreshed: datetime | None; lag_explains: bool`
  - `served(sheet: Sheet, logic_cells: list[Cell], served_rows: list[dict], rollup_refreshed: datetime | None, fact_modified: datetime) -> Served`:
    `lag_explains` is true when the rollup refreshed before the fact table last
    changed

- [ ] **Step 1: Write the failing tests**:
  - `test_unrelated_member_change_reconfirms_nothing`
  - `test_changed_member_text_reconfirms_its_formula`
  - `test_newer_workbook_reconfirms_its_formulas`
  - `test_rollup_lag_is_noted_not_counted`
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit**
      (`feat(cube-match): formula freshness and served check`)

### Task 11: A run, the report and the result file

**Files:**

- Create: `scripts/cube_match/run.py`, `scripts/cube_match/report.py`,
  `tests/scripts/cube_match/test_run.py`,
  `tests/scripts/cube_match/test_report.py`

**Interfaces:**

- Consumes: every module above
- Produces:
  - `@dataclass class RunResult`: dashboard key, target (`production` or a
    branch name), started, seconds, bytes billed, `to_reconfirm`, default and
    filter `summary` per sheet, `served`, combos checked and redrawn, rule
    results, clusters with drill counts, `not_checked: list[tuple[str, str]]`,
    `confidence_line`, `steps_reached: int`
  - `run(d: Dashboard, cube: Cube, wh: Warehouse, published: datetime, target: str, budget_s: int = 900, clock=time.monotonic) -> RunResult`:
    steps 0 to 7 of the spec in order; steps 1 and 2 ignore the budget; later
    steps stop when the budget is spent and `steps_reached` says where; any
    per-sheet error becomes a `not_checked` line, never an exception
  - `render(r: RunResult) -> str`: the terminal report, unmasked, local only
  - `result_json(r: RunResult) -> dict`: masked (`<10`), no keys or student
    values, for `src/cube/match/results/<key>.json`
  - `validated(r: RunResult) -> bool`: no unexplained difference anywhere, no
    formula to reconfirm, served gaps only where `lag_explains`, every step
    reached

- [ ] **Step 1: Write the failing tests** with fake `Cube` and `Warehouse`:
  - `test_steps_1_and_2_finish_past_budget`
  - `test_sheet_error_becomes_not_checked`
  - `test_result_json_masks_small_counts`: a rule count of 7 reads `"<10"`
  - `test_result_json_holds_no_cell_keys`
  - `test_validated_false_with_formula_to_reconfirm`
  - `test_report_names_unmapped_filters_as_cube_gaps`: "Cube can't filter by Has
    IEP"
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit**
      (`feat(cube-match): budgeted run, report and result file`)

### Task 12: Setup

**Files:**

- Create: `scripts/cube_match/setup_sheets.py`,
  `tests/scripts/cube_match/test_setup_sheets.py`

**Interfaces:**

- Consumes: `Tableau`, `Warehouse`, `Dashboard`, `SheetInfo`
- Produces:
  - `@dataclass class SheetSetup: sheet: str; exports: int; matched: bool; mismatches: list[str]`
  - `setup(d: Dashboard, tbl: Tableau, wh: Warehouse, extra: int = 3, seed: int | None = None) -> list[SheetSetup]`:
    one `publish_copy` for every sheet; per sheet, exports the default state
    plus up to `extra` non-default values of mapped filters, and checks
    `sheet.sql` reproduces each export at the sheet's decimals; a session that
    ends twice marks the sheet "not set up" and continues

- [ ] **Step 1: Write the failing tests** with fakes:
  - `test_one_copy_published_for_all_sheets`
  - `test_non_default_filter_values_are_exported`
  - `test_fixed_lod_style_mismatch_is_reported_on_that_filter_value`: the
    default export matches, the filtered one does not; `mismatches` names the
    filter value
  - `test_session_end_marks_sheet_not_set_up`
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit**
      (`feat(cube-match): setup checks each sheet's SQL against Tableau`)

### Task 13: Publish and the command line

**Files:**

- Create: `scripts/cube_match/publish.py`, `scripts/cube_match/cli.py`,
  `scripts/cube_match/__main__.py`
- Create: `tests/scripts/cube_match/test_publish.py`,
  `tests/scripts/cube_match/test_cli.py`

**Interfaces:**

- Consumes: everything above
- Produces:
  - `docs_page(d: Dashboard, result: dict) -> str`: markdown: validated or not,
    date, confidence line, differences on purpose (deliberate rules), fixes in
    progress, questions waiting on the domain owner (by role)
  - `ai_context(d: Dashboard) -> dict[str, str]`: per Cube member, one sentence
    per deliberate rule ("Differs from <dashboard> on purpose: ...")
  - `asana_text(d: Dashboard, result: dict) -> str`: the confidence line and the
    result date, for Claude to post
  - `main(argv: list[str]) -> int` with subcommands:
    - `members --out <path>`
    - `workbook <twb path>`: prints `SheetInfo` as JSON
    - `setup <dashboard file>`
    - `check <dashboard file> [--target production|<branch>] [--budget 900]`:
      prints the report; writes the result JSON only for `production`
    - `publish <dashboard file>`: writes `docs/cube-match/<key>.md`, prints
      `ai_context` drafts and the Asana text
  - Exit code 0 whenever a report printed, validated or not

- [ ] **Step 1: Write the failing tests**:
  - `test_docs_page_lists_owner_questions_by_role`
  - `test_ai_context_only_from_deliberate_rules`
  - `test_check_on_branch_writes_no_result_file`
  - `test_check_exits_0_when_not_validated`
- [ ] **Step 2: Run, confirm failure**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run, confirm pass**
- [ ] **Step 5: Commit** (`feat(cube-match): publish outputs and command line`)

### Task 14: Skill, folder and docs

**Files:**

- Create: `.claude/skills/cube-match/SKILL.md`, `src/cube/match/README.md`,
  `src/cube/match/results/.gitkeep`, `docs/guides/cube-match.md`,
  `docs/cube-match/index.md`
- Modify: `mkdocs.yml` (nav: the guide under Guides, `Cube match` index),
  `scripts/CLAUDE.md` (catalog row for `cube_match/`)

The skill, in this order and under about 250 lines:

1. When to use it, and what "validated" means (2 parts, from the spec).
2. Running a command: the throwaway runner in the main checkout for `members`,
   `setup` and `check`; `uv run python -m scripts.cube_match` for `workbook` and
   `publish`.
3. Setup: read the workbook, copy the builder's sheet map from the build issue,
   draft each sheet's SQL, Cube query and formula pairs, confirm with the
   analyst, run `setup`, fix any sheet SQL that does not reproduce an export.
4. A run: `check`, then walk the analyst through the report one cluster at a
   time, in plain questions ("every rate at KURA is 2 points low; the drill
   shows 12 students only on the dashboard, all self-contained; deliberate, or a
   dashboard fix?").
5. Rules: draft each as a filter with an expected range; the analyst says yes,
   edits, or picks a kind.
6. Owner questions: an Asana approval under the dashboard's decisions task, line
   2 starting `Rule`; ask the analyst who in the owner's role approves.
7. End of session: one PR with the dashboard file and, for production, the
   result file; then `publish`, and the `ai_context` PR after it merges.
8. Privacy: report rows and drill keys stay local; anything posted is masked.

- [ ] **Step 1: Write the files**
- [ ] **Step 2: Lint**
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
      from the worktree; fix findings
- [ ] **Step 3: `uv run mkdocs build --strict 2>&1 | tail -n 5`** passes
- [ ] **Step 4: Commit** (`docs(cube-match): skill, guide and folder`)

### Task 15: Literacy, end to end (credentialed)

**Files:**

- Create: `src/cube/match/lit_dashboard.yml`,
  `src/cube/match/results/lit_dashboard.json`,
  `docs/cube-match/lit_dashboard.md`

Follow the skill with the analyst. The old Literacy validation files may be read
for ideas; nothing is copied wholesale.

- [ ] **Step 1: Setup** every published Literacy sheet; every sheet either
      reproduces its exports or has a `skip` line
- [ ] **Step 2: `check --target production`** finishes in under 15 minutes
      (record seconds and bytes from the report)
- [ ] **Step 3: Rules** drafted and confirmed with the analyst for each cluster;
      owner questions sent as Asana approvals with the analyst's OK
- [ ] **Step 4: Second analyst** runs `check` from the skill alone; note any
      point they needed help, and fix the skill
- [ ] **Step 5: `publish`**, then one PR with the dashboard file, the result
      file and the docs page (`Refs #6859`)

### Task 16: DDI, end to end (credentialed)

Same steps as Task 15 for `src/cube/match/ddi_suite.yml`. Done when the run
finishes in under 15 minutes against production.
