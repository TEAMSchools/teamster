# KIPP Miami FAST Lean Rebuild Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Rebuild the KIPP Miami FAST workbook as 2 dashboards (Overview, My
students) on 1 current-year, FAST-only `rpt_tableau__miami_fast`.

**Architecture:** Part 1 is a dbt PR: restore the reporting-category
passthrough, add 1 column to `int_assessments__fast_previous_year`, and rewrite
and re-enable `rpt_tableau__miami_fast` with a unit test. Part 2 edits the
existing workbook's XML on a review copy, after Part 1 is live in prod. Part 3
publishes to production and re-enables the exposure.

**Tech Stack:** dbt (BigQuery), Tableau `.twb` XML, `docs/tableau-xml/scripts/`,
tableauserverclient via `tsc_session.py`.

**Spec:** `docs/superpowers/specs/2026-12-12-miami-fast-lean-rebuild-design.md`.
Its _Revision, 2026-12-12_ section overrides the body where they differ.

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-miami-fast-lean-rebuild`
  (`$wt` below), branch `anthonygwalters/feat/claude-miami-fast-lean-rebuild`.
  Use `git -C $wt` and absolute paths on every call. Always `uv run`.
- Run `uv run dbt deps --project-dir $wt/src/dbt/kipptaf` and the same for
  `kippmiami`, each in its own call, before the first dbt command.
- `--state` is always absolute:
  `/workspaces/teamster/src/dbt/<project>/target/prod`.
- Population: `region = 'Miami'`, `is_enrolled_y1`, `rn_year = 1`,
  `academic_year = current_academic_year`, `grade_level >= 3`. FAST scores only.
- 1 data source, `rpt_tableau__miami_fast`, read through an extract. The model
  stays a view. The exposure keeps its name, `kipp_miami_fast_iready_analysis`,
  and stays `enabled: false` until Task 11.
- No small-cell suppression anywhere.
- Every student count is a distinct count where `rn_test_fast = 1`. Every
  percent of tested students divides by students with a score in the selected
  window.
- Level colors: L1 `#e58f0a`, L2 `#fcd99b`, L3 `#b9caf0`, L4 `#2f5fc4`, L5
  `#001e62`. Category colors: below `#e58f0a`, near `#d6dde7`, above `#2f5fc4`.
  Dashboards are 1366 px wide.
- Review copies publish to a non-production project, named
  `ZZ-REVIEW <YYYY-MM-DD> KIPP Miami FAST Analysis`. Production only after the
  user names production as the target and answers yes to "Are you sure? This
  overwrites the production workbook and is visible to the whole network."
- Workbook files, renders and edit scripts live in
  `$wt/.claude/scratch/miami-fast-wb/` (gitignored). Nothing from a render or a
  `.twb` goes into git, GitHub, or an artifact.
- The PR says `Refs #6570` and links the mart-gap issue #6769.

## Review Focus

1. Untested rows with a prior PM3 carry `is_fldoe_growth = false`, which the
   spec keeps. A gain rate that forgets the tested filter counts untested
   students as "no gain". Pinned in Task 3 (unit test rows) and Task 8 (KPI calc
   assertion).
2. The FTE filter must default to All. Its old setting, `true`, blanks every
   sheet because `is_enrolled_fte` is false on every 2026 row. Pinned in Task 7.
3. Before PM3 scores exist, the default window must be PM2, not the empty PM3,
   and it is per subject. Pinned in Task 3 (unit test student 7).
4. "Not below in any" must leave out untested students, who have no category
   rows. Pinned in Task 9.
5. A tested student with no teacher match drops out of My students but must
   still count on Overview. Pinned in Task 3 (verification query) and Task 8
   (Overview sheets carry no teacher filter).

---

## Part 1: dbt PR

### Task 1: Restore the reporting-category passthrough

**Files:**

- Create (restore from `c7be154b40^`):
  `src/dbt/kipptaf/models/fldoe/intermediate/int_fldoe__fast_standard_performance_unpivot.sql`
  and
  `src/dbt/kipptaf/models/fldoe/intermediate/properties/int_fldoe__fast_standard_performance_unpivot.yml`
- Modify: `src/dbt/kipptaf/models/fldoe/sources-kippmiami.yml`

**Interfaces:**

- Produces: `ref("int_fldoe__fast_standard_performance_unpivot")` with
  `student_id`, `academic_year`, `administration_window`, `assessment_grade`,
  `assessment_subject`, `standard`, `performance`, `performance_int`,
  `_dbt_source_project`. Grain: student × year × window × standard.

- [ ] **Step 1: Restore the 2 files**

```bash
git -C $wt checkout c7be154b40^ -- \
  src/dbt/kipptaf/models/fldoe/intermediate/int_fldoe__fast_standard_performance_unpivot.sql \
  src/dbt/kipptaf/models/fldoe/intermediate/properties/int_fldoe__fast_standard_performance_unpivot.yml
```

- [ ] **Step 2: Re-add the source table**
      `int_fldoe__fast_standard_performance_unpivot` to the `kippmiami_fldoe`
      source, between `stg_fldoe__science` and `int_fldoe__all_assessments`,
      with the same `config.meta.dagster` block shape as its neighbors
      (`group: fldoe`, asset key
      `[kippmiami, fldoe, int_fldoe__fast_standard_performance_unpivot]`).

- [ ] **Step 3: Add descriptions** to the restored properties file: a model
      description (one row per student, PM window and FAST reporting category; a
      passthrough over the kippmiami model) and one per column. No uniqueness
      test: a union passthrough carries none (`.claude/rules/dbt-models.md`).

- [ ] **Step 4: Build both into dev**

Run, each in its own call:

```bash
uv run dbt build --select int_fldoe__fast_standard_performance_unpivot \
  --project-dir $wt/src/dbt/kippmiami --target dev \
  --defer --favor-state --state /workspaces/teamster/src/dbt/kippmiami/target/prod
uv run dbt build --select int_fldoe__fast_standard_performance_unpivot \
  --project-dir $wt/src/dbt/kipptaf --target dev \
  --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod
```

Expected: both PASS. The kipptaf build reads the personal
`zz_<user>_kippmiami_fldoe` copy the first build made.

- [ ] **Step 5: Verify row parity** with the BigQuery MCP: `count(*)` for
      `academic_year = 2026` in the dev kipptaf passthrough equals the same
      count in `kippmiami_fldoe.int_fldoe__fast_standard_performance_unpivot`.

- [ ] **Step 6: Commit**

```bash
git -C $wt add -u && git -C $wt add src/dbt/kipptaf/models/fldoe/intermediate
git -C $wt commit -m "feat(dbt): restore the FAST reporting-category passthrough"
```

### Task 2: Add the prior sublevel's floor to `int_assessments__fast_previous_year`

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__fast_previous_year.sql`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__fast_previous_year.yml`

**Interfaces:**

- Produces: `prev_pm3_sublevel_scale_low` (int64): the lowest scale score of the
  student's prior PM3 sublevel on this year's grade-level scale.

- [ ] **Step 1: Select `cw3.scale_low as prev_pm3_sublevel_scale_low`** next to
      `cw2.scale_low as scale_for_proficiency`. The `cw3` join already exists
      (comment "gets growth scale for students scoring 3 or 4") and selects
      nothing today.

- [ ] **Step 2: Add the column** to the properties file with a description.

- [ ] **Step 3: Build into dev**

```bash
uv run dbt build --select int_assessments__fast_previous_year \
  --project-dir $wt/src/dbt/kipptaf --target dev \
  --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod
```

Expected: PASS.

- [ ] **Step 4: Verify** on the dev relation for `academic_year = 2026`:
      `prev_pm3_sublevel_scale_low` is non-null wherever
      `prev_pm3_sublevel_number` is, and below `scale_for_growth` wherever both
      are non-null. Expected: 0 violations of either.

- [ ] **Step 5: Commit**

```bash
git -C $wt add -u
git -C $wt commit -m "feat(dbt): carry the prior PM3 sublevel's floor on this year's scale"
```

### Task 3: Rewrite and re-enable `rpt_tableau__miami_fast`

**Files:**

- Modify: `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__miami_fast.sql`
- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/properties/rpt_tableau__miami_fast.yml`

**Interfaces:**

- Consumes: Task 1's passthrough; Task 2's `prev_pm3_sublevel_scale_low`.
- Produces (the workbook's column list, contract-enforced, in this order):
  `academic_year` int64, `student_number` int64, `fleid` string, `lastfirst`
  string, `grade_level` int64, `schoolid` int64, `school_name` string,
  `school_abbreviation` string, `gender` string, `ethnicity` string,
  `is_retained_year` bool, `is_esol` bool, `bucket` string, `is_enrolled_fte2`
  bool, `is_enrolled_fte3` bool, `is_enrolled_fte` bool, `discipline` string,
  `fsa_subject` string, `administration_window` string, `course_number` string,
  `course_name` string, `section_number` string, `teacher_name` string,
  `teachernumber` string, `assessment_name` string, `test_code` string,
  `achievement_level` string, `fast_level_int` int64, `scale_score` int64,
  `fast_sublevel_name` string, `fast_sublevel_number` int64, `is_proficient`
  int64, `fast_scale_points_to_proficiency` int64, `prev_pm3_scale` int64,
  `prev_pm3_level_int` int64, `prev_pm3_sublevel_name` string,
  `prev_pm3_sublevel_number` int64, `scale_for_growth_prev_pm3` int64,
  `fldoe_dynamic_percentile_rank` float64, `reporting_category` string,
  `category_performance` string, `is_ese` bool, `is_prev_pm3_proficient` bool,
  `is_low_25` bool, `is_fldoe_growth` bool, `rn_test_fast` int64,
  `is_latest_window` bool, `points_to_learning_gain` int64.

- [ ] **Step 1: Rewrite the properties file**

  - Remove `config: enabled: false`.
  - Model description: what one row is (spec _Grain and rows_), the population,
    that it is FAST only, and that `rn_test_fast = 1` gives 1 row per student,
    subject and window. No outage history.
  - Columns: exactly the Interfaces list, each with `data_type` and a
    description. Describe `points_to_learning_gain` by the 3 cases in the spec's
    revision, and `is_fldoe_growth` by the CASE in Step 3.
  - Tag tiers 1 to 3 of `.claude/rules/ferpa-pii.md`
    `config.meta.contains_pii: true` (names, ids, scores, gender, ethnicity,
    ESE, ESOL, bucket, flags). Leave school, course, section, window and
    category columns untagged.
  - Model-level test, `config: severity: error`:
    `dbt_utils.unique_combination_of_columns` on `student_number`,
    `academic_year`, `discipline`, `administration_window`,
    `reporting_category`.
  - Unit test (below).

```yaml
unit_tests:
  - name: rpt_tableau__miami_fast__learning_gain_and_latest_window
    description: >-
      Points to a gain follow is_fldoe_growth for every prior PM3 level, the
      default window is the latest scored window per subject, and end-of-course
      scores never land as FAST.
    model: rpt_tableau__miami_fast
    overrides:
      vars:
        current_academic_year: 2026
    given:
      - input: ref("int_extracts__student_enrollments_subjects")
        rows:
          - {
              student_number: 1,
              academic_year: 2026,
              fleid: FL001,
              region: Miami,
              is_enrolled_y1: true,
              rn_year: 1,
              grade_level: 5,
              discipline: ELA,
              fast_subject: English Language Arts,
              _dbt_source_project: kippmiami,
            }
          # students 2 to 6: same as student 1 with student_number 2..6 and fleid FL002..FL006
          - {
              student_number: 7,
              academic_year: 2026,
              fleid: FL007,
              region: Miami,
              is_enrolled_y1: true,
              rn_year: 1,
              grade_level: 5,
              discipline: Math,
              fast_subject: Mathematics,
              _dbt_source_project: kippmiami,
            }
      - input: ref("int_students__course_enrollments")
        rows: []
      - input: ref("int_fldoe__all_assessments")
        rows:
          # all PM2, FAST, ELA, kippmiami: (student_id, scale_score, sublevel_number)
          # FL001 300 3; FL002 325 6; FL003 335 6; FL004 360 7; FL005 316 5; FL006 305 4
          - {
              student_id: FL007,
              academic_year: 2026,
              discipline: Math,
              administration_window: PM1,
              assessment_name: FAST,
              scale_score: 300,
              sublevel_number: 4,
              _dbt_source_project: kippmiami,
            }
          - {
              student_id: FL007,
              academic_year: 2026,
              discipline: Math,
              administration_window: PM3,
              assessment_name: EOC,
              scale_score: 500,
              sublevel_number: null,
              _dbt_source_project: kippmiami,
            }
      - input: ref("int_assessments__fast_previous_year")
        format: sql
        # columns: student_number, academic_year (2026), assessment_subject
        # ('English Language Arts'), _dbt_source_project, prev_pm3_scale,
        # prev_pm3_level_int, prev_pm3_sublevel_name, prev_pm3_sublevel_number,
        # scale_for_growth, prev_pm3_sublevel_scale_low,
        # fldoe_dynamic_percentile_rank (0.5)
        # rows (student, prev scale, prev level, prev sublevel, growth scale, sublevel floor):
        # 1: 298, 1, 3, 310, 290    2: 330, 3, 6, 345, 320
        # 3: 345, 4, 7, 360, 350    4: 372, 5, 8, null, 370
        # 5: 305, 2, 4, 312, 300    students 6 and 7: no row
      - input: ref("int_fldoe__fast_standard_performance_unpivot")
        format: sql
        # zero rows; typed columns student_id, academic_year,
        # assessment_subject, administration_window, standard, performance,
        # _dbt_source_project
    expect:
      rows:
        # (student_number, discipline, administration_window,
        #  is_fldoe_growth, points_to_learning_gain, is_latest_window)
        # 1 ELA: PM1 false null false | PM2 false 10 true | PM3 false null false
        # 2 ELA: PM1 false null false | PM2 false 6 true  | PM3 false null false
        # 3 ELA: PM1 false null false | PM2 false 15 true | PM3 false null false
        # 4 ELA: PM1 false null false | PM2 false 10 true | PM3 false null false
        # 5 ELA: PM1 false null false | PM2 true null true | PM3 false null false
        # 6 ELA: PM1 null null false  | PM2 null null true | PM3 null null false
        # 7 Math: PM1 null null true  | PM2 null null false | PM3 null null false
```

Write the commented rows out as real rows: 21 `expect` rows, each with all 6
columns. dbt requires a `format: sql` fixture to select every column of its
input model, so the 2 sql fixtures list the full column set with typed nulls
(`cast(null as string) as ...`), and the empty one ends `where false`. The
inputs are sql because Task 2's column and Task 1's model do not exist in prod
yet. The arithmetic: student 2 is `greatest(330 + 1, 320) - 325 = 6`; student 3
is `greatest(345 + 1, 350) - 335 = 15`; student 4 is `370 - 360`. Student 7's
EOC row must not make Math PM3 the latest window.

- [ ] **Step 2: Run the unit test and watch it fail**

```bash
uv run dbt build --select int_fldoe__fast_standard_performance_unpivot int_assessments__fast_previous_year rpt_tableau__miami_fast \
  --project-dir $wt/src/dbt/kipptaf --target dev \
  --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod
```

Expected: FAIL. The old SQL reads disabled i-Ready models and lacks the new
columns, so the failure is a disabled-node parse error, a contract error, or a
unit-test column error.

- [ ] **Step 3: Rewrite the SQL**

One CTE, `scored`, then a final select. In `scored`, the driver, joins and
filters are:

```sql
from {{ ref("int_extracts__student_enrollments_subjects") }} as co
cross join unnest(['PM1', 'PM2', 'PM3']) as administration_window
left join
    {{ ref("int_students__course_enrollments") }} as ce
    on co.student_number = ce.students_student_number
    and co.academic_year = ce.cc_academic_year
    and co._dbt_source_project = ce._dbt_source_project
    and co.schoolid = ce.cc_schoolid
    and co.discipline = ce.core_subject
    and ce.rn_core_subject_year = 1
left join
    {{ ref("int_fldoe__all_assessments") }} as ft
    on co.fleid = ft.student_id
    and co.academic_year = ft.academic_year
    and co.discipline = ft.discipline
    and co._dbt_source_project = ft._dbt_source_project
    and administration_window = ft.administration_window
    -- end-of-course scores also arrive as Math PM3
    and ft.assessment_name = 'FAST'
left join
    {{ ref("int_assessments__fast_previous_year") }} as p
    on co.student_number = p.student_number
    and co.academic_year = p.academic_year
    and co.fast_subject = p.assessment_subject
    and co._dbt_source_project = p._dbt_source_project
left join
    {{ ref("int_fldoe__fast_standard_performance_unpivot") }} as fs
    on co.fleid = fs.student_id
    and co.academic_year = fs.academic_year
    and co.fast_subject = fs.assessment_subject
    and co._dbt_source_project = fs._dbt_source_project
    and administration_window = fs.administration_window
where
    co.region = 'Miami'
    and co.is_enrolled_y1
    and co.rn_year = 1
    and co.academic_year = {{ var("current_academic_year") }}
    -- FAST starts at grade 3
    and co.grade_level >= 3
```

`scored` selects the Interfaces columns it can take directly (renames:
`co.student_name as lastfirst`, `co.school as school_abbreviation`,
`co.lep_status as is_esol`, `co.nj_student_tier as bucket`,
`co.is_fldoe_fte_2/_3/_all as is_enrolled_fte2/3/fte`,
`co.fast_subject as fsa_subject`, `ce.cc_course_number as course_number`,
`ce.courses_course_name as course_name`,
`ce.cc_section_number as section_number`,
`ce.teacher_lastfirst as teacher_name`,
`ft.achievement_level_int as fast_level_int`,
`ft.sublevel_name as fast_sublevel_name`,
`ft.sublevel_number as fast_sublevel_number`,
`ft.is_proficient_int as is_proficient`,
`ft.points_to_proficiency as fast_scale_points_to_proficiency`,
`p.scale_for_growth as scale_for_growth_prev_pm3`,
`fs.standard as reporting_category`, `fs.performance as category_performance`)
plus `p.prev_pm3_sublevel_scale_low` and:

- `if(co.spedlep = 'SPED', true, false) as is_ese`
- `if(p.prev_pm3_level_int >= 3, true, false) as is_prev_pm3_proficient`
- `if(p.fldoe_dynamic_percentile_rank < .255, true, false) as is_low_25`
- `is_fldoe_growth`: the old model's CASE, unchanged.
- `max(if(ft.scale_score is not null, administration_window, null)) over (partition by co.academic_year, co.discipline) as latest_window`
- `rn_test_fast`: the old window, partitioned by `co.student_number`,
  `co.academic_year`, `co.discipline`, `administration_window`, ordered by
  `fs.standard asc`.

The final select lists every Interfaces column from `scored` (no
`latest_window`, no `prev_pm3_sublevel_scale_low`), then:

```sql
    if(administration_window = latest_window, true, false) as is_latest_window,

    -- sublevels 6, 7 and 8 are Levels 3, 4 and 5
    case
        when is_fldoe_growth or scale_score is null or prev_pm3_scale is null
        then null
        when prev_pm3_sublevel_number <= 5
        then scale_for_growth_prev_pm3 - scale_score
        when prev_pm3_sublevel_number in (6, 7)
        then greatest(prev_pm3_scale + 1, prev_pm3_sublevel_scale_low) - scale_score
        when prev_pm3_sublevel_number = 8
        then prev_pm3_sublevel_scale_low - scale_score
    end as points_to_learning_gain,
```

Delete every i-Ready, QAF, and crosswalk CTE.

- [ ] **Step 4: Run the Step 2 command again**

Expected: PASS, including the unit test and the uniqueness test.

- [ ] **Step 5: Verify against the spec's numbers** on the dev view
      (`rn_test_fast = 1`, ELA, PM2, `school_name` containing "Royalty",
      `grade_level = 5`):

| Measure                     | Filter                                  | Expected |
| --------------------------- | --------------------------------------- | -------- |
| Tested                      | `scale_score is not null`               | 133      |
| Proficient                  | tested and `is_proficient = 1`          | 53       |
| With a prior PM3            | tested and `prev_pm3_scale is not null` | 115      |
| With a gain                 | with a prior PM3 and `is_fldoe_growth`  | 50       |
| Lowest 25% with a prior PM3 | that and `is_low_25`                    | 22       |
| Lowest 25% with a gain      | that and `is_fldoe_growth`              | 9        |

A mismatch stops the task: compare against prod's `int_fldoe__all_assessments`
before changing SQL.

- [ ] **Step 6: Run the other checks** on the dev view for 2026:
  - Tested rows (`rn_test_fast = 1`, score present) with null `teacher_name`.
    Expected: 0 (spec: 1,896 of 1,896 at PM1, 1,746 of 1,746 at PM2). Any
    non-zero count goes in the PR's Reviewer Notes.
  - `is_latest_window` true only on PM2, for both subjects.
  - `is_enrolled_fte` false on every row.
  - Tested rows where `is_fldoe_growth` is false and `points_to_learning_gain`
    is null or not positive. Expected: 0.

- [ ] **Step 7: Commit**

```bash
git -C $wt add -u
git -C $wt commit -m "feat(dbt): rebuild rpt_tableau__miami_fast for the lean FAST dashboard"
```

### Task 4: Document the data model

**Files:**

- Create: `docs/models/miami-fast-dashboard-data-model.md`
- Modify: `mkdocs.yml` (nav entry under `Models`)

- [ ] **Step 1: Write the page** in the shape of
      `docs/models/fresh-dashboard-data-model.md`: what the dashboard shows, the
      lineage (the 5 models `rpt_tableau__miami_fast` reads), the grain, the
      learning-gain and points-to-gain rules, FAST only, the FTE flags and their
      blank source (point to the TEAMster Asana task), and the daily refresh
      once the exposure is on. No student data.

- [ ] **Step 2: Add the nav entry** and run
      `uv run --group docs mkdocs build --strict 2>&1 | tail -n 20` from `$wt`.
      Expected: no warning naming the new page.

- [ ] **Step 3: Commit**

```bash
git -C $wt add -u && git -C $wt add docs/models/miami-fast-dashboard-data-model.md
git -C $wt commit -m "docs(dbt): document the KIPP Miami FAST dashboard data model"
```

### Task 5: Repo checks and PR

**Files:**

- Modify (only if a check asks): `src/dbt/kipptaf/standard-baseline.tsv`,
  `src/dbt/kipptaf/dbt_project.yml`

- [ ] **Step 1: Layer check**

```bash
git -C $wt fetch origin main
git -C $wt diff -U0 --no-renames origin/main...HEAD > /tmp/claude-1000/s/457753154645/scratchpad/pr.diff
uv run dbt parse --project-dir $wt/src/dbt/kipptaf --profiles-dir $wt/src/dbt/kipptaf
uv run python $wt/scripts/check_dbt_standard.py --project-dir $wt/src/dbt/kipptaf \
  --diff /tmp/claude-1000/s/457753154645/scratchpad/pr.diff
```

Expected: new A1 lines for `kipptaf.rpt_tableau__miami_fast` reading
`kipptaf.int_fldoe__all_assessments` and
`kipptaf.int_fldoe__fast_standard_performance_unpivot`. Restore exactly the
flagged lines from 944597cf89, issue `#5812` (open). Re-run. Expected: exit 0.

- [ ] **Step 2: View authorizations**

```bash
uv run dbt parse --target prod --project-dir $wt/src/dbt/kipptaf \
  --profiles-dir $wt/src/dbt/kipptaf --target-path target/prod-check
uv run python $wt/scripts/check_view_authorizations.py --project-dir $wt/src/dbt/kipptaf \
  --manifest $wt/src/dbt/kipptaf/target/prod-check/manifest.json --suggest
```

`--target prod` here is a parse only; it writes nothing to the warehouse.
Expected: exit 0. If it names a missing dataset (likely `kipptaf_fldoe` or
`kipptaf_assessments` for `kipptaf_tableau`), add it to that dataset's
`+grant_access_to` list in `dbt_project.yml` as `--suggest` prints, and re-run.

- [ ] **Step 3: Grain-test backlog** — read #5990 with
      `mcp__github__issue_read`. If it lists `rpt_tableau__miami_fast`, check it
      off in a comment that names this PR.

- [ ] **Step 4: Lint** — from `$wt`, run
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <every changed .sql .yml .md> </dev/null`.
      Fix lint findings; formatting is the commit hook's.

- [ ] **Step 5: Commit any fixes, push, open the PR** with
      `.github/pull_request_template.md`. The body includes `Refs #6570` and the
      mart gap #6769. Reviewer Notes cover: the exposure stays disabled until
      the production publish (Task 11), the restored A1 baseline lines, and the
      revision section of the spec. Offer CI watch and claude-review responses.

---

## Part 2: Workbook, on a review copy

Start only after the PR merges, `kipptaf_tableau.rpt_tableau__miami_fast`
returns 2026 rows in prod, and its uniqueness test passed in the merge run. The
spec deletes the School and Teacher dashboards; this plan does that by renaming
them in place to Overview and My students and replacing their contents. That
keeps their zone skeletons and the 2 roster filter actions, which name those
dashboards as their source. Follow the `tableau-workbook-xml` skill loop on
every edit: assertion first and watched failing, a mutant the assertion catches,
`check_twb.py --ref base.twb`, `check_geometry.py --baseline base.twb` for each
edited dashboard, repack, publish, render. `$wb` below is
`$wt/.claude/scratch/miami-fast-wb`. Each edit is a script
`$wb/edits/NN_<name>.py` that asserts each anchor matched once, and its output
snapshot is `$wb/NN_<name>.twb`.

### Task 6: Pull and strip to FAST

- [ ] **Step 1: Pull fresh** workbook `9a4decae-3707-468f-8098-d3f625d770eb`
      with `include_extract=True` into `$wb/base.twbx` and `$wb/base.twb`.
      Record `updated_at` and the revision number in `$wb/NOTES.md`. Run both
      checkers on the base; a failure there is a checker bug.
- [ ] **Step 2: Ask the user** which non-production project the review copy goes
      to (default `GPA-monitor-temp`, `c74d8e08-b856-4430-a759-ebacb061e376`).
      Record the id in `NOTES.md`.
- [ ] **Step 3: Assertion, then edit.** The assertion is that the workbook holds
      only the `rpt_tableau__miami_fast` data source, the `School View` and
      `Teacher View` dashboards, their sheets minus the i-Ready, STAR, QAF and
      retention sheets, and `[Parameter 1]` and `[Parameter 2]`. The edit
      deletes: the Region, K-2, K-2 X, Export and Landing Page dashboards, their
      sheets, their `<windows>` entries, the 2 K-2 data sources, `Filter1` and
      `Filter2`, and every i-Ready, STAR, QAF and retention calculation and
      parameter.
- [ ] **Step 4: Check** with both checkers (School View and Teacher View
      geometry), then snapshot `06_strip.twb`.

### Task 7: Swap to the new column list and probe

- [ ] **Step 1: Assertion** that no calculation, sheet or filter references a
      column outside Task 3's Interfaces list. Name the old names it must not
      find: `student_tier`, `standard_domain`, `mastery_indicator`,
      `mastery_number`, `iep_status`, `lep_status`, `mdcps_id`, `team`,
      `scale_score_prev`, `rn_year_fast`, `is_present_fte2`, `is_present_fte3`.
- [ ] **Step 2: Assertion** that the `[none:is_enrolled_fte:nk]` filter on every
      sheet has no `member='true'` group filter, so it defaults to All (Review
      Focus 2).
- [ ] **Step 3: Edit.** Rename references `student_tier`→`bucket`,
      `standard_domain`→`reporting_category`,
      `mastery_indicator`→`category_performance`, `iep_status`→`is_ese`,
      `lep_status`→`is_esol`. Delete or rewrite every calc that reads a dropped
      column. Replace the data source's `<metadata-records>` with Task 3's
      column list and types. Set the FTE filters to All.
- [ ] **Step 4: Probe.** Repack, publish to the recorded project as
      `ZZ-REVIEW <date> KIPP Miami FAST Analysis` with `hidden_views`, refresh
      the extract, and render `Teacher - Roster` for ELA. Expected: rows render
      with current students and no red-field errors. Do not build further until
      this passes.

### Task 8: Overview dashboard

Rename `School View` to `Overview`. Layout per spec _Overview_.

- [ ] **Step 1: Parameters and calcs** (assert each exists with this formula
      before building sheets on it):
  - `[Window]` parameter: `Latest`, `PM1`, `PM2`, `PM3`; default `Latest`.
  - `[Selected window]`:
    `IF [Window] = 'Latest' THEN { FIXED [discipline] : MAX(IF [is_latest_window] THEN [administration_window] END) } ELSE [Window] END`.
  - `[Earlier window]`: the PM before `[Selected window]`, null for PM1.
  - `[Is tested]`: `[rn_test_fast] = 1 AND NOT ISNULL([scale_score])`.
  - Gain rate: numerator `[Is tested] AND [is_fldoe_growth]`, denominator
    `[Is tested] AND NOT ISNULL([prev_pm3_scale])`. The assertion checks the
    denominator calc references `[Is tested]` (Review Focus 1).
  - `[Student group]` parameter (All, ESE, ESOL, Lowest 25%) and its filter
    calc. `[Show]` parameter (Levels, Learning gains). `[Parameter 1]` Group By
    members become School, Grade, School/Grade, Bucket, ESE, ESOL.
  - Filter row, left to right: School, Grade, Student group, Bucket, Subject
    (single value), Window. The FTE filter from Task 7 stays, set to All.
- [ ] **Step 2: Sheets:** 3 KPI tiles (Proficient, Learning gains, Lowest 25%
      gains, each with its earlier window beneath), the Levels bar (100%
      stacked, L1 to L5 direct-labeled), the Learning gains bar (all students
      and lowest 25% per group), and the roster (columns per spec). Overview
      sheets carry no Teacher or Section filter (Review Focus 5). The roster's
      PM1 and PM2 columns read every window, not `[Selected window]`.
- [ ] **Step 3: Actions:** `FAST bars > Roster` targets the new roster from both
      bar sheets, and 1 filter action from each KPI tile does the same (spec
      _Goals_: every big number filters a roster). The Show swap uses the
      2-sheet hide pattern.
- [ ] **Step 4: Check, repack, publish, render** Overview for ELA and Math at
      `Window = PM2` and `Window = Latest`. Crop and read the KPI row, the chart
      card and the roster header. The ELA PM2 KPI numbers for Royalty grade 5
      match Task 3 Step 5.

### Task 9: My students dashboard

Rename `Teacher View` to `My students`. Layout per spec _My students_.

- [ ] **Step 1: Calcs** (assert each):
  - Bubble group, tested rows only: `Level 3 and up` when
    `[fast_level_int] >= 3`; `Bubble` when
    `[fast_level_int] = 2 AND [fast_scale_points_to_proficiency] <= 10`; else
    `More than 10 points`.
  - Learning gain group: `Gain earned` when `[is_fldoe_growth]`;
    `No prior score` when `ISNULL([prev_pm3_scale])`; `Close` when
    `[points_to_learning_gain] <= 6`; else `Needs support`. Only tested rows.
  - Category group: the `[reporting_category]` where `[category_performance]` is
    `Below the Standard`; `Not below in any` for tested students with no Below
    row (FIXED on student, subject, window), never for untested students (Review
    Focus 4). Assert the `Not below in any` calc references `[Is tested]`.
  - School/Grade comparison: the same measure FIXED on `[schoolid]`,
    `[grade_level]`, `[discipline]`, `[administration_window]`. When the
    filtered class spans more than 1 grade, compare to the school, FIXED on
    `[schoolid]`, `[discipline]`, `[administration_window]`.
  - `[Parameter 2]` Student Grouping members become Level, Sublevel, Learning
    gain, Bubble, Bucket, Category.
- [ ] **Step 2: Sheets:** 4 big numbers titled `This class at <window>` (the
      title surface, never a mark label), the group builder, and the class
      roster with 1 chip per reporting category in the category colors.
- [ ] **Step 3: Actions:** `Grouper > Roster` from the group builder, plus 1
      filter action from each big number to the class roster.
- [ ] **Step 4: Check, repack, publish, render** My students for 1 ELA and 1
      Math section at PM2, each Student Grouping value. Crop and read the big
      numbers, each group list, and the chips.

### Task 10: Review and hand over

- [ ] **Step 1: Full render** of both dashboards, ELA and Math, at PM2. No
      `####`, blank labels, ellipsised captions, missing legend entries, or
      overlapping zones.
- [ ] **Step 2: Hand over** the `.twbx` path and the review link. Ask the user
      to click every filter action and parameter, hover the tooltips, and open
      the `.twbx` in Desktop. List what was verified and what was inferred, per
      the skill's step 8.

---

## Part 3: Cutover

### Task 11: Production publish and exposure

- [ ] **Step 1: Production publish** only after the user names production and
      answers yes to the confirmation. Overwrite the existing workbook under its
      current name so its id, URL, permissions and subscriptions stay. Record
      the revision number before the publish. Tell the user to open the
      production workbook and check it.
- [ ] **Step 2: Exposure PR** (new branch, `Refs #6570`): remove
      `enabled: false` from `kipp_miami_fast_iready_analysis`, set `depends_on`
      to `ref("rpt_tableau__miami_fast")` only, and set its label to "KIPP Miami
      FAST Analysis". Merging this PR closes nothing; close #6570 by hand once
      the user confirms the workbook.
