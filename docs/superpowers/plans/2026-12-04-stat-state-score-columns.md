# STAT state score columns Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** State test rows on `fct_assessment_scores_enrollment_scoped` carry a
band level (`performance_band_label_number`, `mastery_level`, `is_far_below`), a
3-8 vs HS test grade range, and the New Jersey state file's student groups.

**Architecture:** The rules live in the domain int
`int_assessments__state_scores` (A12), which gains `mastery_level`,
`is_far_below`, `test_grade_range` and `is_iep`. The fact's `state_union` CTE
and state branch select them in place of today's null pads, and the internal and
vendor branches pad the 5 new columns with typed nulls. The three band columns
are Cube twins, so their Cube descriptions change in the same commit.

**Tech Stack:** dbt (BigQuery), dbt unit tests, Cube YAML, pytest
(`tests/cube/`).

**Spec:** `docs/superpowers/specs/2026-12-04-stat-state-score-columns-design.md`

Worktree for every path below:
`/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-stat-state-score-columns`
(written `<wt>`). Run every command from `<wt>`.

## Global Constraints

- Band rule (December 1, 2026 decision; NJGPA ruling December 4): At/Above when
  `is_proficient`; Approaching when `is_approaching_int = 1`; Below for every
  other non-null `performance_level`; null when `performance_level` is null.
  NJGPA has no Approaching band.
- `is_far_below` = `performance_level = 1 and not is_proficient`.
- `test_grade_range` = `'HS'` for module codes ALG02, GEO01, MATGP, ELA09,
  ELA10, ELA11, ELAGP, SCI11, and for ALG01 when
  `coalesce(grade_level_when_assessed, test_grade) >= 9`; `'3-8'` for every
  other state row.
- Student groups come from the state file only (no PowerSchool fill). The
  multilingual learner flag is `lep_status`: current learners only.
- New fact column names, exactly: `test_grade_range`, `state_race_ethnicity`,
  `is_state_current_multilingual_learner`, `is_state_iep`, `is_state_504`. Each
  carries `config: meta: contains_pii: true`.
- No internal (Illuminate, Focus) or vendor row changes value. No new Google
  Sheet. Nothing reads `is_below_int`.
- SQL: S6 and S7 select order, S17 identical column order across `union all`
  branches, S20 comment on the HS code list.
- A twinned description is identical on the dbt column and the Cube member
  (`TWINS` in `tests/cube/test_cube_schema.py`).
- No student row values in commits, PR text or comments; counts under 10 read
  `<10`.
- `uv run` for every dbt and pytest call. Dev builds use
  `--target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`
  (absolute `--state`).

## Review Focus

1. NJGPA level 1 must read Below and Far Below, never Approaching. An upstream
   change that set `is_approaching_int = 1` on NJGPA would silently create an
   Approaching band. Pinned by the NJGPA rows in Task 1's mastery test and by
   Task 3's zero-NJGPA-Approaching check.
2. A score with no performance level must stay null on `mastery_level` and
   `is_far_below`, not Below. Pinned by the null-level row in Task 1's mastery
   test.
3. A row with a level but a null `is_proficient` would fall through to Below.
   Pinned by Task 3's count of such rows, which must be 0.
4. Algebra I with no grade on the state file is 3-8; Algebra I in grade 9 on the
   Florida file is HS (Florida has no `grade_level_when_assessed`). Pinned by
   rows `nj6` and `fl2` in Task 1's grade range test.
5. Internal and vendor rows keep their band values, and the fact's row count and
   keys do not move. Pinned by Task 3's dev-vs-prod comparison.

## Calls this plan makes beyond the spec

- The spec leaves Cube descriptions to the Cube PR. Two edits cannot wait: the
  three band columns are twins, so their Cube member descriptions must match the
  rewritten dbt ones; and the 4 band measures say "Illuminate and Focus
  Assessments only", which is false once state rows carry levels. This PR edits
  those descriptions and the one `PHRASES` entry that pins the old wording. New
  Cube members stay in the Cube PR.
- `test_grade_range` is tagged PII with the other 4 new columns, as the spec's
  "describe and PII-tag the 5 new columns" says.

---

### Task 1: Band, grade range and IEP columns on the state scores int

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__state_scores.sql:141-164`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__state_scores.yml`
  (columns after line 211; `unit_tests:` after line 311)

**Interfaces:**

- Produces (int output columns, read by Task 2): `is_iep` (bool), `is_far_below`
  (bool), `mastery_level` (string: `At/Above`, `Approaching`, `Below`, or null),
  `test_grade_range` (string: `HS` or `3-8`).

- [ ] **Step 1: Write the three failing unit tests**

  Append to `unit_tests:`, following the 2 existing tests' shape: dict `given`
  rows on `ref("int_assessments__state_nj_scores")` (key `state_student_id`) and
  `ref("int_fldoe__all_assessments")` (key `student_id`; its columns are
  `test_code` and `grade_level`, which the int renames), and
  `ref("stg_google_sheets__assessments__vendor_subject_crosswalk")` with
  `rows: []`. Every `expect` row lists `state_student_id` plus the asserted
  columns, `null` where empty.

  `int_assessments__state_scores__mastery_level` (given: `assessment_name`,
  `performance_level`, `is_proficient`, `is_approaching_int`; expect:
  `mastery_level`, `is_far_below`):

  | id   | assessment_name | level | proficient | approaching | mastery_level | is_far_below |
  | ---- | --------------- | ----- | ---------- | ----------- | ------------- | ------------ |
  | nj1  | NJSLA           | 5     | true       | 0           | At/Above      | false        |
  | nj2  | NJSLA           | 4     | true       | 0           | At/Above      | false        |
  | nj3  | NJSLA           | 3     | false      | 1           | Approaching   | false        |
  | nj4  | NJSLA           | 2     | false      | 0           | Below         | false        |
  | nj5  | NJSLA           | 1     | false      | 0           | Below         | true         |
  | nj6  | NJSLA Science   | 3     | true       | 0           | At/Above      | false        |
  | nj7  | NJSLA Science   | 2     | false      | 1           | Approaching   | false        |
  | nj8  | NJSLA Science   | 1     | false      | 0           | Below         | true         |
  | nj9  | NJGPA           | 2     | true       | 0           | At/Above      | false        |
  | nj10 | NJGPA           | 1     | false      | 0           | Below         | true         |
  | nj11 | NJSLA           | null  | null       | null        | null          | null         |
  | fl1  | FAST            | 3     | true       | 0           | At/Above      | false        |
  | fl2  | FAST            | 2     | false      | 1           | Approaching   | false        |
  | fl3  | FAST            | 1     | false      | 0           | Below         | true         |

  `int_assessments__state_scores__test_grade_range` (NJ given: `module_code`,
  `grade_level_when_assessed`; FL given: `test_code`, `grade_level`; expect:
  `test_grade_range`):

  | id  | code  | grade | test_grade_range |
  | --- | ----- | ----- | ---------------- |
  | nj1 | ALG01 | 8     | 3-8              |
  | nj2 | ALG01 | 9     | HS               |
  | nj3 | GEO01 | 9     | HS               |
  | nj4 | ELA08 | 8     | 3-8              |
  | nj5 | MATGP | null  | HS               |
  | nj6 | ALG01 | null  | 3-8              |
  | fl1 | ALG01 | 8     | 3-8              |
  | fl2 | ALG01 | 9     | HS               |
  | fl3 | SOC08 | 7     | 3-8              |

  `int_assessments__state_scores__is_iep` (NJ given: `iep_status`; FL given: no
  extra column; expect: `is_iep`): `nj1` `Has IEP` → true; `nj2` `No IEP` →
  false; `fl1` → null.

- [ ] **Step 2: Run the tests to see them fail**

  Run:
  `uv run dbt test --select "int_assessments__state_scores,test_type:unit" --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`

  Expected: the 3 new tests fail on the missing columns; the 2 existing tests
  pass.

- [ ] **Step 3: Add the 4 columns to the int's final select**

  S6 order: `is_iep` and `is_far_below` are logicals, so they go after
  `is_annual_state_test` and before the `benchmark_academic_year` case;
  `mastery_level` and `test_grade_range` are cases, so they go after it.
  - `u.iep_status = 'Has IEP' as is_iep`
  - `u.performance_level = 1 and not u.is_proficient as is_far_below`
  - `mastery_level`: `case` with branches in this order: `u.is_proficient` →
    `'At/Above'`; `u.is_approaching_int = 1` → `'Approaching'`;
    `u.performance_level is not null` → `'Below'`; no `else`.
  - `test_grade_range`: `case`, HS code list first, then ALG01 with
    `coalesce(u.grade_level_when_assessed, u.test_grade) >= 9`, `else '3-8'`.
    One S20 comment above the code list naming it as the high school state test
    codes.

- [ ] **Step 4: Describe the 4 columns in the int YAML**

  Add after `is_annual_state_test`, with `data_type` (`boolean` or `string`):
  - `is_iep`: True when the state file's IEP status is Has IEP. Null on Florida
    rows, whose file carries no IEP status.
  - `is_far_below`: True for a level 1 score that is not proficient. Null when
    the score has no performance level.
  - `mastery_level`: The score's level against the state's proficiency cut.
    At/Above when proficient; Approaching at the level directly below the cut
    (NJSLA ELA and math level 3, NJSLA Science level 2, Florida level 2); Below
    at every lower level. NJGPA has no Approaching level, so its level 1 is
    Below. Null when the score has no performance level.
  - `test_grade_range`: Whether a state test is a high school test (HS) or a
    grades 3-8 test (3-8). HS for ALG02, GEO01, MATGP, ELA09, ELA10, ELA11,
    ELAGP and SCI11, and for ALG01 taken in grade 9 or higher; 3-8 for every
    other state test. The grade is the one on the state score file.

- [ ] **Step 5: Run the tests to see them pass**

  Same command as Step 2. Expected: all 5 unit tests on the int pass.

- [ ] **Step 6: Commit**

  `git -C <wt> add -u`, then commit
  `feat(dbt): add band level and grade range to state scores int`.

### Task 2: State columns on the fact, and the twinned Cube descriptions

**Files:**

- Modify:
  `src/dbt/kipptaf/models/marts/facts/fct_assessment_scores_enrollment_scoped.sql`
  (`state_union` lines 68-93; internal branch ~446-451; state branch ~569-575;
  vendor branch ~674-679)
- Modify:
  `src/dbt/kipptaf/models/marts/facts/properties/fct_assessment_scores_enrollment_scoped.yml`
  (band columns 303-333; unit-test input at 542-543)
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_scores.yml`
  (dimensions 142-187; measures 680-781)
- Modify: `tests/cube/test_cube_schema.py:745`

**Interfaces:**

- Consumes: Task 1's int columns `mastery_level`, `is_far_below`,
  `test_grade_range`, `is_iep`, plus the existing `performance_level` (int64),
  `race_ethnicity` (string), `lep_status` (bool), `is_504` (bool).
- Produces (fact columns, read by the Cube PR): `performance_band_label_number`
  (numeric), `mastery_level` (string), `is_far_below` (bool), `test_grade_range`
  (string), `state_race_ethnicity` (string),
  `is_state_current_multilingual_learner` (bool), `is_state_iep` (bool),
  `is_state_504` (bool).

- [ ] **Step 1: Convert the fact's unit-test mock of the int to SQL**

  In `test_fct_assessment_scores_enrollment_scoped_module_goal_rule`, the input
  `ref("int_assessments__state_scores")` is `rows: []`. A dict mock is built
  from the deferred prod relation, which lacks Task 1's columns, so it breaks
  once the fact selects them, in CI even if it passes locally. Replace it with
  `format: sql` and a `rows: |` select of typed nulls with `limit 0`, one column
  for each the fact reads: `student_number` int64, `academic_year` int64,
  `subject_area`, `module_code`, `administration_period`, `assessment_type`,
  `score_source`, `_dbt_source_project`, `performance_level_label`,
  `illuminate_subject_area`, `race_ethnicity`, `mastery_level`,
  `test_grade_range` (string), `scale_score` numeric, `is_proficient`,
  `lep_status`, `is_504`, `is_iep`, `is_far_below` (bool), `test_date` date,
  `performance_level` int64.

- [ ] **Step 2: Select the columns in the fact**

  - `state_union`: add `mastery_level`, `is_far_below`, `test_grade_range` as
    plain columns; `race_ethnicity as state_race_ethnicity`,
    `lep_status as is_state_current_multilingual_learner`,
    `is_iep as is_state_iep`, `is_504 as is_state_504` with the other renames;
    `cast(performance_level as numeric) as performance_band_label_number` beside
    the existing `cast(null as numeric) as percent_correct` (ST06 puts casts
    after plain columns).
  - State branch: replace the 3 null pads with
    `su.performance_band_label_number`, `su.mastery_level`, `su.is_far_below`,
    then add `su.test_grade_range`, `su.state_race_ethnicity`,
    `su.is_state_current_multilingual_learner`, `su.is_state_iep`,
    `su.is_state_504`.
  - Internal and vendor branches: after `is_far_below`, add
    `cast(null as string) as test_grade_range`,
    `cast(null as string) as state_race_ethnicity`,
    `cast(null as bool) as is_state_current_multilingual_learner`,
    `cast(null as bool) as is_state_iep`, `cast(null as bool) as is_state_504`,
    in that order (S17).

- [ ] **Step 3: Rewrite the 3 band descriptions, dbt and Cube together**

  Use this text on the fact column and its Cube dimension, identically:

  `performance_band_label_number`: replace "Illuminate and Focus Assessments
  only; null for every other source." with "Illuminate and Focus Assessments and
  state tests only; null for every other source. On a state test, the state's
  performance level." Keep the rest of the description.

  `mastery_level`:

  > The band's level relative to its set's mastery band. At/Above is the mastery
  > band and every band above it; Approaching is every band below it labeled
  > Level 2 on a Focus Assessments set, the band directly below the mastery band
  > on an Illuminate set, or the level directly below the state's proficiency
  > cut on a state test (NJGPA has none); Below is every other band. Illuminate
  > and Focus Assessments and state tests only; null for every other source, for
  > not-taken rows, for a state score with no level, and when an Illuminate or
  > Focus Assessments band set's setup breaks the rule's assumptions.

  `is_far_below`:

  > True for the lowest band of a set when it is not a mastery band; on a state
  > test, level 1 when not proficient. Illuminate and Focus Assessments and
  > state tests only; null for every other source, for not-taken rows, for a
  > state score with no level, and when an Illuminate or Focus Assessments band
  > set's setup breaks the level rule's assumptions.

  Update the fact's YAML comment above `mastery_level` to name both sources:
  `int_assessments__performance_band_union` for internal rows and
  `int_assessments__state_scores` for state rows.

  In the Cube file, change "Illuminate and Focus Assessments only." to
  "Illuminate and Focus Assessments and state tests only." in
  `count_students_banded`, `pct_students_at_level`, `pct_students_below` and
  `pct_students_far_below`. In `tests/cube/test_cube_schema.py:745`, change the
  `performance_band_label_number` phrase to "Illuminate and Focus Assessments
  and state tests only; null for every other source".

- [ ] **Step 4: Describe the 5 new fact columns**

  Add after `is_far_below`, each with `data_type` and
  `config: meta: contains_pii: true`:
  - `test_grade_range` (string): Whether a state test is a high school test (HS)
    or a grades 3-8 test (3-8). HS for ALG02, GEO01, MATGP, ELA09, ELA10, ELA11,
    ELAGP and SCI11, and for ALG01 taken in grade 9 or higher; 3-8 for every
    other state test. The grade is the one on the state score file. Null for
    every other source.
  - `state_race_ethnicity` (string): The student's race and ethnicity as the New
    Jersey state score file reports it, in the state's letter code. Null on
    Florida state rows and for every other source.
  - `is_state_current_multilingual_learner` (boolean): True when the New Jersey
    state score file marks the student a current multilingual learner. Current
    learners only; NJDOE's reporting group also counts former learners exited
    within 4 years. Null on Florida state rows and for every other source.
  - `is_state_iep` (boolean): True when the New Jersey state score file reports
    an IEP. Null on Florida state rows and for every other source.
  - `is_state_504` (boolean): True when the New Jersey state score file reports
    a 504 plan. Null on Florida state rows and for every other source.

- [ ] **Step 5: Run the unit tests downstream of the int**

  Run:
  `uv run dbt test --select "int_assessments__state_scores+,test_type:unit" --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`

  Expected: every selected unit test passes.

- [ ] **Step 6: Run the Cube schema tests**

  Run `npm ci` in `<wt>/src/cube` once, then
  `uv run pytest tests/cube/ -q -rs 2>&1 | tail -n 30`.

  Expected: all pass, 0 skipped (a skip means `node_modules` is missing and the
  compile test did not run).

- [ ] **Step 7: Commit**

  `git -C <wt> add -u`, then commit
  `feat(dbt): add state band, grade range and groups to scores fact`.

### Task 3: Verify against prod data

**Files:** none changed unless a check fails.

**Interfaces:**

- Consumes: the dev builds of both models.
- Produces: the counts quoted in Task 4's PR body.

- [ ] **Step 1: Build both models into the dev schemas**

  Invoke `dbt-local-dev` first. Then, with `run_in_background`:
  `uv run dbt build --select int_assessments__state_scores fct_assessment_scores_enrollment_scoped --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`

  Expected: both models build, the contract holds, and every data and unit test
  passes.

- [ ] **Step 2: Check the band table on the dev int**

  BigQuery MCP, on the dev int, state rows with a scale score: count by
  `assessment_name`, `starts_with(module_code, 'SCI')`, `performance_level`,
  `mastery_level`, `is_far_below`. Pass when every cell matches the spec's band
  table, NJGPA has 0 Approaching rows, and 0 rows have a `performance_level`
  with a null `is_proficient`.

- [ ] **Step 3: Check the grade range on the dev int**

  Count by `score_source`, `module_code`, `test_grade_range`. Pass when HS
  appears only on the 8 HS codes and on ALG01, and ALG01 splits by grade. Also
  count non-null `race_ethnicity`, `lep_status`, `is_iep` and `is_504` by
  `score_source`: 0 on `state_fl`, populated on `state_nj`.

- [ ] **Step 4: Compare the dev fact with prod**

  Join the dev fact to `kipptaf_marts.fct_assessment_scores_enrollment_scoped`
  on `assessment_score_key`. Pass when:
  - row counts are equal and no key is unmatched on either side;
  - on rows where dev `test_grade_range` is null (internal and vendor), the 3
    band columns differ on 0 rows (compare with `format('%T', ...)`);
  - on rows where dev `test_grade_range` is not null (state), prod's 3 band
    columns are all null, every dev row with a `performance_band_label_number`
    has a `mastery_level`, and each of the 4 group columns has non-null values
    (the renames carried them through).

- [ ] **Step 5: List the Cube users of the band members**

  `rg -n 'mastery_level|is_far_below|count_students_banded|pct_students_(at_level|below|far_below)|performance_band_label_number' src/cube scripts/cube_validation -g '!node_modules'`.
  Record each validation comparison or view that reads one. Each now includes
  state rows unless it filters by source.

### Task 4: Pull request

**Files:** none.

- [ ] **Step 1: Lint**

  From `<wt>`:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <the 6 touched files and this plan> </dev/null`.
  Fix lint findings; formatting is the commit hook's.

- [ ] **Step 2: Push and open the PR**

  `git -C <wt> push`. Body from `.github/pull_request_template.md`, with
  `Refs #6577` (not `Closes`), and in Reviewer Notes:
  - "Owner decisions": the 5 new fact columns and their names; filling the 3
    band columns on state rows.
  - Known STAT differences: Florida level 2 and NJSLA Science level 2 read
    Approaching here and B/FB in STAT.
  - The Cube users from Task 3, Step 5, and that unfiltered band measures now
    include state rows.
  - Task 3's checks as counts (under 10 read `<10`).

- [ ] **Step 3: Label and check**

  Add the `needs-model-owner` label and the labels the PR's type and source
  systems call for. Read back the PR title, body and labels. Offer to watch CI
  and to answer the `claude-review` findings.
