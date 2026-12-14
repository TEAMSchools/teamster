# DIBELS aimline expected tests (PR PM2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** One table, `int_assessments__dibels_aimline_expected_tests`, holds
every aimline progress monitoring (PM) measure a student was expected to sit,
with the same students and values as the Aimline rows of
`rpt_tableau__dibels_dashboard`, and a test that compares the two.

**Architecture:** The intermediate copies the dashboard model's Aimline branch:
the same gate, stint pick, joins and window columns, with enrollment read in one
CTE. Where the dashboard holds a repeated row, the intermediate keeps one. A
singular test reads the dashboard model once and reports any key or value the
two sides disagree on. The dashboard model is not edited.

**Tech Stack:** dbt on BigQuery (`uv run dbt`), the BigQuery MCP
(`execute_sql_readonly`) for comparison queries, trunk for lint.

**Spec:**
`docs/superpowers/specs/2026-11-23-dibels-expected-test-facts-design.md`
(_Intermediates_, _Drift tests_, and the 3 revision sections). This plan covers
the mergeable part of PR PM2. The aimline fact waits on #6475 (Task 4).

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-dibels-aimline-expected-tests`
  (`<wt>` below), branch
  `anthonygwalters/feat/claude-dibels-aimline-expected-tests`, based on
  `origin/main`. Every `git` call is `git -C <wt>`; every path is under `<wt>`.
- Run `uv run dbt deps --project-dir <wt>/src/dbt/kipptaf` once, in its own
  call, before the first dbt command.
- Dev builds:
  `uv run dbt build --select <models> --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`.
- Do not edit `rpt_tableau__dibels_dashboard` or any model it reads.
- Do not rebuild these 4 dev models before 2026-12-01 05:30 ET: the roster,
  `int_amplify__pm_met_criteria`, `int_amplify__pm_met_criteria_aimline`,
  `rpt_tableau__dibels_dashboard`. A scheduled check for #6475 reads their dev
  copies. `--favor-state` with a narrow `--select` keeps them untouched.
- A query may reference `rpt_tableau__dibels_dashboard` once. A second reference
  fails with "query is too complex".
- Enrollment comes from `int_extracts__student_enrollments_subjects`, in one
  CTE, with the dashboard's 4 filters: `iready_subject = 'Reading'`,
  `is_self_contained is not true`, `not is_out_of_district`,
  `enroll_status in (0, 2, 3)`.
- The Aimline branch's `between ... or ... between` stint overlap, its joins
  without `_dbt_source_project`, and its nested window expressions are copied as
  written. Changing one side breaks the comparison.
- Consumers filter `assessment_include is null` and `pm_goal_include is null` in
  the join to the by-levels gate, never inside the gate.
- `overall_aimline_composite_level` uses the literal `'No data'`, never null.
- Nothing in a commit, PR or issue names a student or shows a row. Counts under
  10 read `<10`.
- The PR carries `Refs #6473` and `Refs #6461`, and is linked to neither.
- Before any push, ask the owner in these words: "We need to update the skill
  and ref doc — do you authorize the update checks?"

## Review Focus

- A student whose PM score sits in `int_amplify__all_assessments` under 2
  `assessment_grade_int` values. The dashboard repeats the row; the intermediate
  must keep 1. Pinned by the uniqueness test (Task 1) and the dup-key reconcile
  (Task 1 Step 6).
- The same student's `measure_standard_round_verdicts`. The dashboard counts the
  repeated row twice in the string. The intermediate must carry the same string,
  so the window runs before the pick. Pinned by the comparison test (Task 2).
- A student expected to test who sat nothing. Every status column must read
  `Not Tested`, not null. Pinned by the comparison test.
- A student who sat some of a round's measures. `aimline_round_category` reads
  `Round Incomplete` from the roster, and each sat measure keeps its own
  verdict. Pinned by the comparison test.
- A key where the dashboard holds 2 rows whose values differ. The test must
  report it, not treat either row as a match. Pinned by the
  `dashboard_two_values` violation (Task 2).

---

### Task 1: The aimline intermediate

**Files:**

- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__dibels_aimline_expected_tests.sql`
- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__dibels_aimline_expected_tests.yml`

**Interfaces:**

- Consumes: `int_extracts__student_enrollments_subjects`,
  `int_amplify__benchmark_student_summary`,
  `int_google_sheets__dibels__expected_assessments_by_levels`,
  `int_amplify__all_assessments`, `int_amplify__pm_met_criteria_aimline`,
  `int_students__dibels_participation_roster`,
  `int_students__course_enrollments`.
- Produces: table `int_assessments__dibels_aimline_expected_tests`, grain
  `academic_year, student_number, expected_test, expected_round_number, expected_measure_standard`,
  with the columns listed in Step 3. `expected_round_number` is `int64`.

- [ ] **Step 1: Write the properties file with the grain test**

Model config: `materialized: table`; `automation_condition.cron_schedule` of
`0 4 * * *`, with a comment pointing at the two schedules it sits between (the
spine's yml and `models/exposures/tableau.yml`);
`meta.standard_exempt.A5: Owner's rule for a PM score held under 2 grades -- the row at the enrolled grade wins`.
Model-level `dbt_utils.unique_combination_of_columns` on the 5 grain columns at
`severity: error`. A `description` on the model and on every column in Step 3.
`config.meta.contains_pii: true` on each student-level column: the student
number, the stint columns (`entrydate`, `region`, `schoolid`, `school`,
`grade_level`), `is_scheduled`, and every score, goal, status, verdict, category
and roster column. The `expected_*` columns, `benchmark_goal`,
`ela_section_cc_dcid`, `_dbt_source_project`, `expected_row_count` and
`participation_group` are reference columns and stay untagged.

- [ ] **Step 2: Run the build to see it fail**

Run the dev build with
`--select int_assessments__dibels_aimline_expected_tests`. Expected: FAIL, the
model has no SQL file.

- [ ] **Step 3: Write the model**

CTEs, in order:

1. `enrollments`: the spine with the 4 filters, selecting `academic_year`,
   `student_number`, `_dbt_source_project`, `entrydate`, `exitdate`, `region`,
   `schoolid`, `school`, `grade_level`.
2. `stint_candidates`, `stint_anchors`, `picked_stints`: the dashboard model's 3
   CTEs with only the Aimline branch of the union, reading `enrollments`, so
   `model_type` drops out of every select, group and join.
3. `sittings`: `enrollments` × summary (`rn_pm_eligibility = 1`) × by-levels
   gate × `picked_stints`, then `left join` to `int_amplify__all_assessments`
   (`model_type = 'Aimline'`) and `int_amplify__pm_met_criteria_aimline`, with
   the dashboard's join conditions. It computes every column that reads those
   tables, the dashboard's 4 window columns (`pm_round_status`,
   `round_benchmark_status`, `round_trajectory_status`,
   `measure_standard_round_verdicts`) and `expected_round_selection`, each with
   the dashboard's own partition, and:

   ```sql
   row_number() over (
       partition by
           s.academic_year,
           s.student_number,
           e.admin_season,
           e.round_number,
           e.expected_measure_standard
       order by
           if(a.assessment_grade_int = s.grade_level, 1, 0) desc,
           a.client_date desc
   ) as rn_sitting,
   ```

   The windows sit in this CTE, before the pick, so a repeated score row counts
   in them as it does on the dashboard.

4. Final select: `from sittings as t`, `left join` to
   `int_students__course_enrollments` and to
   `int_students__dibels_participation_roster` (`model_type = 'Aimline'`), with
   the dashboard's conditions, `where t.rn_sitting = 1`.
   `aimline_round_category` is computed here, from the roster's
   `round_test_status` and the `pm.aimline_round_category` carried through
   `sittings`.

Output columns, with the dashboard column each one equals:

| Column                                                                                                                                                                                                                                                                                                                                                                                                                                   | From                                                                |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| `academic_year`, `student_number`, `_dbt_source_project`, `entrydate`, `region`, `schoolid`, `school`                                                                                                                                                                                                                                                                                                                                    | the picked stint                                                    |
| `grade_level`                                                                                                                                                                                                                                                                                                                                                                                                                            | the stint's grade (`grade_level_int` on the dashboard)              |
| `expected_test`, `expected_measure_standard`, `expected_measure_name_code`, `expected_measure_name`, `expected_grade_level`, `expected_month_round`, `expected_start_date`, `expected_end_date`, `expected_round_label`, `expected_round_selection`, `benchmark_goal`                                                                                                                                                                    | same name                                                           |
| `expected_round_number`                                                                                                                                                                                                                                                                                                                                                                                                                  | `e.round_number`, kept `int64` (the dashboard casts it to string)   |
| `assessment_grade`, `client_date`, `measure_name`, `measure_name_code`, `measure_standard`, `measure_standard_score`                                                                                                                                                                                                                                                                                                                     | same name                                                           |
| `boy_composite`, `moy_composite`, `eoy_composite`, `aimline_cohort_level`                                                                                                                                                                                                                                                                                                                                                                | same name                                                           |
| `goal`, `aimline_season_student_goal`, `aimline_season_student_goal_gap`, `benchmark_goal_gap`                                                                                                                                                                                                                                                                                                                                           | same name                                                           |
| `met_measure_standard_goal`, `met_admin_benchmark_goal`, `met_measure_name_code_goal`, `met_pm_round_criteria`, `met_pm_round_overall_criteria`, `missed_aimline_consecutive`                                                                                                                                                                                                                                                            | same name                                                           |
| `measure_standard_goal_status`, `measure_name_code_goal_status`, `admin_benchmark_goal_status`, `pm_round_status`, `measure_name_code_benchmark_status`, `round_benchmark_status`, `measure_name_code_aimline_benchmark_status`, `measure_name_code_trajectory_status`, `round_trajectory_status`, `aimline_category`, `aimline_trajectory_category`, `aimline_round_category`, `measure_standard_round_verdicts`, `measure_test_status` | same name                                                           |
| `expected_row_count`, `actual_row_count`, `completed_test_round`, `participation_group`, `round_test_status`                                                                                                                                                                                                                                                                                                                             | same name                                                           |
| `ela_section_cc_dcid`                                                                                                                                                                                                                                                                                                                                                                                                                    | `c.cc_dcid`                                                         |
| `is_scheduled`                                                                                                                                                                                                                                                                                                                                                                                                                           | `c.students_student_number is not null` (dashboard `scheduled = 1`) |

Left out on purpose: the student, school and section descriptor columns (the
fact reaches them through keys), and the dashboard's columns that are a constant
on every Aimline row (`measure_standard_level`, `measure_percentile`, the two
growth labels, `met_admin_benchmark_goal_unpadded` and the Benchmark and
Internal goal columns).

- [ ] **Step 4: Build and pass the grain test**

Run the dev build for the model. Expected: the model builds and the uniqueness
test passes.

- [ ] **Step 5: Lint and layer check**

Run
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <the 2 files> </dev/null`
with cwd `<wt>`. Then write `git -C <wt> diff origin/main` to a scratchpad file
and run
`uv run python scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <that file>`.
Expected: no lint issues; no A-rule error (the A5 pick is exempted in the yml).

- [ ] **Step 6: Reconcile row counts to the dashboard**

With the BigQuery MCP, count rows by `academic_year` in the dev table, and count
distinct grain keys by `academic_year` in prod
`teamster-332318.kipptaf_tableau.rpt_tableau__dibels_dashboard` where
`model_type = 'Aimline'` (one query per side). Expected: the two counts agree
for every year. For reference, prod held 55,391 keys for 2025 on 2026-11-30;
2026 moves daily. Also count dashboard keys with more than 1 row: each must have
exactly 1 row in the dev table.

- [ ] **Step 7: Commit**

`git -C <wt> add -u` after `git -C <wt> add` of the 2 new files, then commit as
`feat(dbt): add the DIBELS aimline expected-tests intermediate`.

### Task 2: The comparison test

**Files:**

- Create:
  `src/dbt/kipptaf/tests/int_assessments__dibels_aimline_expected_tests__matches_dashboard.sql`
- Modify: `src/dbt/kipptaf/tests/properties.yml` (append one entry)

**Interfaces:**

- Consumes: the table from Task 1; `rpt_tableau__dibels_dashboard` where
  `model_type = 'Aimline'`.
- Produces: a test returning
  `violation, academic_year, expected_test, expected_measure_standard, n_keys`.

- [ ] **Step 1: Write the test**

CTEs:

1. `sides`: a `union all` of the dashboard's Aimline rows (`side = 'dashboard'`)
   and the intermediate (`side = 'intermediate'`). Each branch selects the 5
   grain columns (`cast(expected_round_number as int64)` on the dashboard side)
   and `to_json_string(struct(...)) as compared`. The struct holds every Task 1
   output column except the 5 grain columns, `_dbt_source_project`, `entrydate`,
   `ela_section_cc_dcid` and `expected_round_selection`, in one order on both
   sides. On the dashboard side `grade_level_int as grade_level` and
   `scheduled = 1 as is_scheduled`.
2. `value_sets`: group by the 5 grain columns and `compared`, with
   `countif(side = 'dashboard') > 0 as is_on_dashboard` and the same for the
   intermediate.
3. `key_states`: group by the 5 grain columns, with `logical_or` of each flag,
   `logical_or(is_on_dashboard and is_on_intermediate) as is_matched`, and
   `countif(is_on_dashboard) as n_dashboard_values`.
4. `violations`: keys where `not is_matched or n_dashboard_values > 1`, labelled
   `dashboard_only`, `intermediate_only`, `dashboard_two_values` (checked before
   `value_differs`) or `value_differs`.

Final select: `count(*) as n_keys` grouped by
`violation, academic_year, expected_test, expected_measure_standard`. Counts,
never a student.

- [ ] **Step 2: Add the properties entry**

Above the entry, the comment
`# TODO(#6473): flip to error once this returns 0 rows in prod`. A `description`
that says the two models carry the same logic in two places, what a failure
means, that the fix is to make the same change on the other side, and that the
test retires when the dashboard model reads the aimline fact.
`config.meta.dagster.ref.name: int_assessments__dibels_aimline_expected_tests`.
No `severity`: the project default is `warn`.

- [ ] **Step 3: Prove the test can fail**

In the dev copy only, temporarily change one status expression in the model (for
example drop the `coalesce` on `aimline_category`), rebuild the model, and run
the test with `uv run dbt test --select <test name>` and the dev flags.
Expected: WARN with `value_differs` rows. Revert the edit and rebuild.

- [ ] **Step 4: Run it clean**

Run the test against the rebuilt dev table. Expected: PASS, 0 rows. If rows
remain, trace each violation group to a cause before changing either side; do
not narrow the compared columns to make it pass.

- [ ] **Step 5: Lint, parse and commit**

Trunk check on the 2 files. `uv run dbt parse --no-partial-parse` with the
project dir. Commit as
`test(dbt): compare the DIBELS aimline intermediate with the dashboard`.

### Task 3: Reference page and skill

**Files:**

- Modify: `docs/models/dibels-dashboard-data-model.md`
- Modify: `.claude/skills/dibels-dashboard/references/model-architecture.md`

**Interfaces:**

- Consumes: the model and test names from Tasks 1 and 2.
- Produces: nothing later tasks read.

- [ ] **Step 1: Reference page**

Add a section for `int_assessments__dibels_aimline_expected_tests`: its grain,
that its logic is a copy of the dashboard model's Aimline branch and both must
change together, the row pick and why it exists (a PM score held under 2
`assessment_grade_int` values), and that `measure_standard_round_verdicts`
counts the repeated row twice on both sides. Add the test under the page's test
list with what a failure means. PR #6508 adds a Benchmark section to the same
page; write this one as its own subsection so the two merge.

- [ ] **Step 2: Skill**

In `model-architecture.md`, add the triage bullet for the new test, and one
bullet stating that the aimline windows run before the pick on purpose.

- [ ] **Step 3: Lint and commit**

Trunk check on the 2 files. Commit as
`docs(dbt): document the DIBELS aimline expected-tests intermediate`.

### Task 4: The aimline fact, in dev only

**Files:**

- Create, on a second branch stacked on this one
  (`anthonygwalters/feat/claude-dibels-aimline-fact`, its own worktree):
  `src/dbt/kipptaf/models/marts/facts/fct_dibels_aimline_progress_monitoring.sql`
  and its properties file.

**Interfaces:**

- Consumes: the table from Task 1.
- Produces: dev table
  `zz_anthonygwalters_kipptaf_marts.fct_dibels_aimline_progress_monitoring`, for
  the Cube work (PR PM4) to be written against.

- [ ] **Step 1: Write the fact**

A thin select over the intermediate, per the spec's _Facts_ section: a surrogate
primary key over the 5 grain columns, `student_enrollment_key` through its
macro, a nullable ELA section enrollment key, `_date_key` columns for the window
and the test date, and the aimline columns renamed to the mart rubric. Use
`fct_dibels_benchmark_expected_tests` on branch
`anthonygwalters/feat/claude-dibels-benchmark-fact` as the pattern for keys,
contract and `config.meta.foreign_key`. Do not add it to `cube.yml`.

- [ ] **Step 2: Build in dev and check keys**

Dev build of the fact. Expected: it builds, its primary key is unique, its row
count equals the intermediate's, and no key column is null on every row.

- [ ] **Step 3: Commit and push the branch, with no PR**

The fact reads a model that reads the extract spine, which is the open A12
question in #6475. Push the branch after the owner's push question; open no PR
until #6475 is decided.
