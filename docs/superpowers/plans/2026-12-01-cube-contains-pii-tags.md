# Cube `contains_pii` Tags Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every Cube dimension and measure carries `meta.contains_pii`, synced
from explicit dbt tags on the marts Cube reads, with CI that fails on a missing
or stale tag.

**Architecture:** Tag every column of the 23 Cube-read marts in dbt properties
YAML. Extend `scripts/sync_cube_descriptions.py` with a PII pass that copies
column tags onto direct dimensions, derives tags for expression dimensions, tags
aggregate measures `false`, and copies tags onto view `includes` overrides. A
new test file and workflow enforce coverage and sync.

**Tech Stack:** dbt properties YAML, Cube YAML, Python 3.13 (PEP 723 script,
`ruamel.yaml`, `pyyaml`), pytest, Node (Cube schema compiler via
`src/cube/compile-meta.js`), GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-01-cube-contains-pii-tags-design.md`,
including its _Revision 2026-12-01_ section.

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-cube-contains-pii-tags`.
  Every `git` call uses `git -C <worktree>`; every file path is absolute under
  it. Never `cd` to the main checkout.
- Always `uv run`; never bare `python`, `dbt`, or `pytest`. The sync script and
  its tests need `--with ruamel.yaml`.
- Key name is `contains_pii`, value a YAML boolean (`true`/`false`), never a
  string. dbt form: column-level `config: meta: contains_pii:`.
- PII = tiers 1–3 of `.claude/rules/ferpa-pii.md`, plus the spec's two
  decisions: directory-type student fields are `true` on student-grain marts;
  staff columns follow the spec's staff split. A column that fits no rule is
  `true`, and the PR body names it.
- Aggregate measure types: `count`, `count_distinct`, `count_distinct_approx`,
  `sum`, `avg`, `min`, `max`, `number`. `string`, `time`, `boolean` measures
  need a hand tag.
- Access policies, `member_masking`, and `mask` do not change.
- No PII values in commits, PR text, or issue comments: column names only.
- Before each push:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
  from the worktree; fix lint, leave formatting to the commit hook.
- Stage named files only (`git add <paths>`), never `-A`.

## Review Focus

- A view member reached through a role cube (`staff_lead_teacher`, which
  `extends: staff` and defines no dimensions) must take `staff`'s tag. Test:
  Task 5, `test_view_override_follows_extends`.
- An expression that references a same-cube member as `{member}` (no dot) must
  resolve through that member's tag, not be read as unresolved. Test: Task 5,
  `test_expression_same_cube_member_ref`.
- A dbt tag written as top-level column `meta.contains_pii` (not under
  `config:`) or as a string (`"true"`) must count as untagged, so the sync
  errors instead of guessing. Test: Task 1,
  `test_load_pii_tags_ignores_top_level_meta_and_strings`.
- `--check` must report drift without writing files, since the repo test runs it
  against the working tree. Test: Task 4, `test_check_mode_does_not_write`.
- A second sync run must produce no diff (ruamel round-trip of folded
  `ai_context`). Test: Task 4, `test_pii_pass_is_idempotent`.

---

### Task 1: dbt tag loader, mart coverage test, reference marts

**Files:**

- Modify: `scripts/sync_cube_descriptions.py`
- Create: `tests/cube/test_cube_pii_tags.py`
- Modify: `tests/test_sync_cube_descriptions.py`
- Modify (tags, all `false`): properties YAML for `dim_dates`, `dim_locations`,
  `dim_regions`, `dim_school_calendars`, `dim_terms`, `dim_course_sections`,
  `dim_courses`, `dim_assessment_administrations`, `dim_assessment_goals`,
  `dim_assessment_module_goal_rules`, `dim_assessments` under
  `src/dbt/kipptaf/models/marts/{dimensions,facts,bridges}/properties/`

**Interfaces:**

- Produces, in `scripts/sync_cube_descriptions.py`:
  - `_load_dbt_pii_tags(table: str, search_dirs=_DBT_MART_DIRS) -> dict[str, bool | None] | None`:
    every column of the model, mapped to `config.meta.contains_pii` when it is a
    `bool`, else `None`. Returns `None` when no YAML defines the model.
  - `_cube_read_marts(cube_dir: Path = _CUBE_MODEL_DIR) -> list[str]`: sorted
    distinct table names from every cube's `sql_table:` (via
    `_resolve_table_from_sql_table`).
- Produces, in `tests/cube/test_cube_pii_tags.py`: a `_load_script()` helper
  (same pattern as `tests/test_sync_cube_descriptions.py`, which
  `scripts/CLAUDE.md` documents).

- [ ] **Step 1: Write failing loader tests** in
      `tests/test_sync_cube_descriptions.py`, with dbt YAML written to
      `tmp_path`:
  - `test_load_pii_tags_reads_config_meta`: columns tagged `true`, `false`, and
    one untagged → `{"a": True, "b": False, "c": None}`.
  - `test_load_pii_tags_ignores_top_level_meta_and_strings`: a column with
    top-level `meta: {contains_pii: true}` and one with
    `config: {meta: {contains_pii: "true"}}` → both `None`.
  - `test_load_pii_tags_missing_model_returns_none`.
  - `test_cube_read_marts_lists_sql_tables`: two cube files in `tmp_path`, one
    with `sql_table: kipptaf_marts.dim_x`, one `extends:` with no `sql_table` →
    `["dim_x"]`.
- [ ] **Step 2: Run, expect FAIL** —
      `uv run --with ruamel.yaml pytest tests/test_sync_cube_descriptions.py -q -k "pii_tags or cube_read_marts"`
      → `AttributeError` on the missing functions.
- [ ] **Step 3: Implement both functions.** Reuse the file/model lookup loop
      from `_load_dbt_descriptions`.
- [ ] **Step 4: Run, expect PASS** (same command).
- [ ] **Step 5: Write the coverage test** in `tests/cube/test_cube_pii_tags.py`:
      `test_cube_read_mart_columns_are_tagged`, parametrized over
      `_cube_read_marts()`, asserting every value from
      `_load_dbt_pii_tags(mart)` is a `bool` and the model was found. The
      failure message lists the untagged column names.
- [ ] **Step 6: Run, expect 23 FAIL** —
      `uv run --with ruamel.yaml pytest tests/cube/test_cube_pii_tags.py -q`.
- [ ] **Step 7: Tag the 11 reference marts.** Read each properties file with
      Read first. Every column gets `contains_pii: false` (tier 6), keeping any
      existing `config.meta` keys.
- [ ] **Step 8: Run, expect 11 PASS, 12 FAIL** (same command).
- [ ] **Step 9: Commit** —
      `feat(dbt): tag reference marts read by Cube with contains_pii` plus the
      loader and tests.

### Task 2: Tag the staff marts

**Files:** properties YAML for `dim_staff`, `dim_staff_cube_access`,
`dim_staff_reporting_periods`, `dim_staff_work_history`.

- [ ] **Step 1: Tag every column** per the spec's _Decision: staff columns split
      by sensitivity_. `true`: names, the `staff_pii_scope` members in
      `src/cube/access.js` (`STAFF_SENSITIVE_SCOPE_BY_MEMBER`), employee numbers
      and school-facing ids, `work_email`, `google_email`,
      `active_directory_username`, any email on `dim_staff_cube_access`, hire,
      rehire, and termination dates, worker and assignment status. `false`:
      surrogate `*_key` columns, job title, department, location, business unit,
      reporting relationships other than names. Anything else: `true`, and note
      the column name for the PR body.
- [ ] **Step 2: Run, expect the 4 staff marts PASS** —
      `uv run --with ruamel.yaml pytest tests/cube/test_cube_pii_tags.py -q -k staff`.
- [ ] **Step 3: Commit** —
      `feat(dbt): tag staff marts read by Cube with contains_pii`.

### Task 3: Tag the student marts and check dbt CI cost

**Files:** properties YAML for `dim_students`, `dim_student_enrollments`,
`dim_student_enrollment_status`, `dim_student_section_enrollments`,
`fct_student_attendance_enrollment_daily`,
`fct_student_attendance_enrollment_periods`, `fct_student_subjects_annual`,
`fct_assessment_scores_enrollment_scoped`.

- [ ] **Step 1: Tag every column.** `true`: tiers 1–3, plus the spec's directory
      list (`grade_level`, `academic_year`, `graduation_year`,
      `year_in_network`, `enrollment_status`, `is_retained_year`, entry, exit,
      attendance, and test dates and date keys). `false`: surrogate `*_key`
      columns that are not dates, and reference columns copied onto the row that
      carry no student value (a course or section id). Keep the existing `true`
      tags.
- [ ] **Step 2: Run, expect all 23 PASS** —
      `uv run --with ruamel.yaml pytest tests/cube/test_cube_pii_tags.py -q`.
- [ ] **Step 3: Parse** —
      `uv run dbt parse --project-dir src/dbt/kipptaf --no-partial-parse 2>&1 | tail -n 5`
      → no errors.
- [ ] **Step 4: Check CI cost** —
      `uv run dbt ls --project-dir src/dbt/kipptaf --select state:modified --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`
      (invoke the `dbt-local-dev` skill first for the `--state` path rules).
      Record the count. If tagged marts show as modified, note it for the PR
      body; splitting the dbt tags into their own PR is the user's call, so stop
      and ask.
- [ ] **Step 5: Commit** —
      `feat(dbt): tag student marts read by Cube with contains_pii`.

### Task 4: Sync PII pass — direct dimensions, measures, check mode

**Files:**

- Modify: `scripts/sync_cube_descriptions.py`
- Modify: `tests/test_sync_cube_descriptions.py`
- Create: fixtures under `tests/fixtures/cube_yaml/pii/` as the tests need them

**Interfaces:**

- Consumes: `_load_dbt_pii_tags` (Task 1).
- Produces:
  - `AGGREGATE_MEASURE_TYPES: frozenset[str]` (the 8 types in Global
    Constraints).
  - `class UntaggedColumnError(ValueError)`, message naming mart and column.
  - `_resolve_tags(cubes: dict[str, dict], search_dirs) -> dict[str, dict[str, bool | None]]`:
    cube name → member name → tag, over dimensions and measures. Direct
    dimension: the dbt tag; untagged → `UntaggedColumnError`. Aggregate measure:
    `False`. Any other member: its existing hand tag, else `None`. `cubes` maps
    cube name → the round-trip-loaded cube mapping (`extends:` cubes included).
  - `_set_member_tag(member: dict, value: bool) -> bool`: puts `contains_pii` as
    the first key of the member's `meta:` (creating `meta:` as the member's last
    key when absent); returns whether anything changed.
  - `_patch_pii(cube_dir: Path, view_dir: Path, search_dirs, *, write: bool) -> list[Path]`:
    changed files; writes only when `write`.
  - `main()`: runs the description pass, then the PII pass. `--check` passes
    `write=False` to both and exits 1 on any change. `UntaggedColumnError` →
    message on stderr, exit 1. The description pass gains the same `write`
    parameter.

- [ ] **Step 1: Write failing tests**:
  - `test_pii_direct_dimension_takes_dbt_tag`: `true` and `false` columns land
    on their dimensions.
  - `test_pii_dbt_tag_overwrites_cube_tag`: a dimension hand-tagged `false`
    whose column is `true` ends `true`.
  - `test_pii_untagged_column_raises`: `UntaggedColumnError` naming the column.
  - `test_pii_aggregate_measure_is_false`: `count` and `number` measures →
    `false`; a `string` measure with no tag stays untagged.
  - `test_pii_tag_sits_beside_ai_context`: a dimension with
    `meta: {ai_context: ...}` keeps `ai_context` unchanged and gains
    `contains_pii`.
  - `test_check_mode_does_not_write`: with drift present, the check-mode call
    returns 1 and file bytes are unchanged.
  - `test_pii_pass_is_idempotent`: second `_patch_pii(..., write=True)` returns
    `[]` and the bytes match the first run's output.
- [ ] **Step 2: Run, expect FAIL** —
      `uv run --with ruamel.yaml pytest tests/test_sync_cube_descriptions.py -q -k pii`.
- [ ] **Step 3: Implement** the interfaces above. Expression dimensions keep
      their existing tag or `None` in this task.
- [ ] **Step 4: Run the whole file, expect PASS** —
      `uv run --with ruamel.yaml pytest tests/test_sync_cube_descriptions.py -q`
      (the 7 existing tests now pass too, with `ruamel.yaml` present).
- [ ] **Step 5: Commit** —
      `feat(cube): sync contains_pii onto direct dimensions and measures`.

### Task 5: Sync PII pass — expressions, `extends:`, view overrides

**Files:** same as Task 4.

**Interfaces:**

- Consumes: `_resolve_tags`, `_set_member_tag`, `_patch_pii` (Task 4).
- Produces:
  - `_expression_refs(sql: str, cube_name: str, columns: set[str]) -> tuple[set[str], set[tuple[str, str]]]`:
    dbt columns read (`{CUBE}.col`, `` {CUBE}.`col` ``, and bare identifiers
    that are in `columns`) and member references (`{cube.member}`, and
    `{member}` as `(cube_name, member)`).
  - `_resolve_tags` extended: an expression dimension's tag is `True` if any
    reference is `True`, `False` if every reference is `False`, else its hand
    tag or `None`. A derivable tag overwrites a hand tag. Member lookups follow
    `extends:` to the parent cube. Resolve to a fixed point; a reference cycle
    raises `ValueError` naming the members.
  - `_patch_pii` extended: for each view `includes` entry that is a mapping with
    `meta:`, set `contains_pii` to the source member's tag. The source cube is
    the last `join_path` segment, followed through `extends:`.

- [ ] **Step 1: Write failing tests**:
  - `test_expression_refs_parses_all_forms`: `CAST(start_date AS TIMESTAMP)`,
    `` {CUBE}.`name` ``, `{dates.academic_year}`, `{_max_goal}` → the expected
    column and member sets; `TIMESTAMP` is not a column.
  - `test_expression_true_if_any_ref_true` and
    `test_expression_false_if_all_refs_false`.
  - `test_expression_cross_cube_ref`: `{other.flag}` takes `other.flag`'s tag
    regardless of file order.
  - `test_expression_same_cube_member_ref`: `{member}` resolves through that
    member's tag.
  - `test_expression_unresolved_keeps_hand_tag`: a literal-only expression keeps
    its hand tag, or stays untagged without one.
  - `test_expression_cycle_raises`.
  - `test_view_override_gets_source_tag`: an `includes` entry with
    `meta: {ai_context: ...}` gains `contains_pii` from its cube member.
  - `test_view_override_follows_extends`: the join path ends at a cube that
    `extends:` the tagged cube and defines no dimensions.
- [ ] **Step 2: Run, expect FAIL** —
      `uv run --with ruamel.yaml pytest tests/test_sync_cube_descriptions.py -q -k "expression or view_override"`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the whole file, expect PASS.**
- [ ] **Step 5: Commit** —
      `feat(cube): derive contains_pii for expressions and view overrides`.

### Task 6: Tag the Cube model and add the repo checks

**Files:**

- Modify: `src/cube/model/cubes/**/*.yml`, `src/cube/model/views/**/*.yml` (sync
  output plus hand tags)
- Modify: `tests/cube/test_cube_pii_tags.py`

**Interfaces:**

- Consumes: `main`, `_resolve_tags` (Tasks 4–5); `_staff_pii_scoped_members`,
  `_NEEDS_CUBE`, `_compile_model` from `tests/cube/test_cube_schema.py` (import
  them; do not copy).

- [ ] **Step 1: Write failing repo tests** in
      `tests/cube/test_cube_pii_tags.py`:
  - `test_every_cube_member_is_tagged`: every dimension and measure in
    `src/cube/model/cubes/**` has a `bool` `meta.contains_pii`; the message
    lists `cube.member` for each miss.
  - `test_sync_is_clean`: the script's `main(["--check"])` returns 0, run with
    the repo root as cwd.
  - `test_staff_pii_scope_members_are_true`: each `_staff_pii_scoped_members()`
    member is `true` on the `staff` cube.
  - `test_compiled_members_are_tagged` (`@_NEEDS_CUBE`): every dimension and
    measure in `_compile_model()` output has a `bool` under `meta.contains_pii`
    or `meta.containsPii` (spec revision).
- [ ] **Step 2: Run, expect FAIL** —
      `uv run --with ruamel.yaml pytest tests/cube/test_cube_pii_tags.py -q`.
- [ ] **Step 3: Run the sync** —
      `uv run --with ruamel.yaml scripts/sync_cube_descriptions.py 2>&1 | tail -n 20`.
- [ ] **Step 4: Hand-tag what remains.** `test_every_cube_member_is_tagged`
      lists it; expect `student_assessment_scores.grade_goal_status: false` and
      any expression with no resolvable reference. Each hand tag gets a one-line
      YAML comment saying why (`.claude/rules/comments.md`).
- [ ] **Step 5: Review the diff** — `git -C <worktree> diff --stat`, then spot
      check `students.yml`, `staff.yml`, and the 6 view overrides. The only
      changes are `meta.contains_pii` lines and new `meta:` blocks.
- [ ] **Step 6: Run, expect PASS** — install `src/cube/node_modules` first
      (`npm ci --prefix src/cube`) so the compile test runs, then
      `uv run --with ruamel.yaml pytest tests/cube/test_cube_schema.py tests/cube/test_cube_pii_tags.py tests/test_sync_cube_descriptions.py -q`
      → all pass, 0 skipped.
- [ ] **Step 7: Commit** —
      `feat(cube): tag every Cube member with contains_pii`.

### Task 7: CI workflow and docs

**Files:**

- Create: `.github/workflows/cube-model-check.yaml`
- Modify: `.claude/rules/cube-authoring.md`, `.claude/rules/ferpa-pii.md` (_Repo
  conventions that follow_), the docstring of
  `scripts/sync_cube_descriptions.py`

- [ ] **Step 1: Write the workflow.** Mirror
      `.github/workflows/dbt-standard.yaml` (SHA-pinned actions with version
      comment, `concurrency`, `permissions: contents: read`, dependabot skip).
      `paths:` exactly as spec section 5. Steps: checkout; `actions/setup-node`
      pinned by full SHA (look up the latest release with
      `mcp__github__get_latest_release`), `node-version: 24`, npm cache on
      `src/cube/package-lock.json`; `npm ci --prefix src/cube`; setup-uv as in
      `dbt-standard.yaml`; then
      `uv run --with ruamel.yaml pytest tests/cube/test_cube_schema.py tests/cube/test_cube_pii_tags.py tests/test_sync_cube_descriptions.py -q`.
- [ ] **Step 2: Docs.** One line each, stating behavior only
      (`.claude/rules/claude-md-editing.md`):
  - `cube-authoring.md`: a new dimension or measure needs `meta.contains_pii`;
    run `uv run --with ruamel.yaml scripts/sync_cube_descriptions.py` after
    adding a dimension or a mart column; a view override serves it as
    `containsPii`.
  - `ferpa-pii.md`: a mart Cube reads tags every column `true` or `false`.
  - Script docstring: it syncs descriptions and `contains_pii`.
- [ ] **Step 3: Lint** —
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix .github/workflows/cube-model-check.yaml .claude/rules/cube-authoring.md .claude/rules/ferpa-pii.md </dev/null`.
- [ ] **Step 4: Commit** —
      `ci(cube): check contains_pii coverage and sync on PRs`.

### Task 8: Open the PR and prove the gate

- [ ] **Step 1: Lint everything the branch changed** — the trunk command over
      `git -C <worktree> diff --name-only origin/main...HEAD`.
- [ ] **Step 2: Push and open the PR** from `.github/pull_request_template.md`,
      `Closes #6538`. The body lists any column tagged by the "fits no rule"
      default, by name only, and the Task 3 Step 4 `state:modified` result.
- [ ] **Step 3: Confirm `cube-model-check` passes** —
      `gh pr checks <n> --json name,bucket,state`.
- [ ] **Step 4: Prove it fails.** Push a commit deleting one `contains_pii` line
      from a cube file; confirm `cube-model-check` fails; push `git revert` of
      that commit; confirm it passes.
