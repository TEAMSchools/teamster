# STAT and APM mart columns Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** The assessment and section marts carry what Cube needs to rebuild STAT
and the i-Ready APM: NJDOE multilingual learner, growth percentile, test band,
economic disadvantage and gender on state rows; a current-subject section flag;
i-Ready exempt and Magoosh flags; an i-Ready course flag; percent progress and a
latest-sitting flag on i-Ready rows.

**Architecture:** Every rule lives in a domain int (`int_assessments__*`,
`int_students__*`), and the marts select it (A12). The state-file student groups
are conformed in `int_assessments__state_nj_scores`, which joins kipptaf's
Pearson staging wrappers on `studenttestuuid` instead of editing the frozen
Pearson package (Gate 0). Only Cambium gender (Task 8.2) touches a source
package and needs staged district copies.

**Tech Stack:** dbt (BigQuery), dbt unit tests, singular data tests, pytest
(`tests/cube/`), Cube sync script.

**Spec:** `docs/superpowers/specs/2026-12-16-stat-apm-mart-columns-design.md`
(extends
`docs/superpowers/specs/2026-12-04-stat-state-score-columns-design.md`).

Worktree for every path below:
`/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-stat-state-score-columns`
(written `<wt>`), branch `anthonygwalters/feat/claude-stat-state-score-columns`,
PR #6598. Paths below are relative to `<wt>`.

## Global Constraints

- NJDOE multilingual learner: `nj_ml_status` in `Y`, `F1`, `F2`, `F3`, `F4`.
  `lep_status` keeps meaning current learners; nothing in this plan changes it.
- State groups come from the state file only. No PowerSchool or Focus fill.
  Florida rows stay null on every state-group column.
- Band rule (S1, December 16): grade 3 and 4 tests are ES; HS where
  `test_grade_range` is HS (the existing code list, plus ALG01 at grade 9 or
  higher); MS otherwise. No sheet and no override list.
- Fact names, exactly: `is_state_multilingual_learner` (replaces
  `is_state_current_multilingual_learner`), `test_school_level` (replaces
  `test_grade_range`), `student_growth_percentile`,
  `is_state_economically_disadvantaged`, `state_gender`,
  `percent_progress_to_typical_growth`, `percent_progress_to_stretch_growth`,
  `is_latest_in_round`. Elsewhere: `is_current_subject_section_enrollment`,
  `is_magoosh`, `is_iready_exempt`, `dim_courses.is_iready`.
- Every new mart column has `data_type`, a description, and
  `config.meta.contains_pii`: `true` on every student-level column, `false` on
  `dim_courses.is_iready`. All 4 marts touched are Cube-read, so an untagged
  column fails `test_cube_read_mart_columns_are_tagged`.
- The scores fact keeps its grain, its key and its row count. Columns are added
  to all 4 outer `union all` branches in the same position (S17). Final fact
  column block between `is_far_below` and `is_progress_goal_met`, in order:
  `test_school_level`, `student_growth_percentile`, `state_race_ethnicity`,
  `is_state_multilingual_learner`, `is_state_iep`, `is_state_504`,
  `is_state_economically_disadvantaged`, `state_gender`,
  `proficiency_level_change_since_first_period`,
  `proficiency_level_change_since_second_period`,
  `percent_progress_to_typical_growth`, `percent_progress_to_stretch_growth`,
  `is_latest_in_round`.
- SQL rules: S6/S7 select order, S17 union padding with `cast(null as <type>)`,
  S20 comment on every business-rule literal, no `qualify`, A10 joins on
  `_dbt_source_project` between regional unions.
- A mocked upstream that gains a column in this PR is mocked with `format: sql`.
  Every `expect` row lists the same columns.
- No student-level values (names, student numbers, ids, row samples) in commits,
  PR text, comments or agent output. Counts only.
- `uv run` for every dbt and pytest call. Never `--target prod`.
- Every `--target staging` command is a shared write to `zz_stg_*`. It is marked
  "Hand to Anthony for go-ahead". Run it only after Anthony authorizes it in the
  turn just before the call, in its own Bash call, with the consent restated in
  plain text first.

### Command shapes used by every task

Dev build (writes only `zz_anthonygwalters_kipptaf_*`). Run from `<wt>`:

```bash
uv run dbt build --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod --select <models> 2>&1 | tail -n 40
```

Unit tests only: the same flags with `dbt test` and
`--select "<model>,test_type:unit"`.

Fact chain. `--favor-state` points every unselected upstream at prod, which
lacks this branch's columns, so any build that includes the fact selects all of:
`int_assessments__state_nj_scores int_assessments__state_scores int_assessments__benchmark_scores fct_assessment_scores_enrollment_scoped`
(written `<fact chain>`).

Lint before each commit, from `<wt>`:

```bash
/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed files> </dev/null
```

Parity query (BigQuery MCP `execute_sql_readonly`). `except distinct` matches by
position, so list the columns in the same order on both sides:

```sql
select
    (select count(*) from `teamster-332318.<dev table>`) as n_dev,
    (select count(*) from `teamster-332318.<prod table>`) as n_prod,
    (
        select count(*)
        from (
            select <cols> from `teamster-332318.<dev table>`
            except distinct
            select <cols> from `teamster-332318.<prod table>`
        )
    ) as n_dev_only,
    (
        select count(*)
        from (
            select <cols> from `teamster-332318.<prod table>`
            except distinct
            select <cols> from `teamster-332318.<dev table>`
        )
    ) as n_prod_only
```

Pass: `n_dev = n_prod`, and both `_only` counts are 0. The prod tables rebuild
on a cron (`30 0,10,13,15,17 * * *` for the assessment marts). If a count is
off, re-run the prod side alone before reading it as a regression.

Fact parity columns (present in prod and unchanged by this PR):
`assessment_score_key, assessment_administration_key, term_key, student_section_enrollment_key, test_date_key, scale_score, percent_correct, national_percentile, proficiency_level, is_mastery, response_type, response_type_code`.
Dev table
`zz_anthonygwalters_kipptaf_marts.fct_assessment_scores_enrollment_scoped`, prod
`kipptaf_marts.fct_assessment_scores_enrollment_scoped`.

Commit form: `git -C <wt> add -u` (plus `git -C <wt> add <new files>` for new
files), then `git -C <wt> commit -m "<message>"` ending with the attribution
line the session gives.

## Review Focus

1. A former learner on a 2018 to 2022 Pearson file sits under `njelstatus`, not
   `njmlstatus`. Reading only the newer field would drop 5 years of former
   learners. Pinned by row `p2` in Task 1's `aligned_ml_status` test.
2. A non-learner on a file that carries the status field has a blank status, and
   must read `Not ML`, not null. A file with no status field (PARCC 2015 to
   2018, Pearson NJGPA) must fall back to the current-learner flag, not read
   everyone `Not ML`. Pinned by rows `p4`, `p6`, `p7`, `p8`.
3. Algebra I at grade 8 is MS, at grade 9 HS; a grade 3 or 4 test is ES even
   when the student sits in a K-8 school. Pinned by Task 2's test rows.
4. A student with an ELA main class and an ELA intervention section must have
   the main class flagged, and a future-term section must never beat a started
   one. Pinned by Task 4's rank unit test.
5. Each student, subject, round and region keeps exactly one
   `is_latest_in_round` on the fact. NJ shares one i-Ready relation across
   regions, and `rn_subj_round` partitions by `_dbt_source_relation`, so a
   student id in 2 NJ regions in one year can leave a group with none. Pinned by
   Task 7's group check, which reports that count.

## Calls this plan makes beyond the spec

- Gate 0 (below): the spec's Pearson route cannot ship. Every Pearson score
  model is disabled in all 3 NJ districts (`kippnewark/dbt_project.yml:89-103`,
  `kippcamden/dbt_project.yml:80-94`, `kipppaterson/dbt_project.yml:125-142`),
  so an edit to `int_pearson__all_assessments` or `stg_pearson__njgpa` never
  builds. The spec's rejected route works: kipptaf's `stg_pearson__njsla`,
  `stg_pearson__njsla_science` and `stg_pearson__parcc` carry `studenttestuuid`,
  which the Pearson int also carries; the key (`_dbt_source_project`,
  `studenttestuuid`) has 0 duplicates and 0 nulls across the 3, and every
  non-NJGPA Pearson row matches.
- `aligned_ml_status` is recomputed in `int_assessments__state_nj_scores` for
  both vendors, from a conformed `nj_ml_status` per branch (S9 puts conforming
  in the domain int). The package ints are not edited in Section 1.
- `nj_ml_status` lands on `int_assessments__state_nj_scores` in Task 1, since
  the rule needs it, not in Section 8.
- Pearson NJGPA staging carries no status, economic or gender field, so Pearson
  NJGPA rows (through 2025) fall back to current learners and stay null on
  economic disadvantage and gender. Re-enabling the frozen models is out of
  scope.
- Cambium has 94 rows with `multilingual_learner = 'Y'` and a null
  `nj_ml_status`. Under the NJDOE rule they read `Not ML`. Gate 0 asks Anthony
  to confirm.
- `test_school_level` reads `test_grade_range` through a new `banded` CTE, so
  the high school code list keeps 1 home.
- The rank's tie-breaks go past "active before dropped, latest first": a started
  term before a future one, then the main class (`is_core_section_candidate`)
  before an intervention section, then latest enrollment, longest enrollment,
  larger roster, `cc_dcid`. These mirror `rn_core_subject_year`
  (`int_students__course_enrollments.sql:1015-1033`).
- `int_students__iready_exemptions` is keyed on `discipline` (ELA, Math), the
  fact's subject key, not the i-Ready subject (Reading, Math).
- The extract reads both `is_magoosh` and `is_sipps` from the new model, so the
  SIPPS rule for i-Ready also has 1 home.
- `dim_courses.is_iready` matches the course name `i-Ready%`, as
  `rpt_tableau__iready_apm.sql:127` does. Camden calls `SEM72005G1`-`G4`
  WINBlock and Miami calls them Intervention, so a course-number match would be
  wrong there.
- Section 8 splits into 8.1 (kipptaf-only: economic disadvantage for both
  vendors, Pearson gender) and 8.2 (Cambium gender: package plus staged copies).
  If 8.2 stalls, all of group 8 moves to a follow-up PR, as the spec says,
  unless Anthony chooses to ship 8.1 with Cambium gender null.

---

### Gate 0: Anthony approves the Pearson route and the Cambium rule

- [x] **Step 1: Ask, in plain text, and wait for the answer**

  Answered December 17, 2026: (a) and (c) stand; (b) went the other way. A row
  is `ML` when its status is `Y` or `F1`-`F4`, or when the file's
  current-learner flag is `Y` with a blank status. Task 1's case, and rows `p5`
  and `c2`, read `ML` accordingly.

  Ask Anthony to approve 3 things: (a) the Pearson route above, in place of the
  spec's package edit; (b) the strict NJDOE rule for Cambium's 94 rows (the
  alternative is `ML` when either field says so); (c) Pearson NJGPA falling back
  to current learners. Do not start Task 1 until (a) is answered. If (b) goes
  the other way, change Task 1's case and row `c2` to match.

- [ ] **Step 2: Record the design change in the spec**

  On approval, append a `## Revision 2026-12-16: Pearson route` section to the
  spec naming the 3 decisions. Do not rewrite earlier sections
  (`docs/CLAUDE.md`). Lint, then commit
  `docs(dbt): record the Pearson student-group route`.

---

### Task 1: Multilingual learner to NJDOE's definition (Section 1)

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__state_nj_scores.sql`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__state_nj_scores.yml`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__state_scores.sql`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__state_scores.yml`
- Modify:
  `src/dbt/kipptaf/models/marts/facts/fct_assessment_scores_enrollment_scoped.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/facts/properties/fct_assessment_scores_enrollment_scoped.yml`

**Interfaces:**

- Produces on `int_assessments__state_nj_scores`: `nj_ml_status` (string: `Y`,
  `F1`-`F4` or null), `aligned_ml_status` (string: `ML`, `Not ML` or null, new
  rule).
- Produces on `int_assessments__state_scores`: `is_multilingual_learner` (bool).
- Produces on the fact: `is_state_multilingual_learner` (bool), replacing
  `is_state_current_multilingual_learner`.

- [ ] **Step 1: Write the failing unit test on
      `int_assessments__state_nj_scores`**

  Add `test_int_assessments__state_nj_scores_aligned_ml_status`. Dict inputs
  (every relation exists in prod with these columns):
  `ref('int_pearson__all_assessments')` (keys `_dbt_source_project`,
  `studenttestuuid`, `englishlearnerel`), `ref('stg_pearson__njsla')` and
  `ref('stg_pearson__parcc')` (keys `_dbt_source_project`, `studenttestuuid`,
  `njmlstatus`, `njelstatus`; PARCC has no `njmlstatus`),
  `ref('stg_pearson__njsla_science')` `rows: []`,
  `ref('int_cambium__all_assessments')` (keys `student_test_uuid`,
  `nj_ml_status`, `multilingual_learner`),
  `ref('stg_google_sheets__pearson__student_crosswalk')` `rows: []`. All rows
  `_dbt_source_project: kippnewark`. Expect columns: `student_test_uuid`,
  `nj_ml_status`, `aligned_ml_status`.

  | id  | file    | njmlstatus | njelstatus | current flag | nj_ml_status | aligned_ml_status |
  | --- | ------- | ---------- | ---------- | ------------ | ------------ | ----------------- |
  | p1  | njsla   | Y          | null       | Y            | Y            | ML                |
  | p2  | njsla   | null       | F2         | N            | F2           | ML                |
  | p3  | njsla   | F4         | null       | N            | F4           | ML                |
  | p4  | njsla   | null       | null       | N            | null         | Not ML            |
  | p5  | njsla   | null       | null       | Y            | null         | Not ML            |
  | p6  | parcc   | -          | null       | Y            | null         | ML                |
  | p7  | parcc   | -          | null       | N            | null         | Not ML            |
  | p8  | none    | -          | -          | null         | null         | null              |
  | c1  | cambium | -          | -          | N            | F1           | ML                |
  | c2  | cambium | -          | -          | Y            | null         | Not ML            |

  "current flag" is `englishlearnerel` on Pearson rows and
  `multilingual_learner` on Cambium rows. `p8` has a Pearson int row and no
  staging row (the NJGPA case).

  Also add `stg_pearson__njsla`, `stg_pearson__njsla_science` and
  `stg_pearson__parcc` as `rows: []` inputs to the existing
  `test_int_assessments__state_nj_scores_student_growth_percentile`; a unit test
  must mock every ref.

- [ ] **Step 2: Run it and see it fail**

  Unit-test command on `int_assessments__state_nj_scores`. Expected: the new
  test fails (unknown refs, then wrong values); the SGP test fails on the
  missing inputs until Step 3.

- [ ] **Step 3: Conform the status per vendor in
      `int_assessments__state_nj_scores.sql`**

  Add 2 CTEs before `unioned`:
  - `pearson_student_groups`: `union all` of the 3 kipptaf Pearson staging
    wrappers, each selecting, in this order, `_dbt_source_project`,
    `studenttestuuid`, then `true as has_nj_ml_status_field` for NJSLA and NJSLA
    Science and `false as has_nj_ml_status_field` for PARCC, then
    `coalesce(njmlstatus, njelstatus) as nj_ml_status` for NJSLA and Science and
    `njelstatus as nj_ml_status` for PARCC. One comment above it: the 3 files
    hold every Pearson row except NJGPA, whose staging drops these fields.
  - `pearson`: `p.*`, `g.has_nj_ml_status_field`, `g.nj_ml_status`, from
    `ref("int_pearson__all_assessments") as p` left join
    `pearson_student_groups as g` on
    `p._dbt_source_project = g._dbt_source_project and p.studenttestuuid = g.studenttestuuid`
    (A10).

  In `unioned`: the Pearson branch reads `from pearson`. Remove
  `aligned_ml_status` from both branches. Append to the end of both branches,
  after `student_growth_percentile`: Pearson
  `nj_ml_status, has_nj_ml_status_field`; Cambium
  `nj_ml_status, true as has_nj_ml_status_field`. Task 8.1 inserts its plain
  columns between these 2, so the constant stays last among them (S6) at the
  same position in both branches (S17).

  In the final select: remove `u.aligned_ml_status`; add `u.nj_ml_status` after
  `u.student_growth_percentile`; add, last:

  ```sql
      -- NJDOE counts current learners and learners exited within 4 years
      case
          when u.nj_ml_status in ('Y', 'F1', 'F2', 'F3', 'F4')
          then 'ML'
          when u.has_nj_ml_status_field
          then 'Not ML'
          -- a file with no status field reports current learners only
          when u.multilingual_learner = 'Y'
          then 'ML'
          when u.multilingual_learner is not null
          then 'Not ML'
      end as aligned_ml_status,
  ```

- [ ] **Step 4: Describe the columns**

  In `int_assessments__state_nj_scores.yml`, replace `aligned_ml_status`'s
  description with: "ML when the state file reports the student as a current
  multilingual learner or a former learner exited within 4 years (NJDOE's
  reporting group), Not ML when the file reports neither. A file with no learner
  status field (PARCC, Pearson NJGPA) counts current learners only. Null when
  the file reports nothing." Add `nj_ml_status` (string, `contains_pii: true`):
  "The state file's multilingual learner status: Y for a current learner, F1 to
  F4 for a learner exited 1 to 4 years ago. Null for every other student and on
  files that do not report it." Put the source field names (`njmlstatus`,
  `njelstatus`, `nj_ml_status`) in `config.meta.source_column`.

- [ ] **Step 5: Add `is_multilingual_learner` to
      `int_assessments__state_scores`**

  Final select, with the other logicals after `is_annual_state_test`:
  `u.aligned_ml_status = 'ML' as is_multilingual_learner`. YAML: boolean,
  `contains_pii: true`, "True when the state file reports the student as a
  multilingual learner under NJDOE's definition (see `aligned_ml_status`). Null
  on Florida rows and where the file reports nothing."

- [ ] **Step 6: Rename the fact column**

  `state_union` (`fct_assessment_scores_enrollment_scoped.sql:86`):
  `is_multilingual_learner as is_state_multilingual_learner`, replacing the
  `lep_status` line. Outer branches: rename the column in the state branch
  (`su.is_state_multilingual_learner`) and the alias of the `cast(null as bool)`
  pad in the internal, vendor and DIBELS PM branches. YAML (line 508): rename,
  keep boolean and `contains_pii: true`, description: "True when the New Jersey
  state score file reports the student as a multilingual learner under NJDOE's
  definition: a current learner, or a former learner exited within the last 4
  years. Files that do not report former learners (PARCC, NJGPA before 2026)
  count current learners only. Null on Florida state rows and for every other
  source." Unit test `fct_assessment_scores_enrollment_scoped__dibels_pm_row`:
  in the `int_assessments__state_scores` sql mock, replace
  `cast(null as bool) as lep_status` with
  `cast(null as bool) as is_multilingual_learner`.

- [ ] **Step 7: Sweep the old name**

  `rg -n 'is_state_current_multilingual_learner' <wt> --glob '*.{sql,yml,md}' --glob '!docs/superpowers/**'`
  Expected: no hits.
  `rg -n 'aligned_ml_status|current learner' <wt>/.claude/skills/stat-dash <wt>/docs --glob '*.md' --glob '!docs/superpowers/**'`:
  correct any statement that `aligned_ml_status` means current learners.

- [ ] **Step 8: Run the unit tests and the build**

  Unit tests on `int_assessments__state_nj_scores`,
  `int_assessments__state_scores` and the fact. Expected: all pass. Then dev
  build with
  `--select <fact chain> int_tableau__state_assessments_demographic_comps`.
  Expected: every model and test passes or warns as on main; no error.

- [ ] **Step 9: Check the data**

  1. Parity on `int_assessments__state_nj_scores`
     (`zz_anthonygwalters_kipptaf_assessments` vs `kipptaf_assessments`), cols
     `* except (aligned_ml_status, nj_ml_status)` on dev and
     `* except (aligned_ml_status)` on prod. Expected: equal counts, 0 and 0.
  2. Before and after ML counts for the PR body, by `academic_year`,
     `_dbt_source_project`, `aligned_ml_status`, on dev vs prod
     `int_assessments__state_scores` where `score_source = 'state_nj'`.
     Expected: PARCC years (2015 to 2017) unchanged; NJSLA years rise by the
     former learners; no `Not ML` turns null.
  3. Fact parity on the fact parity columns. Expected: equal, 0 and 0.

- [ ] **Step 10: Lint and commit**

  `feat(dbt): count multilingual learners by NJDOE's definition`

---

### Task 2: Growth percentile and test band (Section 2)

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__state_scores.sql`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__state_scores.yml`
- Modify: the fact SQL and YAML

**Interfaces:**

- Consumes: `int_assessments__state_nj_scores.student_growth_percentile` (int64,
  already in prod).
- Produces on `int_assessments__state_scores`: `student_growth_percentile`
  (int64), `test_school_level` (string: `ES`, `MS`, `HS`). `test_grade_range`
  stays.
- Produces on the fact: `student_growth_percentile` (int64), `test_school_level`
  (string); drops `test_grade_range`.

- [ ] **Step 1: Extend the failing test**

  In `int_assessments__state_scores__test_grade_range`, add `test_school_level`
  to every `expect` row and add rows:

  | id  | code  | test_grade | grade when assessed | test_grade_range | test_school_level |
  | --- | ----- | ---------- | ------------------- | ---------------- | ----------------- |
  | nj1 | ALG01 | -          | 8                   | 3-8              | MS                |
  | nj2 | ALG01 | -          | 9                   | HS               | HS                |
  | nj4 | ELA08 | 8          | 8                   | 3-8              | MS                |
  | nj7 | ELA03 | 3          | 3                   | 3-8              | ES                |
  | nj8 | MAT04 | 4          | 5                   | 3-8              | ES                |
  | nj9 | SCI05 | 5          | 5                   | 3-8              | MS                |
  | fl4 | ELA03 | 3          | -                   | 3-8              | ES                |

  Fill `test_school_level` for the existing rows the same way (HS rows HS, the
  rest MS). Add `student_growth_percentile` to the `__is_iep` test's NJ rows
  (`nj1: 61`, `nj2: null`) and expect it back unchanged, null on `fl1`.

- [ ] **Step 2: Run it and see it fail**

  Expected: the 2 edited tests fail on the missing columns.

- [ ] **Step 3: Implement**

  - NJ branch of `unioned`: add `student_growth_percentile` after
    `aligned_iep_status`. FL branch:
    `cast(null as int64) as student_growth_percentile` in the same position.
  - New CTE `banded` after `unioned`: `select *,` then the existing
    `test_grade_range` case moved from the final select (with its comment),
    `from unioned`. The final select reads `from banded as u`, so every `u.`
    reference stays.
  - Final select: `u.student_growth_percentile` and `u.test_grade_range` join
    the plain-column block; add, with the other cases:

    ```sql
        case
            when u.test_grade_range = 'HS'
            then 'HS'
            -- NJDOE reports grade 3 and 4 tests as elementary
            when u.test_grade in (3, 4)
            then 'ES'
            else 'MS'
        end as test_school_level,
    ```

  - YAML: `student_growth_percentile` int64: "The student's growth percentile on
    the state test, as the state file reports it. Filled on New Jersey rows from
    the spring 2026 file on; null on earlier New Jersey rows and on Florida
    rows." `test_school_level` string: "The school level of the state test
    taken: ES for grade 3 and 4 tests, HS where test_grade_range is HS, MS for
    every other state test. Banded by the test, not by the student's school."

- [ ] **Step 4: Carry both to the fact and drop `test_grade_range`**

  `state_union`: replace `test_grade_range` with `test_school_level` and add
  `student_growth_percentile` (plain block). Outer branches, in the order of the
  Global Constraints block: state branch `su.test_school_level`,
  `su.student_growth_percentile`; internal, vendor, DIBELS PM:
  `cast(null as string) as test_school_level`,
  `cast(null as int64) as student_growth_percentile`. YAML: delete the
  `test_grade_range` entry; add `test_school_level` (string,
  `contains_pii: true`): "The school level of the state test taken: ES for grade
  3 and 4 tests, HS for high school tests (ALG02, GEO01, MATGP, ELA09, ELA10,
  ELA11, ELAGP and SCI11, and ALG01 taken in grade 9 or higher), MS for every
  other state test. Set by the test, not by the student's school. Null for every
  other source." and `student_growth_percentile` (int64, `contains_pii: true`):
  "The student's growth percentile on the state test, from the state score file.
  Filled on New Jersey rows from spring 2026; null on earlier New Jersey rows,
  on Florida state rows, and for every other source." Fact mock of
  `int_assessments__state_scores`: replace `test_grade_range` with
  `cast(null as string) as test_school_level` and add
  `cast(null as int64) as student_growth_percentile`.

- [ ] **Step 5: Run the tests and the build**

  Unit tests on `int_assessments__state_scores` and the fact: all pass. Dev
  build `--select <fact chain>`: no error.

- [ ] **Step 6: Check the data**

  1. Dev `int_assessments__state_scores`: count by `score_source`,
     `module_code`, `test_grade`, `test_school_level`. Expected: ES only on
     grade 3 and 4 tests; HS only on the HS list and ALG01 at grade 9 or up; no
     null band. Report any Florida EOC code banded MS at a high school grade.
  2. `countif(student_growth_percentile is not null)` by `assessment_name`,
     `academic_year`. Expected: non-zero only on Cambium NJSLA rows.
  3. Fact parity. Expected: equal, 0 and 0.
  4. `rg -n 'test_grade_range' <wt>/src/cube <wt>/src/dbt/kipptaf/models/marts`:
     no hits.

- [ ] **Step 7: Lint and commit**

  `feat(dbt): add growth percentile and test band to state rows`

---

### Task 3: Warning on a test band that differs from the enrolled school (Section 3)

**Files:**

- Create:
  `src/dbt/kipptaf/tests/int_assessments__state_scores__test_band_differs_from_school.sql`
- Modify: `src/dbt/kipptaf/tests/properties.yml`

**Interfaces:**

- Consumes: `int_assessments__state_scores.test_school_level` (Task 2);
  `int_students__enrollment_stints` columns `_dbt_source_project`,
  `student_number`, `academic_year`, `schoolid`, `grade_level`, `school_level`,
  `rn_year`, `is_out_of_district`.

- [ ] **Step 1: Check the cohort line before setting it (warehouse)**

  Requires Task 2's dev build of `int_assessments__state_scores`. Join dev
  `state_scores` (`score_source = 'state_nj'`) to prod
  `kipptaf_students.int_students__enrollment_stints` on student, year and
  `_dbt_source_project` with `rn_year = 1` and `not is_out_of_district`, keep
  rows where `test_school_level != school_level`, attach the count of
  `rn_year = 1` stints in the same project, year, `schoolid` and `grade_level`,
  and bucket by that count (1, 2-4, 5-9, 10-19, 20+) with `count(*)` scores and
  distinct school-grade-years per bucket. Expected: about 714 rows in total
  (spec), most in 20+, the single students in 1-4, and 5-19 near empty. If 5-19
  is not near empty, report the bucket table to Anthony and wait for a line
  before Step 2.

- [ ] **Step 2: Write the test**

  A `cohorts` CTE counts `rn_year = 1` stints by `_dbt_source_project`,
  `academic_year`, `schoolid`, `grade_level` (`count(*) as n_students`, named
  `group by`). The final select returns, one row per flagged score,
  `s._dbt_source_project, s.academic_year, s.student_number, s.module_code, s.test_school_level, es.schoolid, es.grade_level, es.school_level, c.n_students`,
  from `ref("int_assessments__state_scores") as s`, inner join the stints
  `as es` on student, year and project with
  `es.rn_year = 1 and not es.is_out_of_district` in the `on` (S11), inner join
  `cohorts as c` on project, year, `schoolid`, `grade_level`;
  `where s.score_source = 'state_nj' and s.test_school_level != es.school_level and c.n_students < 10`,
  with the comment
  `-- 10 or more enrolled marks a grade the school served that year` above the
  last line.

- [ ] **Step 3: Register it**

  `tests/properties.yml`:

  ```yaml
  - name: int_assessments__state_scores__test_band_differs_from_school
    description: >-
      Lists New Jersey state scores whose test band (ES, MS or HS) differs from
      the level of the school the student was enrolled in that year, in a grade
      the school did not serve. A school, year and grade with 10 or more
      enrolled students counts as served, so a cohort in a grade the school used
      to serve is not listed. The band comes from the test, so a listed row
      changes no reported number. Fix it in the SIS: the student's enrollment
      that year is at the wrong school or grade.
    config:
      severity: warn
      meta:
        dagster:
          ref:
            name: int_assessments__state_scores
  ```

- [ ] **Step 4: Run it**

  `uv run dbt parse --no-partial-parse --project-dir <wt>/src/dbt/kipptaf`, then
  dev build
  `--select int_assessments__state_nj_scores int_assessments__state_scores` (the
  test is selected with its parent). Expected: the test warns with the row count
  from Step 1's buckets under 10; nothing errors.

- [ ] **Step 5: Lint and commit**

  `test(dbt): warn when a state test band differs from the enrolled school`

---

### Task 4: Current-year teacher by subject (Section 4)

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__course_enrollments.sql`
  (final select, after `rn_core_subject_year`)
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__course_enrollments.yml`
- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/dim_student_section_enrollments.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/properties/dim_student_section_enrollments.yml`

**Interfaces:**

- Produces on `int_students__course_enrollments`: `rn_discipline_year` (int64,
  null where `discipline` is null).
- Produces on `dim_student_section_enrollments`:
  `is_current_subject_section_enrollment` (bool, never null).
- The partition column `discipline` is `csc.discipline` from the course-subject
  crosswalk sheet, the same column `dim_courses.academic_subject` reads (READ:
  `int_students__course_enrollments.sql:38,129`, `dim_courses.sql:10`).

- [ ] **Step 1: Write the failing rank test**

  Add `test_course_enrollments_rn_discipline_year`, copying the inputs of
  `test_course_enrollments_literal_end` (Focus inputs `rows: []`). PowerSchool
  rows add `students_student_number`, `cc_course_number`, `sections_dcid`; the
  crosswalk sql mock gets rows (sis `PowerSchool`): `ELA1` discipline `ELA` core
  `ELA`; `ELAI` discipline `ELA` core null; `SCI1` discipline `Science`; `HR1`
  no discipline. Rows (student 1, `cc_academic_year` 2025, kippnewark unless
  stated; `cc_dateleft` 2026-06-19 unless stated):

  | cc_dcid | course | enrolled   | dropped | expect rn_discipline_year |
  | ------- | ------ | ---------- | ------- | ------------------------- |
  | 301     | ELA1   | 2025-09-02 | false   | 1                         |
  | 302     | ELAI   | 2025-10-01 | false   | 2                         |
  | 303     | ELA1   | 2025-11-03 | true    | 4                         |
  | 304     | ELA1   | 2099-01-04 | false   | 3                         |
  | 305     | SCI1   | 2025-09-02 | false   | 1                         |
  | 306     | HR1    | 2025-09-02 | false   | null                      |
  | 307     | ELA1   | 2025-09-02 | false   | 1 (kippcamden)            |

  Row 304 sets `cc_dateleft` 2099-06-18. Expect columns: `cc_dcid`,
  `_dbt_source_project`, `rn_discipline_year`.

- [ ] **Step 2: Run it and see it fail**

  Unit-test command on `int_students__course_enrollments`. Expected: the new
  test fails on the missing column; `test_course_enrollments_literal_end`
  passes.

- [ ] **Step 3: Add the rank**

  Window block of the final select, after `rn_core_subject_year`, following its
  `if(..., row_number() over (...), null)` form:
  `if(discipline is not null, row_number() over (partition by _dbt_source_project, students_student_number, cc_academic_year, discipline order by is_dropped_section asc, is_term_started desc, is_core_section_candidate desc, cc_dateenrolled desc, last_enrolled_date desc, section_enrolled_count desc, cc_dcid asc), null) as rn_discipline_year`.
  YAML (int64, after `rn_core_subject_year`): "1 marks the student's current
  section in the course's academic subject that school year, in the region.
  Order: active before dropped, a started term before a future one, the main
  class before an intervention section in ELA and math, then the latest
  enrollment, the longest, the larger roster and cc_dcid. Null when the course
  has no academic subject."

- [ ] **Step 4: Flag it on the dim**

  Thread `rn_discipline_year` through `enrollment_overlap`
  (`cc.rn_discipline_year`, beside `cc.rn_ccr_schedule`), `section_enrollments`
  and `section_enrollments_resolved`; in the latter add
  `coalesce(se.rn_discipline_year = 1, false) as is_current_subject_section_enrollment`
  after `is_ccr_roster_section`, the pattern on line 152. Final select: add it
  after `is_current_section_enrollment`. YAML (boolean, `contains_pii: true`,
  `source_column: int_students__course_enrollments.rn_discipline_year`): "True
  on the one section enrollment per student, region, school year and academic
  subject that is the student's current section in that subject: active before
  dropped, a started term before a future one, the main class before an
  intervention section in ELA and math, then the latest enrollment. False on
  every other row and where the course has no academic subject. Filled for every
  year."

- [ ] **Step 5: Run the tests and the build**

  Unit tests on `int_students__course_enrollments`: both pass. Dev build
  `--select int_students__course_enrollments dim_student_section_enrollments`:
  no error. CI will rebuild the int's wide descendant graph; expect a large
  selection.

- [ ] **Step 6: Check the data**

  1. Parity on `int_students__course_enrollments`
     (`zz_anthonygwalters_kipptaf_students` vs `kipptaf_students`),
     `* except (rn_discipline_year)`. Expected: equal, 0 and 0 (or live drift
     only).
  2. Dev int: rows with `rn_discipline_year = 1` minus distinct
     (`_dbt_source_project`, `students_student_number`, `cc_academic_year`,
     `discipline`) among them. Expected: 0.
  3. Dev dim, current year (`current_academic_year` in
     `src/dbt/kipptaf/dbt_project.yml`, 2026 today): flagged rows by region,
     with `countif(lead_teacher_staff_key is null)` and
     `countif(student_enrollment_key is null)`. Report both; the second runs
     about 3% of all current-year rows today (2,976 of 94,615).
  4. Parity on the dim, `* except (is_current_subject_section_enrollment)`.

- [ ] **Step 7: Lint and commit**

  `feat(dbt): flag each student's current section by subject`

---

### Task 5: i-Ready exempt and Magoosh (Section 5)

**Files:**

- Create:
  `src/dbt/kipptaf/models/students/intermediate/int_students__iready_exemptions.sql`
- Create:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__iready_exemptions.yml`
- Modify:
  `src/dbt/kipptaf/models/marts/facts/fct_student_subject_status_annual.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/facts/properties/fct_student_subject_status_annual.yml`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_extracts__student_enrollments_subjects.sql`
  (lines 65-86, 212-218, 294-299)

**Interfaces:**

- Produces `int_students__iready_exemptions`: `_dbt_source_project` (string),
  `student_number` (int64), `academic_year` (int64), `discipline` (string:
  `ELA`, `Math`), `is_magoosh` (bool), `is_sipps` (bool). Unique on the first 4.
- Produces on `fct_student_subject_status_annual`: `is_magoosh`,
  `is_iready_exempt` (bool, never null).

- [ ] **Step 1: Write the new model's failing test**

  YAML: model description ("One row per student, region, school year and subject
  (ELA, Math) that has a Magoosh section or the SIPPS course. Magoosh exempts
  the student from i-Ready in its one subject; SIPPS in both."), model-level
  `contains_pii: true`, the grain test `dbt_utils.unique_combination_of_columns`
  on `_dbt_source_project`, `student_number`, `academic_year`, `discipline` at
  `severity: error`, and a description per column. Unit test
  `int_students__iready_exemptions__flags`, dict input
  `ref('int_students__course_enrollments')` (keys `_dbt_source_project`,
  `students_student_number`, `cc_academic_year`, `courses_course_number`,
  `sections_section_number`, `rn_course_number_year`, `is_dropped_section`),
  year 2025:

  | student | region     | course     | section | rn  | dropped | expect rows (discipline: magoosh, sipps) |
  | ------- | ---------- | ---------- | ------- | --- | ------- | ---------------------------------------- |
  | 1       | kippnewark | LOG300     | mgmath  | 1   | false   | Math: true, false                        |
  | 2       | kippnewark | LOG300     | mgela   | 1   | true    | none                                     |
  | 3       | kippnewark | LOG300     | sh01    | 1   | false   | none                                     |
  | 4       | kippcamden | SEM01099G1 | s1      | 1   | false   | ELA: false, true; Math: false, true      |
  | 5       | kippcamden | SEM01099G1 | s1      | 1   | false   | ELA: false, true; Math: true, true       |
  | 5       | kippcamden | LOG300     | mgmath  | 1   | false   | (merged into the row above)              |

  Expect columns: `_dbt_source_project`, `student_number`, `discipline`,
  `is_magoosh`, `is_sipps`.

- [ ] **Step 2: Write the model**

  CTE `exemptions`, a `union all` of 2 branches with columns
  `_dbt_source_project, student_number, academic_year, is_magoosh, is_sipps, discipline`
  in that order:
  - Magoosh: from `int_students__course_enrollments`,
    `true as is_magoosh, false as is_sipps`,
    `case sections_section_number when 'mgmath' then 'Math' when 'mgela' then 'ELA' end as discipline`;
    `where courses_course_number = 'LOG300' and rn_course_number_year = 1 and not is_dropped_section and sections_section_number in ('mgmath', 'mgela')`,
    with
    `-- LOG300 is the study hall course; mgmath and mgela are its Magoosh sections`.
  - SIPPS: the same source `cross join unnest(['ELA', 'Math']) as discipline`,
    `false, true`;
    `where courses_course_number = 'SEM01099G1' and rn_course_number_year = 1 and not is_dropped_section`,
    with
    `-- SEM01099G1 is the SIPPS foundational reading intervention course; it exempts both subjects`.

  Final select: the 4 key columns, `logical_or(is_magoosh) as is_magoosh`,
  `logical_or(is_sipps) as is_sipps`,
  `group by _dbt_source_project, student_number, academic_year, discipline`.

- [ ] **Step 3: Run the new model's test**

  Unit-test command on `int_students__iready_exemptions`: pass.

- [ ] **Step 4: Extend the fact's unit test, see it fail**

  `test_fct_student_subject_status_annual_by_discipline`: add input
  `ref("int_students__iready_exemptions")` as `format: sql` (new model) with
  rows `(8, 2025, 'kippnewark', 'Math', true, false)`,
  `(7, 2025, 'kippmiami', 'ELA', false, true)`,
  `(7, 2025, 'kippmiami', 'Math', false, true)` and a region-mismatch row
  `(8, 2025, 'kippcamden', 'ELA', true, false)` (columns
  `student_number, academic_year, _dbt_source_project, discipline, is_magoosh, is_sipps`).
  Add `is_magoosh` and `is_iready_exempt` to all 4 `expect` rows: student 7 ELA
  `false, true`; 7 Math `false, true`; 8 ELA `false, false`; 8 Math
  `true, true`. Add one sentence to the test description. Run: fails on the
  missing columns.

- [ ] **Step 5: Add the flags to the fact**

  Left join `ref("int_students__iready_exemptions") as ie` on
  `enr.student_number = ie.student_number and enr.academic_year = ie.academic_year and enr._dbt_source_project = ie._dbt_source_project and sj.discipline = ie.discipline`.
  Select `coalesce(ie.is_magoosh, false) as is_magoosh` and
  `coalesce(ie.is_magoosh or ie.is_sipps, false) as is_iready_exempt` with the
  other functions. YAML, both boolean, `contains_pii: true`: `is_magoosh` "True
  when the student is in a Magoosh section in this subject that school year,
  which exempts the subject from i-Ready." `is_iready_exempt` "True when the
  student is exempt from i-Ready in this subject that school year: a Magoosh
  section in the subject, or the SIPPS reading intervention course, which
  exempts both subjects."

- [ ] **Step 6: Point the extract at the new model**

  Delete the `magoosh_exempt` CTE. Replace its join with
  `ref("int_students__iready_exemptions") as ie` on student, year, project and
  `sj.discipline = ie.discipline`. Lines 212 and 218 become
  `coalesce(ie.is_magoosh, false) as is_magoosh` and
  `coalesce(ie.is_magoosh or ie.is_sipps, false) as is_exempt_iready`; names and
  types stay, so `rpt_tableau__iready_apm`, `rpt_tableau__ddi_dashboard` and
  `int_extracts__student_enrollments_subjects_weeks` need no change.

- [ ] **Step 7: Run the tests and the build**

  Unit tests on the fact and the new model: pass. Dev build
  `--select int_students__iready_exemptions fct_student_subject_status_annual int_extracts__student_enrollments_subjects`:
  no error.

- [ ] **Step 8: Check the data**

  1. Extract parity (`zz_anthonygwalters_kipptaf_extracts` vs
     `kipptaf_extracts.int_extracts__student_enrollments_subjects`), cols
     `student_number, academic_year, _dbt_source_project, iready_subject, is_magoosh, is_exempt_iready`.
     Expected: equal, 0 and 0. This is the spec's row parity for the one
     non-additive upstream edit.
  2. Fact parity (`fct_student_subject_status_annual`),
     `* except (is_magoosh, is_iready_exempt)`. Expected: equal, 0 and 0.
  3. Dev fact, current year: `countif(is_magoosh)`, `countif(is_iready_exempt)`
     by region and discipline, against the extract's counts by region and
     subject. Expected: equal.

- [ ] **Step 9: Lint and commit**

  `feat(dbt): add i-Ready exempt and Magoosh flags by subject`

---

### Task 6: i-Ready course flag (Section 6)

**Files:**

- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_courses.sql`
- Modify: `src/dbt/kipptaf/models/marts/dimensions/properties/dim_courses.yml`

**Interfaces:**

- Produces `dim_courses.is_iready` (bool).

- [ ] **Step 1: Add the flag**

  After `is_sipps`, with a comment
  `-- Camden and Miami reuse the i-Ready course numbers for other courses`:
  `c.course_name like 'i-Ready%' as is_iready`. YAML after `is_sipps`, boolean,
  `contains_pii: false`, meta `source_system`/`source_model`/`source_column` as
  on `is_sipps` (`int_students__courses.course_name`): "True for an i-Ready
  course, by its name. Camden and Miami use the same course numbers for other
  courses."

- [ ] **Step 2: Build and check**

  Dev build `--select dim_courses`. Then dev `dim_courses` where `is_iready`:
  `course_code`, `course_title` and `count(*)` by `_dbt_source_project`
  (reference data, not PII). Expected: Newark and Paterson grade 5 to 8 i-Ready
  courses only; no Camden or Miami row. Parity, `* except (is_iready)`: equal, 0
  and 0.

- [ ] **Step 3: Lint and commit**

  `feat(dbt): flag i-Ready courses on dim_courses`

---

### Task 7: Percent progress and latest sitting (Section 7)

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__benchmark_scores.sql`
  (6 `unioned` branches, final select 486-523)
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__benchmark_scores.yml`
- Modify: the fact SQL and YAML

**Interfaces:**

- Consumes `int_assessments__iready_diagnostic_results`
  `percent_progress_to_annual_typical_growth_percent`,
  `percent_progress_to_annual_stretch_growth_percent` (numeric, 0 to 100+,
  already in prod), `rn_subj_round` (int64).
- Produces on the int and the fact: `percent_progress_to_typical_growth`
  (numeric), `percent_progress_to_stretch_growth` (numeric),
  `is_latest_in_round` (bool), filled on i-Ready overall rows only.

- [ ] **Step 1: Write the failing test on the int**

  Add `int_assessments__benchmark_scores__iready_growth_columns`. Dict input
  `ref('int_assessments__iready_diagnostic_results')` with 2 sittings of one
  student, subject and round (`rn_subj_round` 1 and 2, `rn_subj_day` 1 each,
  percent typical `112.5` and `40`, stretch `60` and `20`); other inputs as in
  the existing tests (`rows: []`, or the `limit 0` sql mocks they use). Expect
  `rn_subj_round`, `percent_progress_to_typical_growth`,
  `percent_progress_to_stretch_growth`, `is_latest_in_round`:
  `1, 112.5, 60, true` and `2, 40, 20, false`. Run: fails.

- [ ] **Step 2: Add the columns to the int**

  In every `unioned` branch, right after
  `proficiency_level_change_since_second_period`: i-Ready branch
  `percent_progress_to_annual_typical_growth_percent as percent_progress_to_typical_growth`,
  `percent_progress_to_annual_stretch_growth_percent as percent_progress_to_stretch_growth`,
  `rn_subj_round = 1 as is_latest_in_round`; the STAR, DIBELS benchmark and 3
  DIBELS PM branches `cast(null as numeric)`, `cast(null as numeric)`,
  `cast(null as bool)` under the same names. Final select: `u.` the 3 columns.
  YAML: numeric, numeric, boolean, each "Null on every source but i-Ready."; the
  2 percents "Percent of the student's annual typical (stretch) growth target
  the i-Ready diagnostic sitting reached, on a 0 to 100 scale; above 100 when
  the target is passed."; `is_latest_in_round` "True on the student's latest
  i-Ready diagnostic sitting in the subject and testing round."

- [ ] **Step 3: Run the int's tests**

  All 5 unit tests on `int_assessments__benchmark_scores` pass.

- [ ] **Step 4: Carry them through the fact**

  Add the 3 columns after `proficiency_level_change_since_second_period` in:
  `benchmark_scores` (plain), `star_scores_raw` (plain; null on STAR rows),
  `iready_domain_scores_raw` (`cast(null as numeric)` x2, `cast(null as bool)`;
  i-Ready domain rows stay null), `iready_domain_scores` (`d.` columns), all 3
  `vendor_all` branches (plain), the outer vendor branch (`va.` columns), and
  the internal, state and DIBELS PM outer branches (typed null pads).
  `star_scores` passes them through the dedupe macro. YAML,
  `contains_pii: true`: the 2 percents as on the int, ending "Null on every row
  but i-Ready overall rows."; `is_latest_in_round` "True on the latest i-Ready
  diagnostic sitting the fact keeps for the student, subject and testing round.
  Null on every row but i-Ready overall rows." Fact mock of
  `int_assessments__benchmark_scores`: add
  `cast(null as numeric) as percent_progress_to_typical_growth`,
  `cast(null as numeric) as percent_progress_to_stretch_growth`,
  `cast(null as bool) as is_latest_in_round`.

- [ ] **Step 5: Run the tests and the build**

  Unit tests on the fact pass. Dev build `--select <fact chain>`: no error.

- [ ] **Step 6: Check the data**

  1. Dev `int_assessments__benchmark_scores`, filtered as the fact's
     `benchmark_scores` CTE filters i-Ready (`score_source = 'iready'`,
     `rn_subj_day = 1`, non-null project, date and score): count groups of
     (`_dbt_source_project`, `student_number`, `academic_year`, `module_code`,
     `administration_period`) where `countif(is_latest_in_round) != 1`.
     Expected: 0; report any count, since each is a student in 2 NJ regions in
     one year.
  2. `max` of both percents and `countif(< 0)`. Expected: 0 negatives; max
     above 100.
  3. Fact parity and int parity
     (`* except (percent_progress_to_typical_growth, percent_progress_to_stretch_growth, is_latest_in_round)`
     on dev; check the column order matches prod, else list columns). Expected:
     equal, 0 and 0.

- [ ] **Step 7: Lint and commit**

  `feat(dbt): add i-Ready percent progress and latest sitting`

---

### Task 8.1: Economic disadvantage and Pearson gender, kipptaf only (Section 8)

**Files:**

- Modify: `int_assessments__state_nj_scores.sql` and `.yml`
- Modify: `int_assessments__state_scores.sql` and `.yml` (all 5 unit tests)
- Modify: the fact SQL and YAML

**Interfaces:**

- Produces on `int_assessments__state_nj_scores`: `economic_disadvantage_status`
  (string `Y`/`N`), `is_economically_disadvantaged` (bool), `gender` (string
  `F`/`M`/`X`). The first 2 match PR #6486's names and expressions.
- Produces on `int_assessments__state_scores`: `is_economically_disadvantaged`,
  `gender`. On the fact: `is_state_economically_disadvantaged` (bool),
  `state_gender` (string).

- [ ] **Step 1: Extend the state NJ test, see it fail**

  Add `economicdisadvantagestatus`, `gender`, `sex` to Task 1's Pearson staging
  rows (`p1` `Y`, gender `F`; `p2` `N`, sex `M` only; `p6` `Y`, sex `X`) and
  `economic_disadvantage_status` to the Cambium rows (`c1` `N`). Expect
  `economic_disadvantage_status`, `is_economically_disadvantaged`, `gender` on
  every row (`p1` Y, true, F; `p2` N, false, M; `p6` Y, true, X; `c1` N, false,
  null; every other row null). Run: fails.

- [ ] **Step 2: Implement in `int_assessments__state_nj_scores`**

  `pearson_student_groups` branches add, at the same position in all 3,
  `economicdisadvantagestatus as economic_disadvantage_status` (plain block) and
  `coalesce(gender, sex) as gender` (last; the 2 gender fields never overlap);
  `pearson` adds `g.economic_disadvantage_status`, `g.gender`. Both `unioned`
  branches insert `economic_disadvantage_status, gender` between `nj_ml_status`
  and `has_nj_ml_status_field` (Cambium: `cast(null as string) as gender` until
  8.2), and append
  `case economic_disadvantage_status when 'Y' then true when 'N' then false end as is_economically_disadvantaged`
  last. Final select: `u.economic_disadvantage_status`, `u.gender`,
  `u.is_economically_disadvantaged`. YAML (`contains_pii: true`): take the 2
  economic descriptions from PR #6486
  (`/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-sgp-dashboard-models/src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__state_nj_scores.yml`),
  with Pearson now filled; `gender` "The student's gender as the state file
  reports it (F, M or X). Null on Pearson NJGPA rows and where the file reports
  none."

- [ ] **Step 3: Convert the 5 `state_scores` NJ mocks to `format: sql`**

  `int_assessments__state_scores` now reads 2 columns prod lacks, so every
  `ref('int_assessments__state_nj_scores')` input in its 5 unit tests becomes a
  sql fixture listing all columns the NJ branch reads (lines 4-41 plus
  `student_growth_percentile`, `is_economically_disadvantaged`, `gender`), typed
  from `INFORMATION_SCHEMA.COLUMNS` of
  `zz_anthonygwalters_kipptaf_assessments.int_assessments__state_nj_scores`
  after a dev build of that model. Keep each test's row values; columns a test
  does not set are typed nulls. Then add `is_economically_disadvantaged` and
  `gender` to the `__is_iep` test (`nj1` true, F; `nj2` false, M; `fl1` null,
  null). Run: the `__is_iep` test fails.

- [ ] **Step 4: Carry to `state_scores` and the fact**

  `state_scores`: NJ branch `is_economically_disadvantaged`, `gender` after
  `student_growth_percentile`; FL branch `cast(null as bool)`,
  `cast(null as string)`; final select plain. YAML: bool and string, "Null on
  Florida rows." `state_union`:
  `is_economically_disadvantaged as is_state_economically_disadvantaged`,
  `gender as state_gender`. Outer branches per the Global Constraints order;
  pads `cast(null as bool)`, `cast(null as string)`. Fact YAML,
  `contains_pii: true`: `is_state_economically_disadvantaged` "True when the New
  Jersey state score file reports the student as economically disadvantaged,
  false when it reports not. Null where the file reports neither, on Florida
  state rows, and for every other source."; `state_gender` "The student's gender
  as the New Jersey state score file reports it (F, M or X). Null where the file
  reports none, on Florida state rows, and for every other source." Fact mock of
  `int_assessments__state_scores`: add
  `cast(null as bool) as is_economically_disadvantaged`,
  `cast(null as string) as gender`.

- [ ] **Step 5: Run the tests and the build**

  Unit tests on the 3 changed models pass. Dev build `--select <fact chain>`: no
  error.

- [ ] **Step 6: Check the data**

  Dev `int_assessments__state_nj_scores`: fill rate of
  `economic_disadvantage_status` and `gender` by `assessment_name` and
  `academic_year`. Expected: Pearson NJSLA, Science and PARCC near full; Pearson
  NJGPA null; Cambium economic filled, Cambium gender null until 8.2. Task 1's
  parity query with the 3 new columns excepted: equal, 0 and 0. Fact parity:
  equal, 0 and 0.

- [ ] **Step 7: Lint and commit**

  `feat(dbt): add state-file economic disadvantage and gender`

---

### Task 8.2: Cambium gender (Section 8, staged copies)

**Files:**

- Modify: `src/dbt/cambium/models/staging/stg_cambium__njsla.sql` and
  `properties/stg_cambium__njsla.yml`
- Modify: `src/dbt/cambium/models/staging/stg_cambium__njgpa.sql` and
  `properties/stg_cambium__njgpa.yml`
- Modify: `src/dbt/cambium/models/intermediate/int_cambium__all_assessments.sql`
  (beside `economic_disadvantage_status` at lines 109, 225, 322, 423) and
  `properties/int_cambium__all_assessments.yml`
- Modify:
  `src/dbt/kipptaf/models/cambium/intermediate/int_cambium__all_assessments.sql`
  (one comment line, to force `state:modified`)
- Modify: `int_assessments__state_nj_scores.sql` and `.yml`

**Interfaces:**

- Produces `int_cambium__all_assessments.gender` (string) in every NJ district;
  `int_assessments__state_nj_scores` Cambium branch reads it.

- [ ] **Step 1: Project gender in the package**

  Both staging models select `gender` beside `economic_disadvantage_status`; the
  int carries it in its staging CTE, `njsla_aligned`, `njgpa_aligned` and the
  final select, beside `economic_disadvantage_status`. Contract YAML on all 3:
  `gender`, `data_type: string`, `contains_pii: true`, "The student's gender as
  the state file reports it (F, M or X)." The raw sources already carry `gender`
  in prod and in every `zz_stg_*_cambium` copy (Paterson has no NJGPA source),
  so no external re-stage is needed.

- [ ] **Step 2: Build the package through each district (dev)**

  For `kippnewark`, `kippcamden`, `kipppaterson` (Paterson: drop
  `stg_cambium__njgpa`):

  ```bash
  uv run dbt build --project-dir <wt>/src/dbt/<district> --target dev --defer --state /workspaces/teamster/src/dbt/<district>/target/prod --select stg_cambium__njsla stg_cambium__njgpa int_cambium__all_assessments 2>&1 | tail -n 30
  ```

  Expected: pass, contracts included. If a source is missing from the personal
  schema, re-stage it there (personal, no consent):
  `uv run dbt run-operation stage_external_sources --args "select: <source>.src_cambium__njsla <source>.src_cambium__njgpa" --vars '{ext_full_refresh: true}' --target dev --project-dir <wt>/src/dbt/<district>`,
  reading `<source>` from the package's sources YAML.

- [ ] **Step 3: Read it in kipptaf**

  Add a comment to the kipptaf wrapper:
  `-- union_relations takes the district models' column superset at compile`. In
  `int_assessments__state_nj_scores`, the Cambium branch selects `gender` in
  place of the null pad. Change `c1` in the test to gender `F`; the Cambium mock
  becomes `format: sql` (the package int gains `gender` in this PR), using PR
  #6486's typed column list as the template. Update `gender`'s description
  ("Null on Pearson NJGPA rows and where the file reports none." stays).

- [ ] **Step 4: Build kipptaf (dev)**

  Dev build `--select int_cambium__all_assessments <fact chain>`. Kipptaf's
  `sources-kipp*` resolve to your 3 dev district copies under `--target dev`.
  Expected: pass; Cambium `gender` fill rate near full in dev
  `int_assessments__state_nj_scores`.

- [ ] **Step 5: Lint and commit**

  `feat(cambium): carry gender from the state score files`

- [ ] **Step 6: Staged copies for CI. Hand to Anthony for go-ahead.**

  Shared writes to `zz_stg_<district>_cambium`. Ask Anthony; on his go-ahead in
  the preceding turn, restate it, then run each as its own Bash call:

  ```bash
  uv run dbt build --project-dir <wt>/src/dbt/kippnewark --target staging --select stg_cambium__njsla stg_cambium__njgpa int_cambium__all_assessments
  ```

  ```bash
  uv run dbt build --project-dir <wt>/src/dbt/kippcamden --target staging --select stg_cambium__njsla stg_cambium__njgpa int_cambium__all_assessments
  ```

  ```bash
  uv run dbt build --project-dir <wt>/src/dbt/kipppaterson --target staging --select stg_cambium__njsla int_cambium__all_assessments
  ```

  Expected: each passes, and `INFORMATION_SCHEMA.COLUMNS` of
  `zz_stg_<district>_cambium.int_cambium__all_assessments` lists `gender`. If
  this stalls, stop: group 8 moves to a follow-up PR (revert 8.1 and 8.2 with a
  new commit, not a history rewrite) unless Anthony chooses otherwise.

---

### Task 9: Cube checks, PR body and pre-merge checklist

**Files:**

- Modify: Cube YAML only if Step 1 reports drift.

- [ ] **Step 1: Cube tests and sync check**

  ```bash
  uv run scripts/sync_cube_descriptions.py --check
  uv run pytest tests/cube/test_cube_pii_tags.py tests/cube/test_cube_schema.py tests/test_sync_cube_descriptions.py 2>&1 | tail -n 30
  ```

  Expected: clean and green. No Cube member reads a renamed or dropped column
  (checked: `rg` finds `test_grade_range` and
  `is_state_current_multilingual_learner` nowhere under `src/cube`). If the sync
  reports drift, run it without `--check` and commit the Cube YAML it writes.

- [ ] **Step 2: Every unit test in the touched folders**

  ```bash
  uv run dbt test --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod --select "test_type:unit,path:models/assessments" "test_type:unit,path:models/students" "test_type:unit,path:models/marts" "test_type:unit,path:models/extracts" 2>&1 | tail -n 30
  ```

  Expected: all pass.

- [ ] **Step 3: Cube dry run on the rebuilt marts**

  After a dev build of every changed model in one selection:

  ```bash
  uv run pytest tests/cube/test_cube_dry_run.py --cube-marts-dataset zz_anthonygwalters_kipptaf_marts --cube-marts-tables fct_assessment_scores_enrollment_scoped,dim_student_section_enrollments,dim_courses,fct_student_subject_status_annual 2>&1 | tail -n 30
  ```

  Expected: pass.

- [ ] **Step 4: Rewrite the PR body**

  Read the current body
  (`gh api repos/TEAMSchools/teamster/pulls/6598 --jq .body`) and
  `.github/pull_request_template.md`. Rewrite it: what each group adds; the
  before and after multilingual learner counts (Task 1); the cohort-line table
  (Task 3); the extract parity (Task 5); every test added (name only); Owner
  decisions 1 to 8 as proposals, plus the Gate 0 calls; `Refs #6577`,
  `Refs #6693`, `Refs #4712`, `Refs #6762`, and `Closes` for each of #6481,
  #6480, #6668, #6695 only if this PR delivers all of it (#6480 is `Refs` if
  group 8 moved out). Counts only, no row values. Update with
  `mcp__github__update_pull_request` (no bare `env` token), then read it back
  and check the body matches.

- [ ] **Step 5: Pre-merge checklist (`src/dbt/kipptaf/models/marts/CLAUDE.md`)**

  - Scan added and changed mart lines for diamond paths and R1-R4, R6-R10.
    Expected: none (no new FK; `is_magoosh`, `is_iready_exempt`, `is_iready`
    keep product names per Owner decision 6).
  - After CI runs, pull marts warnings with `mcp__dbt__get_job_run_error`
    (`warning_only=true`); search open issues per model and FK target.
  - Scan project board 4 for issues this PR resolves.
  - A newly surfaced error is a deferral: ask Anthony before filing an issue.
  - Confirm the `needs-model-owner` label is on the PR.

- [ ] **Step 6: Push and report**

  `git -C <wt> push`. Report CI state; offer to watch CI and answer the
  `claude-review` findings (`pr-ci-review`).

---

## Self-review

- Spec coverage: Sections 1-8 map to Tasks 1-8.2; "Across every section" to the
  Global Constraints and each task's checks; Owner decisions and "For the domain
  owner" to Gate 0 and Task 9 Step 4; "Left to the builder" to Gate 0 (Cambium
  and NJGPA values), Task 3 Step 1 (cohort line), Task 7 Step 6 (latest
  sitting), Task 7 Step 2 (percent scale), Task 4 Step 6 (missing keys), Task 4
  Interfaces (subject value), Task 4 Step 5 (CI size), Task 9 Step 4 (PR body).
  Paterson's Pearson rows come through kipptaf `stg_pearson__njsla`, which reads
  Paterson's `int_pearson__njsla` passthrough.
- Type consistency: `nj_ml_status`, `has_nj_ml_status_field`,
  `rn_discipline_year`, `is_multilingual_learner`, `test_school_level`,
  `is_economically_disadvantaged`, `gender` keep one name and type from the task
  that produces them to every consumer.
