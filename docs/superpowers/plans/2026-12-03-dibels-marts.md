# DIBELS Marts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put DIBELS benchmark expectations, the expected measures per round,
and the frozen BM goal counts into kipptaf marts, so Cube (PR 4, #6567) can
count Tested, Round Incomplete and Not Tested without a new dbt model.

**Architecture:** Expectations come from
`int_assessments__benchmark_expected_tests`. Each expectation takes its section
from `int_assessments__resolved_section_enrollments`, the same resolver the
scores fact uses, so expected and tested rows share a section. Two new marts sit
beside the bridges: an expected-measures dimension and a goals fact over the
frozen BM Goals sheet. The dashboard's Benchmark branch moves to the resolver's
section too.

**Tech Stack:** dbt (BigQuery), kipptaf project.

**Spec:** `docs/superpowers/specs/2026-12-02-dibels-benchmark-cube-design.md`,
sections _PR 3: DIBELS in Cube_ and _Revision (2026-12-03)_ → _PR 3: DIBELS
marts_.

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-dibels-marts`,
  branch `cbini/feat/claude-dibels-marts`, `Refs #6473`. All paths below are
  relative to `src/dbt/kipptaf/` unless they start with `docs/` or `.claude/`.
- Charlie is the data model owner: build owner decisions in place, no stacked
  PR, no `needs-model-owner` label. List them in the PR body.
- Upstream edits are additive only (marts `CLAUDE.md`, _Spec authoring
  context_). The one removal, `ela_section_cc_dcid`, has a single consumer that
  this PR moves off it.
- Key macros for every key that has one (A7): `student_key`,
  `student_section_enrollment_key`, `assessment_administration_key`,
  `region_key`. Namespace each union branch's surrogate key with a branch
  literal.
- Table marts: `primary_key` constraint with `warn_unsupported: false` and
  `warn_unenforced: false`; FKs under `config.meta.foreign_key`, never as
  constraints; same cron as the bridges, `30 0,10,13,15,17 * * *`.
- Mart tests are `severity: error` and land only after they pass on this
  branch's dev build.
- Dev build:
  `uv run dbt build --select <models> --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`,
  same full selection on every rerun. No `--target staging` without the user's
  go-ahead in the preceding turn.
- No PII on GitHub: student numbers read `Student A`, counts under 10 read
  `<10`.
- Before any push: ask exactly "We need to update the skill and ref doc — do you
  authorize the update checks?"

## Review Focus

1. **Administrations that exist only as expectations** (2026 MOY and EOY have no
   Composite score yet). Expected: the bridge rows still resolve to a
   `dim_assessment_administrations` row. Test: Task 1's orphan check.
2. **A student with no resolver row** (no ELA section, homeroom only, or none).
   Expected: the student lands in the student-scoped bridge, once, and never in
   both bridges. Test: Task 3's cross-bridge disjoint check.
3. **A grade the lookup does not hold for that window.** Expected: the bridge's
   `grade_level` still joins the lookup, because both come from the same
   intermediate. Test: Task 4's coverage check.
4. **BM Goals region rows that differ from the sum of school rows.** Expected:
   region goals read the sheet's region value, never a sum. Test: Task 5's unit
   test.
5. **A sheet school name with no location match.** Expected: the build fails
   instead of writing a goal row with a null location. Test: Task 5's `not_null`
   on the location key for school rows.

---

### Task 1: Expected administrations in `dim_assessment_administrations`

**Files:**

- Modify: `models/marts/dimensions/dim_assessment_administrations.sql:119-140`
  (`dibels_administrations` CTE)
- Test: `tests/dim_assessment_administrations__dibels_expected_resolve.sql`
  (new), entry in `tests/properties.yml`

**Interfaces:**

- Produces: one DIBELS administration per (academic_year, administration_period,
  `_dbt_source_project`) from the union of scored Composites and expected
  windows, keyed by
  `assessment_administration_key('dibels', 'Composite', null, academic_year, _dbt_source_project, administration_period, null, null)`.
  Tasks 3 and 4 hash the same inputs.

- [ ] **Step 1: Write the failing test.** A singular test that anti-joins the
      distinct (academic_year, expected_test, `_dbt_source_project`) of
      `int_assessments__benchmark_expected_tests` to
      `dim_assessment_administrations` on the macro-hashed key, returning one
      row per missing administration. `meta.dagster.ref`:
      `dim_assessment_administrations`. Severity `error`.
- [ ] **Step 2: Run it.** Dev build of `dim_assessment_administrations` plus the
      test. Expected: FAIL, 2026 MOY and EOY rows for each of the 4 projects.
- [ ] **Step 3: Implement.** Turn `dibels_administrations` into a `union` (not
      `union all`, it is the grain projection) of the existing scored Composite
      select and a select of `expected_test` from
      `int_assessments__benchmark_expected_tests`, with `'Composite'` as
      `module_code`. Keep the grain-projection comment.
- [ ] **Step 4: Run it.** Expected: PASS, and `unique` on
      `assessment_administration_key` still passes.
- [ ] **Step 5: Commit**
      `feat(dbt): add expected DIBELS windows to the     administrations dim`.

### Task 2: Section rule in the resolver and the dashboard

**Files:**

- Modify:
  `models/assessments/intermediate/int_assessments__resolved_section_enrollments.sql`
  and its properties yml (add `cc_dcid`)
- Modify:
  `models/assessments/intermediate/int_assessments__benchmark_expected_tests.sql`
  and its properties yml (remove `ela_section_cc_dcid` and the ELA section join;
  keep `is_scheduled` only if it can be derived without that join, otherwise
  move it to the dashboard)
- Modify: `models/extracts/tableau/rpt_tableau__dibels_dashboard.sql` Benchmark
  branch (lines 276-296)
- Modify: `docs/models/dibels-dashboard-data-model.md`,
  `.claude/skills/dibels-dashboard/references/model-architecture.md`

**Interfaces:**

- Produces: resolver column `cc_dcid int64`, the PowerSchool section enrollment
  the row resolved to (null for homeroom-less rows). Plumbing: never exposed by
  a mart.
- Consumes: resolver rows with `source_type = 'dibels'`, keyed on
  student_number, academic_year, administration_period, `_dbt_source_project`.

- [ ] **Step 1: Count before.** Save a scratch query that lists, per region and
      year, dashboard Benchmark rows whose `teacherid` would change when the
      section comes from the resolver instead of `ela_section_cc_dcid`. Run it
      against prod. Record the counts in the ledger; they go on the PR.
- [ ] **Step 2: Add `cc_dcid` to the resolver.** Additive column. Run the
      resolver's existing unit tests and grain test; add `cc_dcid` to its unit
      test `expect` rows.
- [ ] **Step 3: Move the dashboard.** Left join the resolver on student_number,
      academic_year, `t.expected_test = r.administration_period`,
      `_dbt_source_project`, and `r.source_type = 'dibels'`; then join
      `int_students__course_enrollments` on `r.cc_dcid` and project for the
      teacher. `scheduled` keeps its current meaning (an ELA section exists):
      `if(r.cc_dcid is not null, 1, 0)` unless `is_scheduled` stays on the
      intermediate.
- [ ] **Step 4: Remove `ela_section_cc_dcid`** from the intermediate and its
      yml. `grep -rn ela_section_cc_dcid --include='*.{sql,yml,md}'` returns
      nothing.
- [ ] **Step 5: Verify.** Dev build of the resolver, the intermediate and the
      dashboard with tests. Expected: all pass, the dashboard's row count per
      region and window is unchanged, and the changed-teacher count matches
      Step 1.
- [ ] **Step 6: Docs.** Ref doc and skill say the Benchmark branch takes its
      section from the resolver, why, and the date (2026-12-03).
- [ ] **Step 7: Commit**
      `feat(dbt): take the DIBELS dashboard section from the     score resolver`.

### Task 3: DIBELS branches on both expectation bridges

**Files:**

- Modify:
  `models/marts/bridges/bridge_assessment_expectations_enrollment_scoped.sql`
  and `.yml`
- Modify:
  `models/marts/bridges/bridge_assessment_expectations_student_scoped.sql` and
  `.yml`
- Test: `tests/bridge_assessment_expectations__dibels_disjoint.sql` (new)

**Interfaces:**

- Consumes: Task 1's administration key inputs; the resolver from Task 2.
- Produces, on both bridges: new nullable column `grade_level int64` (the
  expected grade; null on internal-assessment rows) for Task 4's join. DIBELS
  rows have one row per student, academic year, project and window.
  `assessment_expectation_key` for DIBELS rows hashes
  `['dibels', student_number, academic_year, _dbt_source_project, expected_test]`.
  Internal-assessment keys stay byte-identical (no hash churn).

- [ ] **Step 1: Write the failing tests.** - Unit test on each bridge: one
      DIBELS student with a resolved section appears only in the
      enrollment-scoped bridge with that section's key; one with no resolver row
      appears only in the student-scoped bridge with `term_key` null. - Singular
      test: no (student, administration) DIBELS pair in both bridges.
      `meta.dagster.ref`: the enrollment-scoped bridge. Severity `error`.
- [ ] **Step 2: Run them.** Expected: FAIL (no DIBELS branch).
- [ ] **Step 3: Implement.** In each bridge add a `dibels_expectations` CTE:
      grain-projected (student, year, project, expected_test, grade_level) from
      the intermediate, left joined to the resolver as in Task 2.
      Enrollment-scoped keeps rows with a resolver section key; student-scoped
      keeps the rest. `union all` with the existing select, columns in the same
      order, `cast(null as int64) as grade_level` on the existing branch.
- [ ] **Step 4: Run them.** Expected: PASS, plus `unique` on each PK.
- [ ] **Step 5: Reconcile.** Per region, grade and window, count DIBELS rows
      across both bridges against the dashboard's distinct expected students.
      Every difference gets a named cause in the ledger.
- [ ] **Step 6: Commit**
      `feat(dbt): add DIBELS expectations to the expectation     bridges`.

### Task 4: Expected-measures dimension

**Files:**

- Create: `models/marts/dimensions/dim_assessment_expected_measures.sql` and
  `properties/dim_assessment_expected_measures.yml` (table, bridges' cron)
- Modify: `models/exposures/cube.yml` (`depends_on`)

**Interfaces:**

- Consumes: Task 1's administration key.
- Produces: grain (assessment_administration_key, grade_level, measure).
  Columns: `assessment_expected_measure_key` (PK, `generate_surrogate_key` of
  the grain), `assessment_administration_key` (FK in meta), `grade_level int64`,
  `measure` (the expected measure standard), `measure_code`, `measure_name`,
  `response_type` (`'overall'` for Composite, else `'group'`),
  `response_type_code` (null for Composite, else the measure). PR 4 joins
  `response_type` and `response_type_code` to the scores fact.

- [ ] **Step 1: Write the failing tests.** `unique` on the PK; a unit test that
      a Composite row maps to `overall` with a null code and an ORF row maps to
      `group` with code `Reading Fluency`; a singular coverage test that every
      DIBELS bridge (administration, grade) pair has at least one lookup row.
- [ ] **Step 2: Run them.** Expected: FAIL (model missing).
- [ ] **Step 3: Implement** from the intermediate's distinct (year, project,
      expected_test, grade_level, expected_measure_standard, name_code, name),
      grain-projection comment. The response mapping is an `if()`.
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Add to `cube.yml`.** Commit
      `feat(dbt): add the DIBELS expected     measures dim`.

### Task 5: Benchmark goals fact

**Files:**

- Create:
  `models/assessments/intermediate/int_assessments__benchmark_goal_counts_unpivot.sql`
  and properties yml (domain `int_`; reshapes the sheet)
- Create: `models/marts/facts/fct_assessment_benchmark_goals.sql` and
  `properties/fct_assessment_benchmark_goals.yml` (table, bridges' cron)
- Modify: `models/exposures/cube.yml`

**Interfaces:**

- Consumes: `stg_google_sheets__dibels_bm_goals`,
  `int_people__location_crosswalk` (`location_abbreviation` = sheet `school`),
  Task 1's administration key, `region_key`.
- Produces: grain (score_source, academic_year, goal_level, location or region,
  grade_level, administration, student_group, goal_type). Columns:
  `assessment_benchmark_goal_key` (PK, namespaced by `goal_level`),
  `assessment_administration_key`, `location_key` (school rows only, null on
  region rows), `region_key` (region rows only, null on school rows),
  `goal_level` (`'school'` or `'region'`), `grade_level`, `student_group`
  (`'All Students'`, `'IEP'`, `'MLL'`), `goal_type` (`'At/Above'`),
  `students_needed_count int64`. Null counts are dropped.

- [ ] **Step 1: Write the failing tests.** Unit test on the intermediate: a
      group whose region value differs from the sum of its school values yields
      1 region row with the sheet value and 1 row per school; null IEP counts
      produce no row. On the fact: `unique` on the PK, `not_null` on
      `location_key` where `goal_level = 'school'` and on `region_key` where
      `goal_level = 'region'`, `accepted_values` plus `not_null` on `goal_level`
      and `student_group`.
- [ ] **Step 2: Run them.** Expected: FAIL (models missing).
- [ ] **Step 3: Implement.** The intermediate unpivots the 6 count columns into
      (goal_level, student_group, count) and takes one region row per group
      (grain projection: the region value never varies within the group). The
      fact hashes keys through their macros.
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Add to `cube.yml`.** Commit
      `feat(dbt): add the benchmark goals     fact`.

### Task 6: Docs and lint

**Files:** `docs/models/dibels-dashboard-data-model.md`,
`.claude/skills/dibels-dashboard/references/model-architecture.md`,
`references/diagnosing.md`.

- [ ] **Step 1:** Ref doc: the 3 marts, what PR 4 reads from each, and the
      Tested / Round Incomplete / Not Tested recipe in mart terms. Skill: the
      section rule, the region-goal rule, and the Task 2 and Task 3 counts with
      their date.
- [ ] **Step 2:** `trunk check --force --no-fix` on every changed file.
      Expected: no findings.
- [ ] **Step 3:** Full dev build of every model this PR touches plus `+1`.
      Expected: all tests pass.
- [ ] **Step 4: Commit** `docs(dbt): document the DIBELS marts`.

## Owner decisions to list on the PR

- Nullable `grade_level` on both bridges, for the lookup join.
- Goals fact carries school and region rows with mutually exclusive
  `location_key` and `region_key`. Not a diamond (no row has both routes), but
  flag it.
- `dim_assessment_goals` already holds state-test goals; #6563 decides whether
  they move into the new fact.
