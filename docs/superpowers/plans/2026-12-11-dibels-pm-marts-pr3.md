# DIBELS PM marts, PR 3: PM scores

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Land DIBELS PM score rows in `fct_assessment_scores_enrollment_scoped`
at 3 response types, with the Internal and Aimline verdicts, and keep every
DIBELS Benchmark Cube number unchanged on queries that name `test_type` or a
window.

**Architecture:** A `dibels_pm` branch in `int_assessments__benchmark_scores`
builds `standard`, `group` and `overall` PM rows from the probes and joins each
grain's verdicts from `int_assessments__dibels_pm_expected`. The fact gains a
4th branch for those rows, keyed onto the PM round administrations PR 2 built
and resolved to a section through the `dibels_pm` rows the resolver already
holds. Cube gains `test_type` in its rollup.

**Tech Stack:** dbt (BigQuery), Cube YAML, pytest for the Cube schema tests.

**Spec:** `docs/superpowers/specs/2026-12-11-dibels-pm-marts-design.md`
(sections _Scores_, _Decisions_, _Verification_ PR 3). Earlier plans:
`docs/superpowers/plans/2026-12-11-dibels-pm-marts-pr1.md`, `...-pr2.md`.

## Global Constraints

- Nothing in a commit, PR or issue names a student. Counts under 10 read `<10`.
- The PR body says `Closes #6625`: this branch is linked to it and closes it on
  merge.
- Existing `assessment_score_key` and `assessment_administration_key` values do
  not change. PM rows hash in their own branch.
- Every new fact column is tagged `config.meta.contains_pii: true`
  (student-level content) and synced to Cube with
  `uv run --with ruamel.yaml scripts/sync_cube_descriptions.py`.
- The fact is a table mart: new columns carry no FK constraints.
- Apply the A, S and R rules to changed lines only.
- Build from the worktree with
  `uv run dbt build --project-dir src/dbt/kipptaf --select <changed upstreams + models> --defer --state /workspaces/teamster/src/dbt/kipptaf/target/prod --favor-state`.
  Always select every upstream the branch changed.
- Before pushing, ask the `dibels-dashboard` skill's question about the skill
  and the reference document (PM verdicts become Cube-visible).

## Decisions taken in this plan (confirm before Task 1)

- **D1. A branch in `int_assessments__benchmark_scores`, not a sibling model**
  (A4: 1 model per grain). PM rows carry `score_source = 'dibels_pm'`. Its other
  readers (`rpt_gsheets__assessment_roster`, `fct_student_subjects_annual`,
  `int_assessments__score_anchors`) filter on `score_source = 'dibels'` or on
  iready and star, so none of them picks up PM rows. The fact still needs its
  own PM branch: its vendor branch hashes `score_source` into the administration
  key, and the PM round administrations hash `'dibels'`.
- **D2. `is_two_rounds_below_aimline` sits on `standard` rows, not `overall`
  rows.** The source, `missed_aimline_consecutive`, is set per measure standard;
  no round-level value exists. Putting it on `overall` rows would need a new
  rollup rule ("any standard"), which is T&L's call. This departs from the spec
  and needs the user's yes.
- **D3. No view filter on PM rows.** `test_type`, the PM assessment row and the
  round labels already tell PM from Benchmark; a DIBELS query that names none of
  them combines both, as any query that drops a dimension does. The rollup gains
  `test_type` and the view's `ai_context` says to use it. The spec's anti-goal
  is reworded to match (spec revision, 2026-12-11).
- **D4. A probe with 2 rows at one round and standard (`<10` keys in prod) lands
  twice**, once per test date, with verdicts only on the row whose date matches
  the expected row. Each row is a real sitting; `assessment_score_key` hashes
  `test_date`, so both keep unique keys.

## Review Focus

1. A student covered by only one method: the other method's verdict columns are
   null, never false.
2. A round where the first measure standard of a code was not sat: the `group`
   and `overall` rows still take the verdict from a sat row (Task 1's ranks).
3. A probe scored by both methods lands once, not twice (Task 2 grain test).
4. A DIBELS Cube query grouped or filtered by `test_type` or window returns the
   same Benchmark numbers as on `main` (Task 4).
5. PM rows that resolve no section drop out of the fact, the same as every other
   vendor score; the drop count is reported, not silent (Task 3 Step 5).

---

### Task 1: Rank columns on `int_assessments__dibels_pm_expected`

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__dibels_pm_expected.sql`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__dibels_pm_expected.yml`

**Interfaces:**

- Produces: `rn_measure_name_code` (int64) and `rn_round` (int64). Both
  `row_number()` over the round label (`expected_round_label`), ordered
  `client_date is null, expected_measure_standard`, so a sat row ranks 1.
  - `rn_measure_name_code`: partition by `academic_year`, `student_number`,
    `expected_round_label`, `model_type`, `expected_measure_name_code`.
  - `rn_round`: partition by `academic_year`, `student_number`,
    `expected_round_label`, `model_type`.

- [ ] **Step 1: Write the failing unit test**
      `int_assessments__dibels_pm_expected__rank_prefers_sat_row`. 1 student, 1
      round, 1 code with 2 standards: the alphabetically first standard is
      unsat, the second is sat. Expect `rn_measure_name_code = 1` and
      `rn_round = 1` on the sat row, `2` on the unsat row.
- [ ] **Step 2: Run it; expect a compile failure** naming the missing columns:
      `uv run dbt build --project-dir src/dbt/kipptaf --select int_assessments__dibels_pm_expected,test_type:unit ...`.
- [ ] **Step 3: Add both columns** as the last items of the final select (S6
      window functions), with descriptions saying downstream filters `= 1` to
      read one row per code or round.
- [ ] **Step 4: Run the unit test and the model's data tests; expect PASS.**
- [ ] **Step 5: Commit**
      `feat(dbt): rank DIBELS PM expected rows per code and round`.

### Task 2: `dibels_pm` branch in `int_assessments__benchmark_scores`

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__benchmark_scores.sql`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__benchmark_scores.yml`
- Check: every `select *` reader of the model, whose contract gains the new
  columns (`marts/CLAUDE.md`, last paragraph).

**Interfaces:**

- Consumes: Task 1's ranks; `int_assessments__dibels_all_assessments` PM probes
  (`assessment_type = 'PM'`, `rn_highest = 1`, `round_number is not null`); the
  `dibels_pm_round_label(admin_season, round_number)` macro; the vendor subject
  crosswalk row for `('amplify', 'DIBELS')`, as `int_assessments__score_anchors`
  reads it.
- Produces: PM rows with `score_source = 'dibels_pm'`,
  `source_system = 'amplify'`, `raw_subject = 'DIBELS'`,
  `test_type = 'Progress Monitoring'`, `module_code = 'Composite'` and
  `administration_period` = the round label, inside the model's existing grain
  test (no change to its columns). The 6 verdict columns below are new on the
  model, null on the iready, star and dibels branches. `illuminate_subject_area`
  comes from the model's existing crosswalk join, so the PM branch sets only
  `raw_subject`.

  | Column                        | Type    | Rows     | Source                                            |
  | ----------------------------- | ------- | -------- | ------------------------------------------------- |
  | `response_type`               | string  | all      | `standard`, `group`, `overall`                    |
  | `response_type_code`          | string  | all      | measure standard / measure code / null            |
  | `response_type_description`   | string  | all      | `measure_name` / code name / `Composite`          |
  | `test_date`                   | date    | all      | probe `client_date`; `max()` on group and overall |
  | `scale_score`                 | numeric | standard | `measure_standard_score`                          |
  | `is_mastery`                  | bool    | all      | Internal: standard / code / round verdict `= 1`   |
  | `is_aimline_met`              | bool    | all      | Aimline: same 3 grains `= 1`                      |
  | `aimline_score_goal`          | numeric | standard | Aimline `goal`                                    |
  | `is_padded_benchmark_met`     | bool    | standard | Internal `met_admin_benchmark_goal = 1`           |
  | `is_next_benchmark_met`       | bool    | standard | Aimline `met_admin_benchmark_goal = 1`            |
  | `is_two_rounds_below_aimline` | bool    | standard | Aimline `missed_aimline_consecutive = 1` (D2)     |
  | `aimline_round_category`      | string  | overall  | Aimline `aimline_round_category`                  |

  The verdict sources by grain: `standard` = `met_measure_standard_goal`,
  `group` = `met_measure_name_code_goal` on `rn_measure_name_code = 1`,
  `overall` = `met_pm_round_overall_criteria` on `rn_round = 1`. Each method
  joins as its own `left join` filtered `model_type = 'Internal'` or `'Aimline'`
  and `client_date is not null`, so an uncovered method leaves nulls. Standard
  rows join on year, student, project, round label, measure standard and
  `client_date = test_date` (D4). Each boolean is `<source> = 1`, which keeps a
  null source null.

- [ ] **Step 1: Write the unit tests** in the yml:
      `..._probe_both_methods_lands_once` (one probe, both methods sat: 1
      standard row with both verdicts set), `..._internal_only_nulls_aimline`
      (Internal-only student: `is_aimline_met` null on all 3 grains),
      `..._group_and_overall_from_sat_row` (Task 1's fixture shape: group and
      overall verdicts come from the sat row).
- [ ] **Step 2: Run them; expect failure** (columns missing).
- [ ] **Step 3: Add the branch.** CTEs: `dibels_pm_probes`,
      `dibels_pm_internal`, `dibels_pm_aimline` (sat expected rows per method),
      then the 3 grains as 3 more `union all` members of the existing union,
      with identical column order (S17); pad the 6 new columns on the old
      branches. The group and overall `group by` aggregates `max(client_date)`
      (a measure, not a collapse, A5).
- [ ] **Step 4: Document the 6 columns** in the yml with which rows carry them,
      and check the existing grain test and `accepted_values` still cover the
      new rows. Fix any `select *` reader's contract.
- [ ] **Step 5: Build the model and its tests; expect PASS.** Then check in dev:
      standard rows equal the probe count (115,145 rows as of 2026-12-11, give
      or take new loads), and `countif(is_mastery is not null)` on standard rows
      equals the Internal sat count (63,729).
- [ ] **Step 6: Commit**
      `feat(dbt): add DIBELS PM score rows to int_assessments__benchmark_scores`.

### Task 3: PM branch in `fct_assessment_scores_enrollment_scoped`

**Files:**

- Modify:
  `src/dbt/kipptaf/models/marts/facts/fct_assessment_scores_enrollment_scoped.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/facts/properties/fct_assessment_scores_enrollment_scoped.yml`

**Interfaces:**

- Consumes: Task 2's rows, `where score_source = 'dibels_pm'`.
- Produces: 6 new fact columns, null on the 3 existing branches:
  `is_aimline_met`, `aimline_score_goal`, `is_padded_benchmark_met`,
  `is_next_benchmark_met`, `is_two_rounds_below_aimline`,
  `aimline_round_category`. PM rows reuse `is_mastery`, `scale_score`,
  `response_type`, `response_type_code`, `response_type_description`.
- Keys on the PM branch:
  - `assessment_score_key`:
    `generate_surrogate_key(["'dibels_pm'", "pm._dbt_source_project", "pm.student_number", "pm.academic_year", "pm.administration_period", "pm.response_type", "pm.response_type_code", "pm.test_date"])`.
  - `assessment_administration_key`:
    `assessment_administration_key("'dibels'", "'Composite'", "null", "pm.academic_year", "pm._dbt_source_project", "pm.administration_period", "null", "'Progress Monitoring'")`,
    the same inputs PR 2's administrations hash.
  - Section: `inner join` the resolver on student, year,
    `administration_period`, `illuminate_subject_area = sr.subject_area`,
    project, and `sr.source_type = 'dibels_pm'`. `term_key` from the same
    reporting-terms `left join` the vendor branch uses.

- [ ] **Step 1: Write the unit test**
      `fct_assessment_scores_enrollment_scoped__dibels_pm_row`: 1 PM standard
      row plus its resolver row; expect the PM administration key and the 6 new
      columns. Mock the other branches empty.
- [ ] **Step 2: Run it; expect failure** (columns missing).
- [ ] **Step 3: Add the branch and the null pads** (S17: same order in all 4
      branches). Add the 6 columns to the contract yml with `data_type`,
      descriptions saying which rows carry them, and `contains_pii: true`.
- [ ] **Step 4: Build Task 1–3 models plus the fact and its tests; expect
      PASS.** `unique` on `assessment_score_key` must pass at error.
- [ ] **Step 5: Check in dev.** 0 PM rows with an administration key missing
      from `dim_assessment_administrations`. Report the PM rows Task 2 built
      that the resolver dropped, by region (Review Focus 5).
- [ ] **Step 6: Commit**
      `feat(dbt): add DIBELS PM rows to the enrollment-scoped scores fact`.

### Task 4: Cube

**Files:**

- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_scores.yml`
- Modify:
  `src/cube/model/views/student_assessments/student_assessment_scores_view.yml`
- Modify: the expectations view and `round_status` member descriptions PR 2 left
  saying PM rows have no score (grep `no Composite score` and `Benchmark row`
  under `src/cube/model/`).

**Interfaces:**

- Consumes: Task 3's rows. No new Cube members: PM tiles are Cristina's (#6461,
  a spec non-goal), and she is the reader of the 6 new fact columns.
- Produces: `student_assessment_administrations.test_type` in
  `proficiency_rollup`; a sentence in the scores view's `ai_context` that a
  DIBELS question filters or groups by `test_type` (D3).

- [ ] **Step 1: Capture baseline numbers** on `main`'s Cube for DIBELS:
      `count_taken`, `count_proficient` by region and `administration_period`,
      and by region and `test_type`, current and prior year. Save them in the
      session scratchpad.
- [ ] **Step 2: Add `test_type` to the rollup's dimensions**, the `ai_context`
      sentence, and register its key phrase in `PHRASES` in
      `tests/cube/test_cube_schema.py`. Run the sync script for the 6 new fact
      columns' tags.
- [ ] **Step 3: Run** `uv run --with ruamel.yaml pytest tests/cube/` after
      `npm ci` in `src/cube`; expect all pass, none skipped.
- [ ] **Step 4: Compare on the branch staging deployment.** Step 1's numbers
      match with `test_type = 'Benchmark'`; a
      `test_type = 'Progress Monitoring'` query returns PM rows; `dry_run` shows
      a `test_type` query hits the rollup; the pre-aggregation build stays
      inside its `build_range`.
- [ ] **Step 5: Commit** `feat(cube): add test_type to the scores rollup`.

### Task 5: Verification against the dashboard, docs and skill

**Files:**

- Modify: `docs/models/dibels-dashboard-data-model.md`
- Modify: `.claude/skills/dibels-dashboard/references/model-architecture.md` and
  `references/diagnosing.md`

- [ ] **Step 1: Compare counts.** Per region, grade and round for the current
      year, Cube's PM tested and met (`is_mastery`, `is_aimline_met`) distinct
      students against `rpt_tableau__dibels_dashboard`'s distinct students per
      method. Name every difference with its cause.
- [ ] **Step 2: Update the reference doc** (where PM scores now live, the 6
      columns, D2 and D3) and the skill (the new model in the PM chain, the Step
      1 comparison as a dated QA measurement in `diagnosing.md`).
- [ ] **Step 3: Lint** every changed SQL, YAML and markdown file with
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`.
- [ ] **Step 4: Commit**
      `docs: DIBELS PM scores in the reference doc and skill`.
