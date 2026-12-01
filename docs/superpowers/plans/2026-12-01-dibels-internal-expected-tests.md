# DIBELS internal expected tests (PR PM3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** One table, `int_assessments__dibels_internal_expected_tests`, holds
every internal-method progress monitoring (PM) measure a student was expected to
sit, with the same students and values as the Internal rows of
`rpt_tableau__dibels_dashboard`. A test compares the two. A goals dimension,
`dim_dibels_internal_pm_goals`, holds the internal PM goals at their own grain.

**Architecture:** The intermediate copies the dashboard model's Internal branch:
the same gate, stint pick, joins and window columns, with enrollment read in one
CTE. Where the dashboard holds a repeated row, the intermediate keeps one. A
singular test reads the dashboard model once and reports any key or value the
two sides disagree on. The goals sheet gets a domain intermediate that adds the
region's business unit code, and a dimension over it. The dashboard model is not
edited.

**Tech Stack:** dbt on BigQuery (`uv run dbt`), the BigQuery MCP
(`execute_sql_readonly`) for comparison queries, trunk for lint.

**Spec:**
`docs/superpowers/specs/2026-11-23-dibels-expected-test-facts-design.md`
(_Intermediates_, _Drift tests_, _Facts_, _Goal dimensions_, and the 3 revision
sections). This plan covers the mergeable part of PR PM3. The internal fact
waits on #6475 (Task 5).

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-dibels-internal-expected-tests`
  (`<wt>` below), branch
  `anthonygwalters/feat/claude-dibels-internal-expected-tests`, based on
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
- The Internal branch's `between ... or ... between` stint overlap, its joins
  without `_dbt_source_project`, its roster join without region, and its window
  expressions are copied as written. Changing one side breaks the comparison.
- The internal gate is `int_google_sheets__dibels_pm_expectations` joined with
  `pm_goal_include is null`. The filter sits in the join, never inside the gate.
- `pm_goal_criteria` never holds the string `'OR'`. Null means OR. Carry the
  column as it is; do not coalesce it.
- The reference for structure, YAML shape and test shape is the aimline work on
  PR #6531: read it at
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-dibels-aimline-expected-tests`.
  The goals models follow the Benchmark goals models on PR #6508, at
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-dibels-benchmark-expected-tests`.
  Read both; do not merge either branch into this one.
- Nothing in a commit, PR or issue names a student or shows a row. Counts under
  10 read `<10`.
- The PR carries `Refs #6473` and `Refs #6461`, and is linked to neither.
- Before any push, ask the owner in these words: "We need to update the skill
  and ref doc — do you authorize the update checks?"

## Review Focus

- A student whose PM score sits in `int_amplify__all_assessments` under 2
  `assessment_grade_int` values. The dashboard repeats the row (<10 keys a
  year); the intermediate must keep 1. Pinned by the uniqueness test (Task 2)
  and the dup-key reconcile (Task 2 Step 5).
- The same student's `measure_standard_round_verdicts`. The dashboard counts the
  repeated row twice in the string. The intermediate must carry the same string,
  so the windows run before the pick. Pinned by the comparison test (Task 3).
- AY2024 rows. On the dashboard every AY2024 Internal row is untested and has a
  null `round_test_status`. The intermediate must carry them the same way, not
  drop them and not fill the status. Pinned by the comparison test and the
  row-count reconcile (Task 2 Step 5).
- A student expected to test who sat nothing. The 5 status columns must read
  `Not Tested`, not null. Pinned by the comparison test.
- A goals sheet region that matches no business unit. The dimension cannot key
  the row, so it leaves it out and a warn test lists it. Pinned by the
  `not_null` warn test (Task 1). The fact would then carry a goal key with no
  dimension row, so Task 5 Step 3 counts those.
- A scaffold goal row (`pm_goal_include = false`). It is in the dimension with
  `is_tested_round = false`, and no fact row keys to it, because the
  intermediate joins goals with `pm_goal_include is null`. Pinned by Task 5
  Step 3.

---

### Task 1: Internal PM goals intermediate and dimension

**Files:**

- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__dibels_internal_pm_goals.sql`
- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__dibels_internal_pm_goals.yml`
- Create:
  `src/dbt/kipptaf/models/marts/dimensions/dim_dibels_internal_pm_goals.sql`
- Create:
  `src/dbt/kipptaf/models/marts/dimensions/properties/dim_dibels_internal_pm_goals.yml`
- Modify: `src/dbt/kipptaf/models/exposures/cube.yml` (add the dimension under
  `cube_semantic_layer.depends_on`, in alphabetical position)

**Interfaces:**

- Consumes: `stg_google_sheets__dibels_pm_goals` (grain: `academic_year`,
  `region`, `admin_season`, `assessment_grade_int`, `measure_standard`,
  `round_number`); `stg_google_sheets__people__locations` (`city`,
  `business_unit_code`).
- Produces:
  - `int_assessments__dibels_internal_pm_goals`: every staging column, plus
    `business_unit_code`. Same grain as staging.
  - `dim_dibels_internal_pm_goals`, primary key `dibels_internal_pm_goal_key` =
    `dbt_utils.generate_surrogate_key` over, in this order, `academic_year`,
    `business_unit_code`, `admin_season`, `assessment_grade_int`,
    `measure_standard`, `round_number`. Task 5 hashes the same 6 inputs.

- [ ] **Step 1: Check the region lookup is 1 to 1**

Run with `execute_sql_readonly`:

```sql
select city, count(distinct business_unit_code) as n
from `teamster-332318.kipptaf_google_sheets.stg_google_sheets__people__locations`
where city in ('Newark', 'Camden', 'Miami', 'Paterson')
group by city
```

Expected: 4 rows, each `n = 1`. If a city has 2, stop and ask the owner.

- [ ] **Step 2: Write the intermediate's YAML first**

Uniqueness test at `error` on the 6 grain columns. A `not_null` test on
`business_unit_code` at `warn`; its description says the region text on the PM
Goals sheet matches no city on the locations sheet, and to fix the spelling on
the PM Goals sheet. Copy each column description from the staging YAML.
`business_unit_code`: "Business unit code of the region, looked up by city."

- [ ] **Step 3: Write the intermediate**

Select every staging column from `stg_google_sheets__dibels_pm_goals as g`, left
joined to a CTE `region_units` (`select distinct city, business_unit_code` from
the locations model, where `business_unit_code is not null`, annotated
`-- grain projection, not dup-masking: one business unit per city`), on
`g.region = r.city`.

- [ ] **Step 4: Write the dimension and its YAML**

Table, cron `30 0,10,13,15,17 * * *` with the same YAML comment as
`dim_dibels_benchmark_region_goals`. Primary key constraint with
`warn_unsupported: false` and `warn_unenforced: false`, `unique` at `error`.
`where business_unit_code is not null`, with a one-line comment that the
intermediate's warn test lists the rest. Columns:

| Column                         | From                                        |
| ------------------------------ | ------------------------------------------- |
| `dibels_internal_pm_goal_key`  | the 6 inputs above                          |
| `region_key`                   | `{{ region_key("business_unit_code") }}`    |
| `academic_year`                | `academic_year`                             |
| `grade_level`                  | `assessment_grade_int`                      |
| `pm_season`                    | `admin_season`                              |
| `measure_standard`             | `measure_standard`                          |
| `round_number`                 | `round_number`                              |
| `is_tested_round`              | `pm_goal_include is null`, hoisted to a CTE |
| `round_criteria`               | `pm_goal_criteria` (null means OR)          |
| `starting_words`               | `starting_words`                            |
| `round_days`                   | `pm_round_days`                             |
| `season_days`                  | `pm_days`                                   |
| `benchmark_goal`               | `benchmark_goal`                            |
| `benchmark_goal_padded`        | `benchmark_goal_padded`                     |
| `required_growth_words`        | `required_growth_words`                     |
| `daily_growth_rate`            | `daily_growth_rate`                         |
| `round_growth_words_goal`      | `round_growth_words_goal`                   |
| `cumulative_growth_words_goal` | `cumulative_growth_words`                   |

`region_key` records its edge under `config.meta.foreign_key` to `dim_regions`.
Descriptions are source-agnostic: no sheet or model names.

- [ ] **Step 5: Build and check**

Run the dev build for
`int_assessments__dibels_internal_pm_goals dim_dibels_internal_pm_goals`.
Expected: all PASS, the `not_null` test at 0 rows. Then confirm the dimension's
row count equals the staging model's row count in prod.

- [ ] **Step 6: Commit**

`feat(dbt): add the DIBELS internal PM goals dimension`

### Task 2: The internal expected-tests intermediate

**Files:**

- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__dibels_internal_expected_tests.sql`
- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__dibels_internal_expected_tests.yml`

**Interfaces:**

- Consumes: `int_assessments__dibels_internal_pm_goals` (Task 1), in place of
  the dashboard's read of the goals staging model. Same rows, plus
  `business_unit_code`.
- Produces: `int_assessments__dibels_internal_expected_tests`, grain
  `academic_year`, `student_number`, `expected_test`, `expected_round_number`,
  `expected_measure_standard`. `expected_round_number` is INT64 (the dashboard
  casts it to string; the test casts back). Column names follow the dashboard's
  Internal branch, with these additions and the same omissions as the aimline
  intermediate (no student, school-descriptive, teacher or course columns):
  - enrollment: `_dbt_source_project`, `entrydate`, `region`, `schoolid`,
    `school`, `grade_level`
  - goals: `business_unit_code`, `expected_grade_level_int` (the gate's grade),
    `average_starting_words`, `pm_round_days`, `pm_days`, `benchmark_goal`,
    `benchmark_goal_padded`, `required_growth_words`, `daily_growth_rate`,
    `round_growth_words_goal`, `goal`, `benchmark_goal_gap`
  - section: `ela_section_cc_dcid`, `is_scheduled`
  - round: `is_completed_test_round` is not renamed here; keep
    `completed_test_round`

- [ ] **Step 1: Write the YAML first**

Table, cron `0 4 * * *`, with the aimline YAML's comment on the tick.
`standard_exempt.A5`: "Owner's rule for a PM score held under 2 grades -- the
row at the enrolled grade wins". Uniqueness test at `error` on the 5 grain
columns. Column-level `contains_pii` on every student-level column, as on the
aimline YAML. The model description states: who is in scope (the 4 enrollment
filters, the internal gate, the composite eligibility join), the stint pick, the
row pick, that the windows run before the pick, and that the logic is a copy of
the dashboard's Internal branch that must change with it.

- [ ] **Step 2: Run the build to see it fail**

Run the dev build for the model. Expected: FAIL, model file not found.

- [ ] **Step 3: Write the model**

Same CTE chain as the aimline model: `enrollments` → `stint_candidates` →
`stint_anchors` → `picked_stints` → `sittings` → final select. Differences from
the aimline model, all taken from the dashboard's Internal branch
(`rpt_tableau__dibels_dashboard.sql` lines 44-80 and 384-671):

- `stint_candidates` has the Internal branch only: enrollments ×
  `int_google_sheets__dibels_pm_expectations` (`pm_goal_include is null`), left
  join `int_amplify__all_assessments` with `model_type = 'Internal'`.
- `sittings` joins, in the dashboard's order: the gate, `picked_stints`, the
  goals intermediate (inner, `pm_goal_include is null`, the dashboard's 6-column
  `on`), `int_amplify__all_assessments as r` (inner, Composite,
  `overall_probe_eligible = 'Yes'`, grade-pinned), the scores `a` (left), and
  `int_amplify__pm_met_criteria as pm` (left).
- The windows computed in `sittings`, before the pick: `pm_round_status`,
  `round_benchmark_status`, `expected_round_selection`,
  `measure_standard_round_verdicts`, with the dashboard's partitions.
- The round label uses `format('%s: R%d', ...)`, as the aimline model does after
  review.
- The pick is the aimline model's `rank()` over the 5 grain columns, ordered by
  enrolled-grade match on `a.assessment_grade_int`, then `a.client_date desc`,
  then `a.assessment_grade_int desc`, filtered `rn_sitting = 1` in the final
  select.
- The final select joins `int_students__course_enrollments` and the roster
  (`model_type = 'Internal'`) as the dashboard does.

- [ ] **Step 4: Build**

Run the dev build for the model. Expected: PASS=2 (model and uniqueness test).

- [ ] **Step 5: Reconcile against the dashboard**

One query, reading the dashboard once: distinct Internal keys by year and
region, set against the dev table's rows by year and region. Expected: every
pair equal. Measured in prod on 2026-12-01, the dashboard's Internal rows exceed
its distinct keys only in Newark, by <10 keys in each of AY2025 and AY2026; the
dev table must equal the distinct count. AY2024 must be present with every row
`Not Tested` and a null `round_test_status`.

- [ ] **Step 6: Layer check and commit**

`git -C <wt> diff origin/main > <scratch>/internal.diff`, then
`uv run python scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratch>/internal.diff`
from `<wt>`. Expected: exit 0. Commit:
`feat(dbt): add the DIBELS internal expected-tests intermediate`

### Task 3: The comparison test

**Files:**

- Create:
  `src/dbt/kipptaf/tests/int_assessments__dibels_internal_expected_tests__matches_dashboard.sql`
- Modify: `src/dbt/kipptaf/tests/properties.yml`

**Interfaces:**

- Consumes: the Task 2 table; `rpt_tableau__dibels_dashboard` where
  `model_type = 'Internal'`, referenced once.
- Produces: rows `academic_year`, `expected_test`, `expected_measure_standard`,
  `violation`, `n_keys`. `violation` is one of `dashboard_only`,
  `intermediate_only`, `dashboard_two_values`, `value_differs`.

- [ ] **Step 1: Write the test**

Copy the aimline test's structure (`sides` → `value_sets` → `key_states` →
`violations`). Compared columns, each present on both sides: `region`,
`schoolid`, `school`, `grade_level` (dashboard `grade_level_int`),
`expected_start_date`, `expected_end_date`, `expected_month_round`,
`expected_measure_name_code`, `expected_measure_name`, `expected_grade_level`,
`expected_round_label`, the 10 goal columns from `average_starting_words` to
`benchmark_goal_gap`, `assessment_grade`, `client_date`, `measure_name`,
`measure_name_code`, `measure_standard`, `measure_standard_score`,
`boy_composite`, `moy_composite`, `eoy_composite`, `expected_row_count`,
`actual_row_count`, `completed_test_round`, `participation_group`,
`round_test_status`, the 6 `met_*` columns, the 5 status columns,
`measure_standard_round_verdicts`, `measure_test_status`, and `is_scheduled`
against `scheduled = 1`. Not compared: `entrydate`, `expected_round_selection`,
`_dbt_source_project`, `ela_section_cc_dcid`, `business_unit_code`.

- [ ] **Step 2: Add the properties entry**

Description as on the aimline entry, naming the uncompared columns.
`meta.dagster.ref` names the intermediate. Severity resolves to `warn`, with
`# TODO(#6473): flip to error once this returns 0 rows in prod` above the entry.

- [ ] **Step 3: Run it**

Run the dev build for the model (the test rides with it). Expected: 0 rows. If
`value_differs` fires on a column where one side is NUMERIC and the other
FLOAT64, cast the intermediate side to float64 in the test; do not drop the
column. Any other row is a logic difference: fix the intermediate.

- [ ] **Step 4: Commit**

`test(dbt): compare the internal intermediate with the dashboard`

### Task 4: Reference doc, skill, checks, push and PR

**Files:**

- Modify: `docs/models/dibels-dashboard-data-model.md`
- Modify: `.claude/skills/dibels-dashboard/references/model-architecture.md`

- [ ] **Step 1: Reference doc.** Under _Supporting models_, add
      `### int_assessments__dibels_internal_expected_tests` and
      `### dim_dibels_internal_pm_goals`: grain, what each copies or holds, the
      row pick as the owner's rule, the windows-before-pick choice, the
      comparison test and what each violation means.
- [ ] **Step 2: Skill.** Add a section "The internal intermediate copies the
      dashboard's Internal branch": change both sides together; read the test's
      stored rows first; the goals dimension keys on business unit code, so a
      new region needs its city on the locations sheet.
- [ ] **Step 3: Lint.** From `<wt>`:
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <every file this branch adds or changes> </dev/null`.
      Expected: no lint issues (formatting is the commit hook's).
- [ ] **Step 4: Final build.** Dev build for the 3 models. Expected: all PASS,
      comparison test 0 rows.
- [ ] **Step 5: Commit**, then ask the owner the push question in the Global
      Constraints. On an answer, push `origin <branch>` and open the PR from
      `.github/pull_request_template.md`, with `Refs #6473` and `Refs #6461`.
      Say in the PR that `cube.yml` will conflict with #6508 on merge order, and
      that the dimension is listed there for Cube.

### Task 5: The internal fact, in dev only

Runs on a second branch stacked on this one,
`anthonygwalters/feat/claude-dibels-internal-fact`, in its own worktree. It is
pushed for safekeeping and gets no PR until #6475 is decided.

**Files:**

- Create:
  `src/dbt/kipptaf/models/marts/facts/fct_dibels_internal_progress_monitoring.sql`
- Create:
  `src/dbt/kipptaf/models/marts/facts/properties/fct_dibels_internal_progress_monitoring.yml`

**Interfaces:**

- Consumes: the Task 2 table; the key inputs from Task 1.
- Produces: `fct_dibels_internal_progress_monitoring`, one row per intermediate
  row.

- [ ] **Step 1: Write the YAML**, following
      `fct_dibels_aimline_progress_monitoring.yml` on the aimline fact branch:
      table, `unique` at `error` on the primary key, edges under
      `config.meta.foreign_key`, `contains_pii` on student-level columns. Not
      listed in `cube.yml`.
- [ ] **Step 2: Write the model.** A select over the intermediate with no logic:
  - `dibels_internal_progress_monitoring_key`: surrogate over the 5 grain
    columns.
  - `student_enrollment_key`, `ela_student_section_enrollment_key`
    (`nullable=true`): the same macro calls as the aimline fact.
  - `dibels_internal_pm_goal_key`: `generate_surrogate_key` over
    `academic_year`, `business_unit_code`, `expected_test`,
    `expected_grade_level_int`, `expected_measure_standard`,
    `expected_round_number`. Not wrapped for nulls: the intermediate's inner
    join to goals guarantees the row.
  - Carried: the `expected_*` columns, `is_scheduled`, the score-side columns,
    the 3 composites, `benchmark_goal_gap`, the 5 status columns,
    `measure_standard_round_verdicts`, the round counts, `participation_group`,
    `round_test_status`, `measure_test_status`.
  - Renamed as on the aimline fact: dates to `_date_key`,
    `measure_standard_score` to `scale_score`, `completed_test_round` to
    `is_completed_test_round`, each `met_*` to `has_met_*`.
  - Not carried: the 10 goal values (R9; they are on the dimension), and
    `benchmark_goal_gap` stays because it varies by student.
- [ ] **Step 3: Build and check.** Dev build for the fact. Then, with
      `execute_sql_readonly` on the dev tables: fact rows equal intermediate
      rows; 0 null `student_enrollment_key`; 0 fact rows whose
      `dibels_internal_pm_goal_key` is missing from the dev dimension; 0 fact
      rows keyed to a dimension row with `is_tested_round = false`.
- [ ] **Step 4: Docs and commit.** Add the fact's section to the reference doc
      and one line to the skill, as on the aimline fact branch. Commit:
      `feat(dbt): add the DIBELS internal progress monitoring fact`. Push only
      after the owner answers the push question.
