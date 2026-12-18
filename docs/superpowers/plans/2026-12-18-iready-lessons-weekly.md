# i-Ready Lessons Weekly Fact Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Add `fct_iready_lessons_weekly`, 1 row per enrolled K-8 student,
discipline and school week, so Cube can rebuild the APM Dashboard's "i-Ready
Weekly" sheets on the marts.

**Architecture:** A new domain model, `int_assessments__iready_lessons_weekly`,
crosses enrollment stints with school calendar weeks and the 2 i-Ready subjects,
picks 1 stint per student and week, and left-joins i-Ready's weekly summary row.
The fact is a thin layer over it that hashes the keys. The disabled
`int_topline__iready_lessons_weekly`, which sits at the same grain and reads a
dashboard extract, is deleted.

**Tech Stack:** dbt (kipptaf project, BigQuery), dbt unit tests, trunk
(sqlfluff, sqlfmt, yamllint), `scripts/check_dbt_standard.py`.

**Spec:** `docs/superpowers/specs/2026-12-18-iready-lessons-weekly-design.md`
(issue #6696, approved by Anthony on December 18).

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-iready-lessons-weekly`
  (`<wt>` below), branch `anthonygwalters/feat/claude-iready-lessons-weekly`.
  Every path and `git -C` call uses it. Never `cd` to the main checkout.
- Always `uv run`. dbt commands take `--project-dir <wt>/src/dbt/kipptaf`. A
  `--state` path is absolute:
  `/workspaces/teamster/src/dbt/kipptaf/target/prod`.
- Only `--target dev`. Never `--target staging` or `--target prod`.
- Open files under `src/dbt/` with the Read tool, so the dbt rules load.
- The fact reads domain models only, never an `int_extracts__` model (A12).
- Rows: grades K to 8 (`grade_level between 0 and 8`), academic years 2024 and
  later, weeks whose Monday is today or earlier. The grade filter is also what
  keeps graduate placeholder rows out; they carry grade 99.
- A week with no i-Ready row has null in every measure and flag. A week with an
  i-Ready row keeps i-Ready's values, zeros included.
- The 3 flags are `int64` 0/1 and null when lessons passed is null.
- Mid-week transfer pick: the stint with the latest `last_enrolled_date` among
  those overlapping the school week, latest `entrydate` on a tie.
- No student-level values in commits, the PR body or comments. Counts only.
- Stage with `git add -u`, or `git add -- <path>` for a new file. Commit
  messages go in a scratchpad file and `git commit -F`.
- Before each push, with the worktree as the working directory, run
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`.
- Read `src/dbt/kipptaf/models/marts/CLAUDE.md` before Task 2 and run its
  pre-merge checklist in Task 4.
- Descriptions say what a value means. No source model names, counts, dates or
  issue numbers in a `description:`.

## Facts the design did not have (checked in production, December 18)

- The weekly summary holds rows for academic years 2024, 2025 and 2026. **In
  2024, lessons passed, lessons completed and percent passed are null on every
  weekly row; only minutes are filled.** So 2024 rows carry time on task and
  null flags. This goes in the PR for the APM owner.
- The weekly summary has 2 source datasets: one for all of New Jersey and one
  for Miami. It cannot be joined on `_dbt_source_project`; the join is on
  student number, as the APM extract does it.
- 0 duplicate rows on student, subject and week start. Every week start is a
  Monday. Percent passed is null exactly when lessons completed is 0.
- No K-8 student has stints in 2 region projects in one year (2024 to 2026).
  About 75 students a year have 2 stints.
- `int_students__calendar_week` has 1 row per school and Monday, and holds
  future weeks.
- `fct_student_subject_status_annual.discipline` is `ELA` or `Math`. i-Ready's
  `subject` is `Reading` or `Math`.

## Calls this plan makes (each goes under "Owner decisions" in the PR)

1. **The fact's subject column is `discipline`, valued `ELA` and `Math`**, not
   `subject` valued `Reading` and `Math`. The design left this to the builder.
   It matches `fct_student_subject_status_annual`, and conforming a source's
   values to the shared set belongs in the domain model (S9).
2. A stint counts for a week when it overlaps the school week's in-session days
   (`school_week_start_date` to `school_week_end_date`), the same test
   `int_extracts__student_enrollments_subjects_weeks` uses.
3. The disabled `int_topline__student_metrics` still reads the deleted model in
   2 branches. Both are repointed at the new domain model so the disabled chain
   has no dangling ref. That model stays disabled and is not built.

## Review Focus

1. A student with 2 stints in 1 school week. Expect 1 row per discipline, owned
   by the later stint. Pinned by the unit test in Task 1.
2. An i-Ready row with lesson counts null (all of 2024). Expect minutes kept and
   every flag null, not 0. Pinned by the unit test in Task 1.
3. A duplicate weekly row arriving from i-Ready. Expect the build to fail, not
   to double a student's lessons. Pinned by the `error` uniqueness tests in
   Tasks 1 and 2.
4. A week in the future, or a year before 2024. Expect no row. Pinned by the
   unit test in Task 1.
5. A fact row whose `student_enrollment_key` matches no enrollment. Expect 0.
   Checked by the orphan count in Task 4, because no mart test covers it.

---

### Task 1: The domain model

**Files:**

- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__iready_lessons_weekly.sql`
- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__iready_lessons_weekly.yml`

**Interfaces:**

- Consumes: `int_students__enrollment_stints` (`student_number`,
  `_dbt_source_project`, `academic_year`, `schoolid`, `grade_level`,
  `entrydate`, `last_enrolled_date`); `int_students__calendar_week` (`schoolid`,
  `academic_year`, `_dbt_source_project`, `week_start_monday`,
  `week_end_sunday`, `school_week_start_date`, `school_week_end_date`);
  `stg_iready__personalized_instruction_summary` (`student_id`,
  `academic_year_int`, `subject`, `date_range`, `date_range_start`,
  `all_lessons_passed`, `all_lessons_completed`, `percent_all_lessons_passed`,
  `total_lesson_time_on_task_min`).
- Produces, 1 row per `student_number`, `_dbt_source_project`, `discipline`,
  `week_start_monday`:

  | Column                   | Type    | From                                     |
  | ------------------------ | ------- | ---------------------------------------- |
  | `_dbt_source_project`    | string  | the picked stint                         |
  | `student_number`         | int64   | the picked stint                         |
  | `academic_year`          | int64   | the picked stint                         |
  | `entrydate`              | date    | the picked stint                         |
  | `week_start_monday`      | date    | calendar week                            |
  | `week_end_sunday`        | date    | calendar week                            |
  | `discipline`             | string  | `ELA` for Reading, `Math` for Math       |
  | `n_lessons_passed`       | int64   | `all_lessons_passed`                     |
  | `n_lessons_completed`    | int64   | `all_lessons_completed`                  |
  | `percent_lessons_passed` | numeric | `percent_all_lessons_passed`             |
  | `time_on_task_minutes`   | int64   | `total_lesson_time_on_task_min`          |
  | `is_passed_1_lesson`     | int64   | `cast(all_lessons_passed >= 1 as int64)` |
  | `is_passed_2_lessons`    | int64   | same with `>= 2`                         |
  | `is_passed_4_lessons`    | int64   | same with `>= 4`                         |

- [ ] **Step 1: Write the properties file with the failing unit test**

  The yml holds the model description, the `error` uniqueness test on
  `[student_number, _dbt_source_project, discipline, week_start_monday]`, a
  description and `config.meta.contains_pii` on every column (`true` on all but
  `_dbt_source_project`, `academic_year`, `week_start_monday`, `week_end_sunday`
  and `discipline`), and 1 unit test,
  `unit_int_assessments__iready_lessons_weekly_rows`. Fixtures are dict format
  with unquoted scalars; every `expect` row lists the same columns.

  Given `int_students__enrollment_stints` (all `kippnewark`):

  | student | year | grade | school | entrydate  | last_enrolled_date |
  | ------- | ---- | ----- | ------ | ---------- | ------------------ |
  | 1001    | 2025 | 3     | 10     | 2025-08-25 | 2026-06-12         |
  | 1002    | 2025 | 3     | 10     | 2025-08-25 | 2025-09-02         |
  | 1002    | 2025 | 3     | 11     | 2025-09-03 | 2026-06-12         |
  | 1003    | 2025 | 9     | 10     | 2025-08-25 | 2026-06-12         |
  | 1004    | 2025 | 3     | 12     | 2025-08-25 | 2099-12-31         |
  | 1005    | 2023 | 3     | 13     | 2023-08-28 | 2024-06-14         |

  Given `int_students__calendar_week` (all `kippnewark`; `week_end_sunday` is
  Monday plus 6 days, `school_week_start_date` is the Monday,
  `school_week_end_date` is the Friday):

  | school | year | week_start_monday                  |
  | ------ | ---- | ---------------------------------- |
  | 10     | 2025 | 2025-09-01, 2025-09-08, 2025-09-15 |
  | 11     | 2025 | 2025-09-01                         |
  | 12     | 2025 | 2025-09-01, 2099-01-05             |
  | 13     | 2023 | 2023-09-04                         |

  Given `stg_iready__personalized_instruction_summary` (all `subject: Math`,
  `date_range: Weekly`, `academic_year_int: 2025`):

  | student_id | date_range_start | passed | completed | percent | minutes |
  | ---------- | ---------------- | ------ | --------- | ------- | ------- |
  | 1001       | 2025-09-01       | 3      | 4         | 75      | 50      |
  | 1001       | 2025-09-15       | 0      | 0         | null    | 5       |
  | 1002       | 2025-09-01       | 4      | 4         | 100     | 60      |
  | 1004       | 2025-09-01       | null   | null      | null    | 20      |

  Expect exactly 10 rows: 5 student-weeks times 2 disciplines. Every `ELA` row
  has null measures and null flags. The `Math` rows:

  | student | entrydate  | week       | passed | completed | percent | minutes | flags 1/2/4 |
  | ------- | ---------- | ---------- | ------ | --------- | ------- | ------- | ----------- |
  | 1001    | 2025-08-25 | 2025-09-01 | 3      | 4         | 75      | 50      | 1 / 1 / 0   |
  | 1001    | 2025-08-25 | 2025-09-08 | null   | null      | null    | null    | all null    |
  | 1001    | 2025-08-25 | 2025-09-15 | 0      | 0         | null    | 5       | 0 / 0 / 0   |
  | 1002    | 2025-09-03 | 2025-09-01 | 4      | 4         | 100     | 60      | 1 / 1 / 1   |
  | 1004    | 2025-08-25 | 2025-09-01 | null   | null      | null    | 20      | all null    |

  The other 5 rows are the `ELA` twin of each row above. Nothing comes back for
  1003 (grade 9), 1005 (year 2023) or 1004's 2099 week.

- [ ] **Step 2: Run the unit test and see it fail**

  Run:
  `uv run dbt test --select "int_assessments__iready_lessons_weekly,test_type:unit" --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`

  Expected: an error that the model `int_assessments__iready_lessons_weekly`
  does not exist. If `dbt_packages` is missing, run
  `uv run dbt deps --project-dir <wt>/src/dbt/kipptaf` first.

- [ ] **Step 3: Write the model**

  Three CTEs and a final select, no `qualify`, no import CTEs:
  1. `stint_weeks`: stints inner join calendar weeks on `schoolid`,
     `academic_year`, `_dbt_source_project`,
     `enr.entrydate <= cw.school_week_end_date`,
     `enr.last_enrolled_date >= cw.school_week_start_date`, and
     `cw.week_start_monday <= current_date('{{ var("local_timezone") }}')` (all
     in `on`, S11).
     `where enr.grade_level between 0 and 8 and enr.academic_year >= 2024`, with
     a one-line comment above the year: the first academic year the weekly
     summary holds rows for (S20). It carries

     ```sql
     row_number() over (
         partition by enr.student_number, enr._dbt_source_project, cw.week_start_monday
         order by enr.last_enrolled_date desc, enr.entrydate desc
     ) as rn_student_week,
     ```

  2. `student_weeks`: the `stint_weeks` columns `where rn_student_week = 1`,
     cross joined to
     `unnest([struct('Math' as iready_subject, 'Math' as discipline), struct('Reading' as iready_subject, 'ELA' as discipline)])`.
  3. Final select: `student_weeks as sw` left join the weekly summary `as pi` on
     `sw.student_number = pi.student_id`,
     `sw.academic_year = pi.academic_year_int`,
     `sw.iready_subject = pi.subject`,
     `sw.week_start_monday = pi.date_range_start` and
     `pi.date_range = 'Weekly'`. Select the columns in the Interfaces table, in
     that order, with the 3 `cast(... as int64)` flags after the plain columns
     (S7). `iready_subject` is not selected.

- [ ] **Step 4: Run the unit test and see it pass**

  Same command as Step 2. Expected: `PASS=1`, no errors.

- [ ] **Step 5: Pin the A5 exemption**

  Write the branch diff to the scratchpad
  (`git -C <wt> diff -U0 --no-renames origin/main...HEAD > <scratchpad>/pr.diff`
  after a WIP commit, or `git -C <wt> diff -U0 origin/main` before one), then
  run
  `uv run python scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratchpad>/pr.diff 2>&1 | tail -n 20`.
  It reports the `rn_student_week` pick and prints its hash. Add to the yml,
  under `config.meta`:

  ```yaml
  standard_exempt:
    A5:
      rn_student_week:
        reason: >-
          The business rule for which stint owns a week when a student holds 2
          stints inside one school week (the stint enrolled latest in the week
          wins), not dup-masking.
        sha: <the hash the check prints>
  ```

  Run the check again. Expected: no findings on this branch's lines.

- [ ] **Step 6: Build the model in dev**

  Run:
  `uv run dbt build --select int_assessments__iready_lessons_weekly --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`
  in the background with no pipe, then read the tail of its output. Expected:
  the model, its uniqueness test and its unit test all succeed.

- [ ] **Step 7: Commit**

  `git -C <wt> add -- <the 2 new files>`, then commit with
  `feat(dbt): add int_assessments__iready_lessons_weekly`.

### Task 2: The fact

**Files:**

- Create: `src/dbt/kipptaf/models/marts/facts/fct_iready_lessons_weekly.sql`
- Create:
  `src/dbt/kipptaf/models/marts/facts/properties/fct_iready_lessons_weekly.yml`
- Modify: `src/dbt/kipptaf/models/exposures/cube.yml` (add
  `ref("fct_iready_lessons_weekly")` to `cube_semantic_layer.depends_on`, in the
  list's existing order)

**Interfaces:**

- Consumes: every column Task 1 produces except `week_end_sunday`.
- Produces `fct_iready_lessons_weekly`, columns in this order:

  | Column                      | Type    | PII tag | Notes                                                           |
  | --------------------------- | ------- | ------- | --------------------------------------------------------------- |
  | `iready_lessons_weekly_key` | string  | true    | PK                                                              |
  | `student_enrollment_key`    | string  | true    | FK `dim_student_enrollments.student_enrollment_key`             |
  | `week_start_date_key`       | date    | true    | `week_start_monday`; FK `dim_dates.date_key`                    |
  | `discipline`                | string  | false   | `ELA` or `Math`                                                 |
  | `n_lessons_passed`          | int64   | true    |                                                                 |
  | `n_lessons_completed`       | int64   | true    |                                                                 |
  | `percent_lessons_passed`    | numeric | true    | i-Ready's weekly percent, 0 to 100; null when nothing completed |
  | `time_on_task_minutes`      | int64   | true    |                                                                 |
  | `is_passed_1_lesson`        | int64   | true    |                                                                 |
  | `is_passed_2_lessons`       | int64   | true    |                                                                 |
  | `is_passed_4_lessons`       | int64   | true    |                                                                 |

- [ ] **Step 1: Write the properties file**

  Model description (grain; blank versus zero; that 2024 carries minutes only is
  NOT stated, since a description holds no dated facts — say "a week whose
  i-Ready row has no lesson counts has null counts and flags"). Each column:
  `data_type`, description, `config.meta.contains_pii` as in the table. The PK
  carries `constraints: [{type: primary_key, warn_unsupported: false}]` and a
  `unique` test with `config: severity: error`. The 2 FKs are recorded under
  `config.meta.foreign_key` with `to: ref('...')` and `to_columns: [...]`. No
  `relationships` test, no `not_null` on either hashed key, no
  `unique_combination_of_columns`. Columns with tests sort first.

- [ ] **Step 2: Write the model**

  One select from `{{ ref("int_assessments__iready_lessons_weekly") }}`, no
  alias prefix, no `select *`:

  ```sql
  {{
      dbt_utils.generate_surrogate_key(
          ["student_number", "_dbt_source_project", "discipline", "week_start_monday"]
      )
  }} as iready_lessons_weekly_key,

  {{
      student_enrollment_key(
          "student_number", "_dbt_source_project", "academic_year", "entrydate"
      )
  }} as student_enrollment_key,

  week_start_monday as week_start_date_key,
  ```

  then the 8 remaining columns under their own names. sqlfluff ST06 wants plain
  columns before calculations: if it flags the hashes-first order, suppress with
  `trunk-ignore(sqlfluff/ST06)` and the reason "key columns lead, as on every
  fact", matching how the other facts handle it (check
  `fct_student_subject_status_annual.sql` first and copy its form).

- [ ] **Step 3: Build both models in dev**

  Run in the background, no pipe:
  `uv run dbt build --select int_assessments__iready_lessons_weekly fct_iready_lessons_weekly --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`

  Expected: both models and every test succeed; the contract holds.

- [ ] **Step 4: Run the Cube tests**

  Run: `uv run pytest tests/cube/ 2>&1 | tail -n 15`. Expected: all pass (the
  PII-tag and exposure checks read the new mart). If a test requires a Cube cube
  for every mart in `depends_on`, stop and report it; the Cube cube is out of
  scope.

- [ ] **Step 5: Commit**

  Commit the 2 new files and `cube.yml` with
  `feat(dbt): add fct_iready_lessons_weekly`.

### Task 3: Retire `int_topline__iready_lessons_weekly`

**Files:**

- Delete:
  `src/dbt/kipptaf/models/topline/intermediate/int_topline__iready_lessons_weekly.sql`
- Delete:
  `src/dbt/kipptaf/models/topline/intermediate/properties/int_topline__iready_lessons_weekly.yml`
- Modify:
  `src/dbt/kipptaf/models/topline/intermediate/int_topline__student_metrics.sql`
  (the 2 branches that read the deleted model, near lines 152 to 184)

**Interfaces:**

- Consumes: Task 1's `week_start_monday`, `week_end_sunday`, `discipline`,
  `n_lessons_passed`, `time_on_task_minutes`.

- [ ] **Step 1: Repoint the 2 branches**

  In both, `from {{ ref("int_assessments__iready_lessons_weekly") }}` with
  `where academic_year >= {{ var("current_academic_year") - 1 }}` (the deleted
  model's year window). In the first, `n_lessons_passed_week` becomes
  `n_lessons_passed`, keeping `if(n_lessons_passed >= 2, 1, 0)`. In the second,
  `time_on_task_min_week` becomes `time_on_task_minutes`. Change nothing else in
  the file. The model is disabled, so it is not built or tested.

- [ ] **Step 2: Delete the 2 files with `git -C <wt> rm`**

- [ ] **Step 3: Verify nothing else names the deleted model**

  Run:
  `rg -n 'int_topline__iready_lessons_weekly' <wt>/src <wt>/scripts <wt>/tests <wt>/.claude <wt>/docs --glob '!docs/superpowers/**'`.
  Expected: no output. Then
  `uv run dbt parse --no-partial-parse --project-dir <wt>/src/dbt/kipptaf --target dev 2>&1 | tail -n 15`.
  Expected: parse succeeds with no new warning naming these models.

- [ ] **Step 4: Commit**

  `refactor(dbt): delete int_topline__iready_lessons_weekly`. The body says the
  new domain model holds its data and that the 2 disabled branches were
  repointed unbuilt.

### Task 4: Validate against production and open the PR

**Files:**

- Modify: none expected. A scratch SQL file per check goes in the session
  scratchpad, not the repo.

**Interfaces:**

- Consumes: the dev build of both models (`zz_<user>_kipptaf_*` datasets; find
  them with the `INFORMATION_SCHEMA.SCHEMATA` query in the `dbt-local-dev`
  skill) and production `rpt_tableau__iready_apm`.

- [ ] **Step 1: Shape checks on the dev fact (BigQuery MCP, counts only)**

  Each must hold; record the numbers for the PR:
  - Row count by academic year and region project; 0 rows with
    `week_start_date_key` after today; 0 rows before academic year 2024.
  - 0 fact rows whose `student_enrollment_key` is missing from production
    `dim_student_enrollments`.
  - 0 fact rows whose `week_start_date_key` is missing from `dim_dates`.
  - Rows with every measure null, by academic year (the blank weeks). The design
    measured 232 past student-subject-weeks this year and 6.8% last year; a
    large gap from that needs explaining before the PR.
  - 2024: count of rows with minutes filled and `n_lessons_passed` null.
  - Regions: rows and filled rows by region project, so a region with no i-Ready
    data shows as all blank.
  - The view's cost: slot time and bytes of one full `count(*)` and one
    week-by-school aggregate over the dev fact. Propose a table only if those
    are slow enough to hurt a Cube read.

  Then run the Cube dry run from the marts pre-merge checklist:
  `uv run pytest tests/cube/test_cube_dry_run.py --cube-marts-dataset zz_<user>_kipptaf_marts --cube-marts-tables fct_iready_lessons_weekly`.

- [ ] **Step 2: Parity with the APM extract, academic years 2025 and 2026**

  Reduce production `rpt_tableau__iready_apm` to 1 row per student, subject and
  week (`rn_subject_week = 1`) and compare with the dev fact, joined through
  `dim_student_enrollments` to get the student number. Report, per year: keys on
  both sides, fact-only keys, extract-only keys, and for shared keys the count
  that differ on each of lessons passed, lessons completed, percent passed and
  minutes. For fact-only and extract-only keys, bucket by cause before
  reporting: the extract keeps only `rn_year = 1` and `enroll_status = 0`
  students and picks the stint enrolled on the Monday. Do not change the fact to
  match the extract. Each difference becomes a line for the APM owner.

- [ ] **Step 3: Lint and the layer check**

  Run trunk check on every changed file, and
  `uv run python scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratchpad>/pr.diff`
  on the final diff. Expected: no findings. Fix lint findings; formatting is the
  commit hook's.

- [ ] **Step 4: Push and open the PR**

  Body from `.github/pull_request_template.md`, no hard wraps, `Closes #6696`.
  Labels: the conventional-commit type, `dbt`, the i-Ready source label and
  `needs-model-owner`. Reviewer Notes hold:
  - **Owner decisions**, as proposals: the fact's grain, name and key inputs;
    `student_enrollment_key` as the only student FK; the mid-week transfer pick;
    storing the 3 flags and i-Ready's percent; the domain model's name and
    folder; and the 3 calls listed at the top of this plan. Two of these sit
    against a marts rule, and the PR says so plainly:
    - The enrollment FK is finer than the fact in a transfer week, so the fact
      picks a stint (_Grain_ in `.claude/rules/dbt-marts.md`). The other choice,
      1 row per stint and week, would attach one i-Ready weekly row to 2 fact
      rows and double the student's lessons.
    - The 3 flags can be derived from `n_lessons_passed` on the same row. They
      are stored so the thresholds have 1 home.
  - **Each column's reader**: the APM "i-Ready Weekly" sheet and the Cube member
    planned for it, from the gap catalog rows on #6696. A column with no reader
    named there comes out of the fact before the PR opens.
  - **For the APM owner**: blank versus zero, with the counts from Step 1; the
    2024 finding; every parity difference from Step 2; that the 0 i-Ready-exempt
    rows this year on the extract are still unexplained and that exemption lives
    on `fct_student_subject_status_annual`.
  - That no Cube member reads the fact yet, and the fact is a view by default.
  - Tests added and the verification that ran.

  After opening: offer to watch CI and to respond to the Claude review.
