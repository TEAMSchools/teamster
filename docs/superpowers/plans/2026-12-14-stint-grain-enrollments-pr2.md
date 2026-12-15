# Stint-Grain Enrollments (PR 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Make `pct_students_at_level` plan when sliced by any stint-grain
status field, and give every stint-grain attribute 1 home,
`dim_student_enrollments`, by retiring `dim_student_enrollment_status`.

**Architecture:** A narrow stint model holds only what defines a stint. The
status dims' span logic moves into domain span intermediates that read the
narrow model instead of the wide roster, and a `_rollup` intermediate collapses
the spans to 1 row per stint. `dim_student_enrollments` joins the rollup.
Homeroom moves to the section-enrollment path in Cube. A cost gate between the
build and the merge decides whether the merge ships or the fallback does.

**Tech Stack:** dbt (BigQuery), Cube YAML, pytest Cube schema tests.

**Spec:** `docs/superpowers/specs/2026-12-14-stint-grain-enrollments-design.md`
(PR 2 section).

**Worktree:**
`/workspaces/teamster/.claude/worktrees/cbini/fix/claude-stint-grain-enrollments-pr2`
(branch `cbini/fix/claude-stint-grain-enrollments-pr2`, not linked to #6723).
Run every command from it; use `git -C <worktree>` and `uv run`.

## Global Constraints

- New model names: `int_students__enrollment_stints` (narrow stint model);
  `int_students__ell_status`, `int_students__iep_status`,
  `int_students__meal_eligibility_status`, `int_students__bucket_status` (span
  intermediates); `int_students__enrollment_status_rollup` (rollup). All in
  `src/dbt/kipptaf/models/students/intermediate/`, views, no contract.
- No status rule changes: IEP latest span, the Oct 15 meal rule, bucket latest
  span with the Bucket 4 default (`academic_year >= 2025`, `grade_level != 99`),
  ELL, and the false normalization keep their current behavior.
- No surrogate key changes. `student_enrollment_key` keeps its 4 inputs.
- No materialization changes. Every mart stays a view.
- Every mart's columns, keys and values stay the same, except
  `dim_student_enrollment_status`, which is deleted in Task 6.
- Cube public member names in every view stay the same.
- `is_504` keeps its PR 1 source (the roster flag). Miami's unset `is_504` keeps
  reading false (Charlie, 2026-12-14: preserve existing behavior). The rollup
  never reads 504 plans.
- New and moved columns copy their current `contains_pii` tags. Moved Cube
  members keep their description, `ai_context` and `contains_pii`; dbt and Cube
  descriptions stay identical (TWINS in `tests/cube/test_cube_schema.py`).
- A5: each row pick that moves into an intermediate gets a `standard_exempt`
  entry with the `sha:` that `scripts/check_dbt_standard.py` prints. Example:
  `int_assessments__course_enrollments.yml`.
- Retiring a model deletes its files and leaves the prod relation; no `drop`.
- Invoke the `dbt-local-dev` skill before the first dbt command. Every
  `dbt build` below adds
  `--project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`,
  written `<DEV>` below.
- Commits and the PR body say `Refs #6723`, never `Closes`.

## Plan-level decisions (Charlie reviews at plan approval)

- `dim_student_504_status` is out of scope. No Cube cube reads it and it is not
  on the status path; its only reader is `rpt_powerschool__autocomm_students`.
  It keeps reading the roster. Task 6 drops its stale line from
  `models/exposures/cube.yml`. Retiring it (the extract reads
  `int_students__section_504_plans` directly) is a separate change.
- The roster does not select from the narrow model. It keeps its own source
  reads for enrichment and inner-joins the narrow model for the window columns,
  with an `equal_rowcount` test, so the 2 cannot disagree on which stints exist.
  Rebuilding the roster on top of the narrow model would move ~400 lines of
  enrichment for no cost benefit: the cost target is the status path.
- `int_students__student_enrollment_union` is not the narrow model. It is
  disabled, reads `int_powerschool__student_enrollment_union` rather than the
  roster's sources, and deduplicates to a coarser key, so reusing it would
  change which stints exist.
- Homeroom section number and name come from `dim_course_sections` (which holds
  PowerSchool and Focus sections) through the stint's current homeroom section.
  `homeroom_section_number` reads `identifier`; `homeroom_name` reads a new
  section-grain column, `section_label`. The label drops today's teacher-name
  fallback: a section has no single teacher in this model, and in 2026 the
  fallback fires on 8 Miami stints and 0 in New Jersey. Pending the domain
  owner's OK; the teacher stays available as `staff_homeroom_teacher_*`.

## Review Focus

1. NJ graduate placeholders (`grade_level = 99`, null `entrydate`) stay in the
   narrow model and the roster, and still get no status rows. Pinned by Task 1's
   `equal_rowcount` and null-safe join test.
2. A stint with no status span gets today's defaults, including Bucket 4 for
   `academic_year >= 2025` and `grade_level != 99`. Pinned by the moved bucket
   unit test in Task 3.
3. A student with 2 stints in 1 year gets each stint's own status, not the
   year's. Pinned by Task 3's rollup unit test.
4. Miami meal eligibility: invalid lunch codes (`""`, `NoD`, `1`, `2`) read
   null. Pinned by Task 2's meal unit test.
5. Homeroom: a student with 2 homerooms may show a different one (2026: 31 Miami
   stints, 7 in New Jersey), a stint with no current homeroom section reads
   null, and a section number with no letters reads null instead of the
   teacher's name. Counted by region in Task 7's parity query.

---

### Task 1: Narrow stint model; roster reads it

**Files:**

- Create: `models/students/intermediate/int_students__enrollment_stints.sql`
- Create:
  `models/students/intermediate/properties/int_students__enrollment_stints.yml`
- Modify: `models/students/intermediate/int_students__student_enrollments.sql`
- Modify:
  `models/students/intermediate/properties/int_students__student_enrollments.yml`

(Paths under `src/dbt/kipptaf/` here and below.)

**Interfaces:**

- Produces `int_students__enrollment_stints`, 1 row per roster stint, columns:
  `_dbt_source_relation`, `_dbt_source_project`, `region`, `student_number`,
  `studentid`, `students_dcid` (PS only, null for Focus), `schoolid`,
  `grade_level`, `academic_year`, `entrydate`, `exitdate`, `last_enrolled_date`,
  `school_last_in_session_date`, `enrolled_window_start_date`,
  `enrolled_window_end_date`. Tasks 2 and 3 read these names.
- Row set: the 3 `base_powerschool__student_enrollments` sources unioned with
  `int_focus__student_enrollment_roster`, conformed exactly as the roster's
  `powerschool_conformed` and `focus_conformed` key columns are today (Focus:
  `network_student_number`, `ps_schoolid`, `startdate`,
  `exitdate as last_enrolled_date`; PS:
  `last_enrolled_date = date_sub(exitdate_clipped, interval 1 day)`). Window
  columns move here from the roster's `school_year_bounds` and `stint_windows`
  CTEs.
- If a later task needs another roster column, add it here only if it is a stint
  input; otherwise read it from its source, and ledger a ruling.

- [ ] **Step 1: Write the tests in `int_students__enrollment_stints.yml`**:
      `unique_combination_of_columns` on (`student_number`, `academic_year`,
      `schoolid`, `entrydate`), the roster's grain, `severity: error`; and on
      the roster's yml, `dbt_utils.equal_rowcount` against
      `ref('int_students__enrollment_stints')`, `severity: error`.

- [ ] **Step 2: Run them and confirm failure**

  Run: `uv run dbt build --select int_students__enrollment_stints <DEV>`
  Expected: compilation error, model missing.

- [ ] **Step 3: Write `int_students__enrollment_stints.sql`** from the roster's
      `union_relations`, `focus_school_year_end`, the Focus key columns,
      `powerschool_conformed`, `school_year_bounds` and `stint_windows` logic,
      keeping only the interface columns. No address, attribute, advisory or
      year-grain joins.

- [ ] **Step 4: Point the roster at it.** Delete `school_year_bounds` and
      `stint_windows` from `int_students__student_enrollments.sql`; inner-join
      `int_students__enrollment_stints` in the final select on `student_number`,
      `_dbt_source_project`, `academic_year`, `schoolid` and `entrydate`,
      null-safe on `entrydate` (grade 99), and take the 3 window columns from
      it. The roster's output columns do not change.

- [ ] **Step 5: Build and test both, plus a direct child**

  Run:
  `uv run dbt build --select int_students__enrollment_stints int_students__student_enrollments dim_student_enrollments <DEV>`
  Expected: PASS, including `equal_rowcount`, both uniqueness tests and
  `test_student_enrollments_literal_end`.

- [ ] **Step 6: Value parity against prod.** With `execute_sql_readonly`,
      compare the dev roster to prod `int_students__student_enrollments` on the
      grain: row count and the 3 window columns. Expected: equal counts, 0 value
      diffs.

- [ ] **Step 7: Commit**
      `refactor(dbt): add int_students__enrollment_stints as the stint spine`
      (body: `Refs #6723`).

### Task 2: Span intermediates; status dims read them

**Files:**

- Create, each with a properties yml: `int_students__ell_status`,
  `int_students__iep_status`, `int_students__meal_eligibility_status`,
  `int_students__bucket_status`
- Modify:
  `models/marts/dimensions/dim_student_{ell,iep,meal_eligibility,bucket}_status.sql`
  and their properties files
- Modify: `models/marts/dimensions/dim_student_section_enrollments.sql`
- Modify: `standard-baseline.tsv` (lines the check reports stale)

**Interfaces:**

- Consumes: `int_students__enrollment_stints` (Task 1).
- Produces 4 span intermediates whose columns and rows equal today's matching
  dim. Task 3 reads them. Each dim becomes
  `select <columns> from {{ ref('int_students__<x>_status') }}`.

- [ ] **Step 1: Move the bucket unit test.** Move
      `unit_dim_student_bucket_status` to `int_students__bucket_status.yml` as
      `unit_int_students__bucket_status`, its roster given replaced by
      `int_students__enrollment_stints` with the same rows.

- [ ] **Step 2: Write the Miami meal unit test**
      `unit_int_students__meal_eligibility_status_miami`: 3 Miami stints with
      lunch codes `NoD`, null and `F`. Expect the `NoD` row to equal the null
      row (today's `'Unknown'` path) and `F` to pass through.

- [ ] **Step 3: Run both, confirm failure**

  Run:
  `uv run dbt test --select "int_students__bucket_status int_students__meal_eligibility_status,test_type:unit" <DEV>`
  Expected: compilation error, models missing.

- [ ] **Step 4: Create the 4 span intermediates** by moving each dim's SQL,
      replacing its `int_students__student_enrollments` read with
      `int_students__enrollment_stints`. The Miami meal leg reads `lunchstatus`
      from `int_focus__students` on the roster's `focus_students` join keys and
      applies the roster's invalid-code rule (`["", "NoD", "1", "2"]` → null).
      Each yml: span-grain uniqueness copied from the dim, column entries copied
      from the dim with their `contains_pii` tags.

- [ ] **Step 5: Thin the 4 dims** to reads of their span intermediate. The
      singular `no_overlapping_spans` tests stay on the dims.

- [ ] **Step 6: Switch the input** of the `student_enrollments` CTE of
      `dim_student_section_enrollments` to `int_students__enrollment_stints`.

- [ ] **Step 7: Clear the baseline.** Run
      `uv run dbt parse --project-dir src/dbt/kipptaf --profiles-dir src/dbt/kipptaf && git -C <worktree> diff -U0 --no-renames origin/main...HEAD > <scratchpad>/pr.diff && uv run python scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratchpad>/pr.diff`
      (from the worktree root). Delete each `standard-baseline.tsv` line it
      reports stale (expect lines 78-81), and add any A5 `standard_exempt`
      entries it asks for. Expected after: exit 0.

- [ ] **Step 8: Build**

  Run:
  `uv run dbt build --select int_students__ell_status int_students__iep_status int_students__meal_eligibility_status int_students__bucket_status dim_student_ell_status dim_student_iep_status dim_student_meal_eligibility_status dim_student_bucket_status dim_student_section_enrollments <DEV>`.
  Expected: PASS, both unit tests from Steps 1-2 included.

- [ ] **Step 9: Parity.** For each of the 5 dims, `except distinct` both ways
      between dev and prod. Expected: 0 rows each way.

- [ ] **Step 10: Commit**
      `refactor(dbt): move status span logic into domain intermediates`.

### Task 3: Rollup intermediate

**Files:**

- Create:
  `models/students/intermediate/int_students__enrollment_status_rollup.sql` and
  its properties yml
- Modify: `models/marts/dimensions/dim_student_enrollment_status.sql` and its
  properties yml

**Interfaces:**

- Consumes: the 4 span intermediates (Task 2),
  `int_students__enrollment_stints`.
- Produces `int_students__enrollment_status_rollup`, 1 row per stint keyed on
  `student_enrollment_key`, with `iep_classification`, `special_education_code`,
  `special_education_name`, `special_education_placement`, `meal_eligibility`,
  `is_ell`, `is_iep`, `is_meal_eligible`, `ela_bucket`, `math_bucket`. Values
  equal today's status dim. Tasks 4 and 5 read these names.

- [ ] **Step 1: Move `unit_dim_student_enrollment_status_buckets`** to the
      rollup yml as `unit_int_students__enrollment_status_rollup_buckets`, its
      givens repointed to the span intermediates and the narrow model.

- [ ] **Step 2: Write
      `unit_int_students__enrollment_status_rollup_two_stints`**: 1 student, 2
      stints in 2025 (2025-09-02 to 2025-12-19, then 2026-01-05, open), an IEP
      span covering only the second; expect `is_iep` false on the first stint
      and true on the second.

- [ ] **Step 3: Run both, confirm failure** with
      `uv run dbt test --select "int_students__enrollment_status_rollup,test_type:unit" <DEV>`.
      Expected: compilation error, model missing.

- [ ] **Step 4: Write the rollup** from the status dim's `ell`, `iep_ranked`,
      `iep`, `meal_*` and bucket CTEs, reading each span intermediate once (1
      ranked read per status). Uniqueness test on `student_enrollment_key`,
      `severity: error`. A5 exemptions for the IEP and bucket picks via the Task
      2 Step 7 check.

- [ ] **Step 5: Thin the status dim** to the rollup plus its existing homeroom
      read. This is also the fallback shape if Task 5's gate fails.

- [ ] **Step 6: Build, test and compare**

  Run:
  `uv run dbt build --select int_students__enrollment_status_rollup dim_student_enrollment_status <DEV>`
  Expected: PASS. Then `except distinct` both ways, dev vs prod status dim: 0
  rows.

- [ ] **Step 7: Commit**
      `refactor(dbt): move the per-stint status collapse into a rollup`.

### Task 4: Homeroom on the section path

**Files:**

- Modify: `models/marts/dimensions/dim_course_sections.sql` and its yml
- Create: `src/cube/model/cubes/courses/homeroom_course_section.yml`
- Modify: `src/cube/model/cubes/students/student_homeroom_section.yml` (join)
- Modify: the scores and expectations views' include lists (`homeroom_name`,
  `homeroom_section_number`)
- Modify: `dim_student_enrollment_status.{sql,yml}` (drop homeroom and its unit
  test `unit_dim_student_enrollment_status_homeroom`)
- Modify: `tests/cube/test_cube_schema.py` TWINS for the 2 members

**Interfaces:**

- Produces `dim_course_sections.section_label` (string):
  `nullif(regexp_extract(identifier, r'(\D+)'), '')` for PowerSchool rows, and
  `identifier` for Focus rows (the `focus_conformed` branch of
  `int_students__course_sections`, told apart by `_dbt_source_relation`). No
  teacher name. Proposed `contains_pii: false`, like `identifier`.
- Produces `homeroom_course_section`, a fresh
  `sql_table: kipptaf_marts.dim_course_sections` cube (`public: false`), joined
  many_to_one from `student_homeroom_section` on `course_section_key`, with
  members `homeroom_section_number` (sql `identifier`) and `homeroom_name` (sql
  `section_label`), keeping the status cube's descriptions and `ai_context`,
  with the description's teacher-fallback sentence removed.

- [ ] **Step 1: Write the unit test** `unit_dim_course_sections_section_label`:
      PS `5A` → `A`; PS `12` → null; Focus `HR-Smith` → `HR-Smith`; Focus `6B` →
      `6B`.

- [ ] **Step 2: Run it, confirm failure**
      (`uv run dbt test --select "dim_course_sections,test_type:unit" <DEV>`).

- [ ] **Step 3: Add `section_label`** to `dim_course_sections.sql` and its yml.

- [ ] **Step 4: Add the Cube cube and join**; move the 2 view includes from the
      `student_enrollment_status` join path to
      `...student_homeroom_section.homeroom_course_section`; set TWINS to
      `("homeroom_course_section", "homeroom_name"): ("dim_course_sections", "section_label")`
      and the same for `homeroom_section_number` / `identifier`, aligning the
      dbt descriptions if TWINS requires it.

- [ ] **Step 5: Drop homeroom from the status dim**, its yml and its unit test.

- [ ] **Step 6: Run dbt and Cube tests**

  Run:
  `uv run dbt build --select dim_course_sections dim_student_enrollment_status <DEV>`
  and
  `npm ci --prefix src/cube 2>&1 | tail -n 3 && uv run --with ruamel.yaml pytest tests/cube/test_cube_schema.py tests/cube/test_cube_pii_tags.py tests/test_sync_cube_descriptions.py -q -rs 2>&1 | tail -n 15 && uv run --with ruamel.yaml scripts/sync_cube_descriptions.py --check`
  Expected: all PASS, no drift.

- [ ] **Step 7: Commit** `fix(cube): read homeroom from the homeroom section`.

### Task 5: Merge and cost gate

**Files:**

- Modify: `models/marts/dimensions/dim_student_enrollments.sql` and its yml

**Interfaces:**

- Consumes: the rollup (Task 3).
- Produces: the 10 rollup columns on `dim_student_enrollments`, same names,
  descriptions and tags as on the status dim. Task 6 repoints Cube to them.

- [ ] **Step 1: Write the unit test** `test_student_enrollments_status_columns`:
      2 stints, 1 with a rollup row (`is_iep` true, `ela_bucket` `Bucket 1`), 1
      without; expect the values on the first and the status dim's no-row
      defaults on the second. Run it; expected FAIL (columns missing).

- [ ] **Step 2: Left-join the rollup** on `student_enrollment_key` and add the
      10 columns and yml entries. Build:
      `uv run dbt build --select int_students__enrollment_status_rollup dim_student_enrollments <DEV>`.
      Expected: PASS.

- [ ] **Step 3: Cost gate.** Take Cube's SQL (`mcp__claude_ai_Cube__sql`) for
      each query below, rewrite its tables to the dev relations with the merged
      shape (status members read from dev `dim_student_enrollments`, homeroom
      from dev `dim_course_sections`), and dry-run each with
      `execute_sql_readonly` (`dryRun: true`):

  - `pct_students_at_level` by `mastery_level`
  - the same, sliced by `is_iep`, `meal_eligibility`, `ela_bucket`, and
    `homeroom_name`
  - the multi-stage measure of `student_attendance_enrollment_daily_view` and of
    `student_attendance_enrollment_periods_view`

  Expected: all 7 plan. Save the SQL and results under the plan's workspace.

- [ ] **Step 4a (gate passes): Commit**
      `fix(dbt): carry stint status columns on dim_student_enrollments`, and go
      to Task 6.

- [ ] **Step 4b (any query fails): Fallback.** Revert Steps 1-2
      (`git -C <worktree> checkout -- <the 2 files>`), ledger the failing
      queries, skip Task 6, and go to Task 7 with the status dim kept as the
      thin rollup read from Task 3. Say so in the PR body.

### Task 6: Repoint Cube and retire `dim_student_enrollment_status`

Only if Task 5's gate passed.

**Files:**

- Modify: `src/cube/model/cubes/students/student_school_enrollments.yml` (add
  the 10 members; delete the `student_enrollment_status` join)
- Delete: `src/cube/model/cubes/students/student_enrollment_status.yml`
- Modify: `student_assessment_scores.yml` (bucket CASE at the
  `{student_enrollment_status.*_bucket}` refs; `is_iep` in the
  `proficiency_rollup` pre-aggregation), `student_assessments.yml` (the
  description naming `dim_student_enrollment_status.ela_bucket`)
- Modify: the 5 views that include from the `student_enrollment_status` join
  path (attendance daily, attendance periods, section enrollments, expectations,
  scores)
- Modify: `tests/cube/test_cube_schema.py` TWINS,
  `tests/cube/fixtures/cube_sql_response.json` where it names the status cube
- Modify: `models/exposures/cube.yml` (drop the `ref`s to the status dim and
  `dim_student_504_status`, which no cube reads)
- Delete: `models/marts/dimensions/dim_student_enrollment_status.sql` and its
  yml

**Interfaces:**

- Consumes: the 10 columns on `dim_student_enrollments` (Task 5).
- Produces: the same 10 public member names in every view, now from
  `student_school_enrollments`.

- [ ] **Step 1: Repoint TWINS first** to
      `("student_school_enrollments", c): ("dim_student_enrollments", c)` and
      run the Cube tests from Task 4 Step 6. Expected: FAIL (members missing).

- [ ] **Step 2: Move the 10 member blocks verbatim**, repoint every reference
      above, and move each view include to the `student_school_enrollments`
      list. Check each view's `prefix` on both paths before moving.

- [ ] **Step 3: Delete the status cube, dim, yml and exposure entry.**
      `rg -n "student_enrollment_status" src tests --glob '!*.json'` returns
      nothing outside `docs/`.

- [ ] **Step 4: Run Cube tests** (Task 4 Step 6 command) and
      `uv run dbt build --select dim_student_enrollments+ <DEV>`. Expected: all
      PASS; the 3 `rpt_tableau__enrollment_*` models build.

- [ ] **Step 5: Commit**
      `fix(cube): read stint status from student_school_enrollments` and
      `refactor(dbt): retire dim_student_enrollment_status`.

### Task 7: Parity, validation suite, lint

**Files:**

- Modify: `src/cube/validation/ddi_suite.yml`
  (`pct_students_at_level__dki_bars`, `__dki_standards_bars`: `confirmed: true`)

- [ ] **Step 1: Parity.** Compare dev `dim_student_enrollments` status columns
      (or the fallback status dim) to prod `dim_student_enrollment_status` by
      `student_enrollment_key`. Expected: 0 diffs on the 10 status columns. For
      homeroom, compare dev section-path `homeroom_name` and
      `homeroom_section_number` to prod, and report diff counts by region for
      the domain owner. Post no values.

- [ ] **Step 2: Flip the 2 `ddi_suite.yml` entries to `confirmed: true`.**

- [ ] **Step 3: Layer check** (Task 2 Step 7 command). Expected: exit 0.

- [ ] **Step 4: Lint**
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed files> </dev/null 2>&1 | tail -n 20`.
      Expected: no findings.

- [ ] **Step 5: Commit**
      `test(cube): confirm the pct_students_at_level dki comparisons`.

## After merge (not a task)

- Cube `load` of `pct_students_at_level` by `mastery_level` and by each sliced
  field returns rows.
- Before merge: the domain owner confirms the homeroom pick rule and dropping
  the teacher-name fallback (Task 7 parity counts attached); Compliance confirms
  `section_label` and the 2 homeroom Cube members as `contains_pii: false`
  (today `true` on the status dim).
