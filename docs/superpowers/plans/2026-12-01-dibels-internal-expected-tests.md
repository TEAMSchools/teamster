# DIBELS internal expected tests (PR PM3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** One table, `int_assessments__dibels_internal_expected_tests`, holds
every internal-method progress monitoring (PM) measure a student was expected to
sit, and the Internal rows of `rpt_tableau__dibels_dashboard` read it. The
dashboard's output does not change.

**Architecture:** The dashboard model's Internal branch moves into a domain
intermediate, as #6508 did for Benchmark and #6531 did for Aimline. The
intermediate holds the enrollment filter, the gate join, the stint pick, the
goals, the score, the verdicts, the round columns and the roster join. The
dashboard's Internal branch selects from it and adds student attributes from the
enrollment spine and the section's teacher. This finishes #6558.

**Tech Stack:** dbt on BigQuery (`uv run dbt`), the BigQuery MCP
(`execute_sql_readonly`) for the before-and-after comparison, trunk for lint.

**Spec:** issue #6558, and
`docs/superpowers/specs/2026-11-23-dibels-expected-test-facts-design.md`
(_Intermediates_) as amended by
`docs/superpowers/specs/2026-12-02-dibels-benchmark-cube-design.md`. The older
spec's drift tests, its internal PM fact and its internal PM goals dimension are
not built here (see _Not in this plan_).

## Revision 2026-12-04

This plan was first written on 2026-12-01 for a copy of the Internal branch with
a comparison test, a goals dimension and a fact. #6508, #6564 and #6584 changed
the pattern: the dashboard reads the intermediate, enrollment comes from
`int_students__student_enrollments`, and DIBELS joins the generic assessment
marts. The plan below replaces the first version.

## Not in this plan

Each is the data model owner's choice. List them under "Owner decisions" in the
PR and add the `needs-model-owner` label.

- An internal PM goals mart. The frozen PM Goals sheet's grain is year, region,
  season, grade, measure standard and round. Whether it joins
  `fct_assessment_goals` or gets its own mart is open.
- An internal PM fact, or internal PM rows on the generic marts.
- The model's name and grain, proposed here to match the aimline model.
- Moving the PM rows to the resolver's section.

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-dibels-internal-expected-tests`
  (`<wt>` below), branch
  `anthonygwalters/feat/claude-dibels-internal-expected-tests`. Every `git` call
  is `git -C <wt>`; every path is under `<wt>`.
- This branch edits `rpt_tableau__dibels_dashboard.sql`, and so does #6531.
  Start Task 1 after #6531 merges and `origin/main` is merged in, so the Aimline
  branch is already in its final shape.
- Run `uv run dbt deps --project-dir <wt>/src/dbt/kipptaf` once, in its own
  call, before the first dbt command.
- Dev builds:
  `uv run dbt build --no-partial-parse --select <models> --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`,
  with the same selection on every rerun.
- A query may reference one build of `rpt_tableau__dibels_dashboard`. Compare
  two builds with one query per build.
- Enrollment comes from `int_students__student_enrollments`, in one CTE, with
  `is_self_contained is not true`, `not is_out_of_district` and
  `enroll_status in (0, 2, 3)`. Copy the CTE from
  `int_assessments__dibels_aimline_expected_tests.sql`.
- No row pick in the intermediate. One PM score per student, round and measure
  reaches it since #6508. If the uniqueness test fails, find the upstream
  fan-out.
- The internal gate is `int_google_sheets__dibels_pm_expectations` joined with
  `pm_goal_include is null`. The filter sits in the join, never inside the gate.
- `pm_goal_criteria` never holds the string `'OR'`. Null means OR.
- Nothing in a commit, PR or issue names a student or shows a row. Counts under
  10 read `<10`.
- The PR carries `Closes #6558` only if the owner wants the issue closed by it;
  otherwise `Refs #6558`. It carries `Refs #6473` and `Refs #6461`.
- Before any push, ask the owner in these words: "We need to update the skill
  and ref doc — do you authorize the update checks?"

## Review Focus

- AY2024 rows. On the dashboard every AY2024 Internal row is untested and has a
  null `round_test_status`. They must come through unchanged. Pinned by the
  fingerprint comparison (Task 2).
- A student expected to test who sat nothing. The 5 status columns read
  `Not Tested`, not null. Pinned by the fingerprint comparison.
- A stint that is in `int_students__student_enrollments` and not yet on the
  extract spine. The dashboard's inner join to the spine drops the row until the
  spine rebuilds, as on the Benchmark and Aimline branches. A fingerprint
  difference limited to such students is timing, not logic: check their stints
  before reading the SQL (skill: _The roster and the Benchmark intermediate read
  enrollment live_).
- A numeric column that changes type between the old inline branch and the
  table. The union's first branch sets the type, so the dashboard's column types
  must not move. Pinned by the fingerprint comparison, which reads
  `to_json_string`.
- The `stint_candidates`, `stint_anchors` and `picked_stints` CTEs. After this
  change no branch reads them. They are deleted, and the dashboard must still
  build. Pinned by Task 2's build.

---

### Task 1: The internal expected-tests intermediate

**Files:**

- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__dibels_internal_expected_tests.sql`
- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__dibels_internal_expected_tests.yml`

**Interfaces:**

- Consumes: the Internal branch of `rpt_tableau__dibels_dashboard.sql` on
  `origin/main` (the `'Internal'` sub-branch of `stint_candidates`, and the
  select whose `model_type` is `'Internal'`).
- Produces: `int_assessments__dibels_internal_expected_tests`, grain
  `academic_year`, `student_number`, `expected_test`, `expected_round_number`
  (INT64), `expected_measure_standard`. Columns, named as on the aimline
  intermediate where both have them:
  - enrollment: `_dbt_source_project`, `entrydate`, `region`, `schoolid`,
    `school`, `grade_level`
  - expected: `expected_grade_level_int` (the gate's grade), `expected_test`,
    `expected_round_number`, `expected_measure_standard`,
    `expected_measure_name_code`, `expected_measure_name`,
    `expected_month_round`, `expected_start_date`, `expected_end_date`,
    `expected_round_label`, `expected_round_selection`
  - goals, from `stg_google_sheets__dibels_pm_goals`: `goal_grade_level_int`
    (`assessment_grade_int`), `expected_grade_level` (`assessment_grade`),
    `average_starting_words`, `pm_round_days`, `pm_days`, `benchmark_goal`,
    `benchmark_goal_padded`, `required_growth_words`, `daily_growth_rate`,
    `round_growth_words_goal`, `goal` (`cumulative_growth_words`),
    `benchmark_goal_gap`
  - score: `assessment_grade`, `client_date`, `assessment_start_date`,
    `assessment_end_date`, `measure_name`, `measure_name_code`,
    `measure_standard`, `measure_standard_score`, `measure_standard_level`,
    `measure_standard_level_int`, `measure_percentile`,
    `measure_semester_growth`, `measure_year_growth`, `boy_composite`,
    `moy_composite`, `eoy_composite`
  - verdicts: the 6 `met_*` columns including
    `met_admin_benchmark_goal_unpadded`, `measure_standard_goal_status`,
    `measure_name_code_goal_status`, `admin_benchmark_goal_status`,
    `pm_round_status`, `measure_name_code_benchmark_status`,
    `round_benchmark_status`, `measure_standard_round_verdicts`,
    `measure_test_status`
  - roster: `expected_row_count`, `actual_row_count`, `completed_test_round`,
    `completed_test_round_int`, `participation_group`, `round_test_status`
  - section: `ela_section_cc_dcid`, `is_scheduled`

- [ ] **Step 1: Write the YAML first.** Table, cron `0 4 * * *`, with the
      aimline YAML's comment on the tick. Uniqueness test at `error` on the 5
      grain columns. No `standard_exempt`. Column-level `contains_pii` on every
      student-level column. The model description states who is in scope, the
      stint pick, and "The Internal rows of rpt_tableau\_\_dibels_dashboard read
      this model."
- [ ] **Step 2: Run the build to see it fail.** Expected: FAIL, model file not
      found.
- [ ] **Step 3: Write the model.** The aimline intermediate's CTE chain
      (`enrollments` → `stint_candidates` → `stint_anchors` → `picked_stints` →
      `sittings` → final select), with the Internal branch's joins in the
      dashboard's order: the gate, `picked_stints`, the goals sheet (inner,
      `pm_goal_include is null`, the dashboard's 6-column `on`),
      `int_amplify__all_assessments as r` (inner, Composite,
      `overall_probe_eligible = 'Yes'`, grade-pinned), the scores `a` (left,
      `model_type = 'Internal'`), and `int_amplify__pm_met_criteria as pm`
      (left). The windows keep the dashboard's partitions. The round label uses
      `format('%s: R%d', ...)`. The final select joins
      `int_students__course_enrollments` and the roster
      (`model_type = 'Internal'`) as the dashboard does.
- [ ] **Step 4: Build.** Expected: PASS=2 (model and uniqueness test). Then one
      query: the dev table's rows by year equal the prod dashboard's Internal
      rows by year.
- [ ] **Step 5: Commit.**
      `feat(dbt): add the DIBELS internal expected-tests intermediate`

### Task 2: The dashboard's Internal branch reads the intermediate

**Files:**

- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__dibels_dashboard.sql`
- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/properties/rpt_tableau__dibels_dashboard.yml`
  (model description, first paragraph)
- Modify: `src/dbt/kipptaf/standard-baseline.tsv`

**Interfaces:**

- Consumes: the Task 1 table.
- Produces: the same dashboard columns, in the same order and types.

- [ ] **Step 1: Record the before state.** One query on prod: by `model_type`
      and `academic_year`, `count(*)` and
      `sum(cast(farm_fingerprint(to_json_string(t)) as bignumeric))`.
- [ ] **Step 2: Rewrite the Internal branch.** It selects from the intermediate
      as `t`, inner joins the extract spine on `academic_year`,
      `student_number`, `entrydate` and `_dbt_source_project` with
      `iready_subject = 'Reading'`, and left joins
      `int_students__course_enrollments` on `t.ela_section_cc_dcid = c.cc_dcid`
      and source project. Follow the Aimline branch line for line:
      `mclass_student_number` and `period` are filled only when
      `t.measure_standard is not null`, `scheduled` is
      `if(t.is_scheduled, 1, 0)`, `expected_round_number` is cast to string.
- [ ] **Step 3: Delete `stint_candidates`, `stint_anchors` and `picked_stints`**
      from the dashboard model. No branch reads them now.
- [ ] **Step 4: Build** the intermediate and the dashboard. Expected: all PASS,
      the dashboard's own tests included.
- [ ] **Step 5: Compare.** Run Step 1's query on the dev build. Expected: all
      groups equal to prod. A difference limited to students whose stints
      changed since the spine's rebuild is timing; anything else is logic, so
      fix the intermediate.
- [ ] **Step 6: Layer check.** `git -C <wt> diff origin/main > <scratch>/i.diff`
      then
      `uv run python scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratch>/i.diff`
      from `<wt>`. Delete each baseline line it reports as no longer occurring.
      Expected after that: exit 0.
- [ ] **Step 7: Commit.**
      `refactor(dbt): the DIBELS dashboard's Internal rows read one intermediate`

### Task 3: Reference doc, skill, checks, push and PR

**Files:**

- Modify: `docs/models/dibels-dashboard-data-model.md`
- Modify: `.claude/skills/dibels-dashboard/references/model-architecture.md`

- [ ] **Step 1: Reference doc.** Add "Internal rows come from one intermediate"
      beside the Benchmark and Aimline sections. Update any passage that says
      the Internal rows are built inside the dashboard model.
- [ ] **Step 2: Skill.** Add "The Internal branch reads one intermediate", and
      add the model to the enrollment-source table. Remove "The Internal branch
      still builds its rows inline" from the Aimline section.
- [ ] **Step 3: Lint.** From `<wt>`:
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <every file this branch adds or changes> </dev/null`.
      Expected: no lint issues.
- [ ] **Step 4: Measure.** Slot-ms of Step 1's query on prod and on the dev
      build, for the PR body (#6558's "done when").
- [ ] **Step 5: Commit**, ask the owner the push question, push, and open the PR
      from `.github/pull_request_template.md` with an "Owner decisions" heading
      holding the 4 items under _Not in this plan_.
