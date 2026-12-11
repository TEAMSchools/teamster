# Literal Enrollment End Dates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every enrollment end date in kipptaf's domain models, marts, `rpt_`
models and Cube is the student's actual last enrolled day, in a column named
`last_enrolled_date`, converted from PowerSchool's day-after date in exactly 1
domain model per entity.

**Architecture:** The PowerSchool package keeps PowerSchool's convention. 3
domain models convert: `int_students__student_enrollments` (school stints),
`int_students__course_enrollments` (sections), and a new
`int_students__program_enrollments` (special programs). Consumers migrate to
`last_enrolled_date` first, while the old columns still exist, so each task
leaves the build green. Then the old columns, the union model and the 2
pass-throughs are removed.

**Tech Stack:** dbt (BigQuery), Cube YAML, pytest (`tests/cube/`).

**Spec:**
`docs/superpowers/specs/2026-12-04-literal-enrollment-end-dates-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-stat-student-test-dimensions`.
  Every command runs there, with `git -C <worktree>` and `uv run`.
- Column name, every entity: `last_enrolled_date` (domain models, `rpt_`);
  `last_enrolled_date_key` on `dim_student_enrollments`; `last_enrolled_date` on
  `dim_student_section_enrollments`; Cube member `last_enrolled_date`.
- PowerSchool conversion: `date_sub(<day-after date>, interval 1 day)`. Focus
  dates pass through. School stints use the clipped date (`exitdate_clipped`).
- Join rewrite: `d < exitdate` → `d <= last_enrolled_date`;
  `d between entrydate and exitdate` →
  `d between entrydate and last_enrolled_date`; `exitdate > d` →
  `last_enrolled_date >= d`; `exitdate >= d` → check intent, usually
  `last_enrolled_date >= d`. A `date_sub(exitdate, interval 1 day)` in a
  consumer becomes `last_enrolled_date`.
- System feeds keep today's values:
  `date_add(last_enrolled_date, interval 1 day)` with the comment
  `-- <system> expects the day after the last enrolled day`. Feeds:
  `rpt_illuminate__enrollment`, `rpt_illuminate__roster`,
  `rpt_illuminate__programs`, `rpt_clever__enrollments`,
  `rpt_deanslist__student_misc`, `rpt_deanslist__hs_transcript_programs`,
  `rpt_deanslist__designations`, `rpt_gsheets__njsmart_transfer_unverified`.
- Sheets read by people switch to literal dates with no add-back:
  `rpt_gsheets__kfwd_taf_contact_feed`, `rpt_gsheets__laptop_assignments`,
  `rpt_gsheets__absence_streak_roster`.
- No test that `last_enrolled_date >= entry date`: 2,007 legitimate section
  enrollments fail it.
- Retired models are disabled (`config: enabled: false`), never deleted
  (`.claude/rules/dbt-models.md`).
- `--target staging` writes (Task 1) need Charlie's authorization in the turn
  immediately before, each in its own Bash call (`.claude/rules/dbt-yaml.md`,
  _Shared staging writes_).
- Cube twins: every renamed one-column member's description equals its dbt
  column's, registered in `TWINS` in `tests/cube/test_cube_schema.py`.

## Review Focus

1. A half-open join missed in the sweep silently drops each stint's last day.
   Expected: enrolled-student counts on a stint's last day are unchanged. Pinned
   by the last-day check in Task 8.
2. An inclusive `between` that used the day-after date now loses its extra day.
   Expected: counts on the day after a stint ends drop. Pinned by the day-after
   check in Task 8.
3. Graduate placeholders (grade 99) have a null `entrydate`. Expected: they stay
   in `dim_student_enrollments` with a null `last_enrolled_date_key`. Pinned by
   a fixture row in Task 3's unit test.
4. A Focus stint still open has the June 30 default exit date. Expected:
   `last_enrolled_date` = June 30, not July 1. Pinned by a fixture row in Task
   3's unit test.
5. System feeds send exactly today's dates. Expected: 0 changed values per feed.
   Pinned by the feed diff in Task 8.

---

### Task 0: Baseline from prod

**Files:**

- Create: `<session scratchpad>/baseline_enddates.py` (not committed)

**Interfaces:**

- Produces: `<scratchpad>/baseline_enddates.json`, read by Task 8.

- [ ] **Step 1: Write `baseline_enddates.py`**, using `google.cloud.bigquery`
      against prod `teamster-332318`, run with
      `uv run --project /workspaces/teamster python -I`. It records:
  - Per region: distinct students enrolled on these dates in
    `kipptaf_marts.fct_student_attendance_enrollment_daily`: 2025-10-15,
    2026-03-15, and each region's last in-session day of AY2025.
  - Per region, AY2025: ADA and % chronically absent from
    `kipptaf_marts.fct_student_attendance_enrollment_periods`
    (`period_type = 'year'`).
  - Row count of every model touched in Tasks 1-7 (list from the rg commands in
    those tasks).
  - Every system feed in Global Constraints: the full rows, so Task 8 can diff
    the values.
- [ ] **Step 2: Run it.** Expected: the JSON file exists, and every count is
      non-zero.

### Task 1: Drop Focus no-shows in the Focus package

**Files:**

- Modify:
  `src/dbt/focus/models/intermediate/int_focus__student_enrollment_roster.sql`
- Modify:
  `src/dbt/focus/models/intermediate/properties/int_focus__student_enrollment_roster.yml`
- Modify:
  `src/dbt/focus/tests/int_focus__student_enrollment_roster__no_skipped_grade.sql`
  and
  `src/dbt/kippmiami/tests/int_focus__student_enrollment_roster__enrolled_in_finalsite.sql`
  (their `startdate < exitdate` no-show filters become redundant; keep them only
  if they still exclude something)

**Interfaces:**

- Produces: roster rows exclude `exitcode = 'DNE'` and `exitdate < startdate`.
  `rn_year`, `rn_all`, `year_in_school` and `year_in_network` rank without them.

- [ ] **Step 1: Write the failing unit test** `test_roster_drops_no_shows` on
      `int_focus__student_enrollment_roster` (`format: sql` fixtures). Given 1
      student with 3 stints: a `DNE` stint (start = exit = 2025-08-12), a
      same-day stint with exit code `W3A` (2025-08-13 to 2025-08-13), and a
      normal stint (2025-08-14 to 2026-06-30). Expect 2 rows: the `W3A` and the
      normal stint, with `rn_all` 1 and 2 counting from the latest. Add a fourth
      stint whose exit date is before its start, and expect it gone.
- [ ] **Step 2: Run it.**
      `uv run dbt test --select "test_type:unit,int_focus__student_enrollment_roster" --project-dir src/dbt/kippmiami --target dev`.
      Expected: FAIL (the `DNE` row is present).
- [ ] **Step 3: Filter in the roster's base CTE, before any window function.**
      Exclude `exitcode = 'DNE'` (comment: `-- DNE: did not enter, a no-show`)
      and `exitdate < startdate`. Each filter compares a column to a literal or
      a column (S10).
- [ ] **Step 4: Add a `warn` test on `stg_focus__student_enrollment`** that
      lists stints whose end date is before their start date. The description
      names Focus, the bad dates, and the fix: correct the enrollment's dates in
      Focus.
- [ ] **Step 5: Run the unit test and the model's tests in kippmiami dev.**
      Expected: PASS. Then
      `uv run dbt build --select int_focus__student_enrollment_roster+1 --project-dir src/dbt/kippmiami --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kippmiami/target/prod`.
      Expected: no errors. The roster has 116 fewer rows than prod (104 `DNE` +
      12 inverted).
- [ ] **Step 6: Seed CI.** Ask Charlie to authorize, restate it in the message,
      then in its own Bash call:
      `uv run dbt build --select int_focus__student_enrollment_roster --project-dir src/dbt/kippmiami --target staging`.
      Expected: built into `zz_stg_kippmiami_focus`.
- [ ] **Step 7: Commit** the files above with
      `fix(focus): drop no-show and inverted stints from the enrollment roster`.

### Task 2: Program enrollments domain model

**Files:**

- Create:
  `src/dbt/kipptaf/models/students/intermediate/int_students__program_enrollments.sql`
  and its `properties/int_students__program_enrollments.yml`
- Modify: the 8 readers of `int_powerschool__spenrollments`:
  `int_students__student_enrollments`, `int_students__attendance_interventions`,
  `int_extracts__student_enrollments`,
  `int_extracts__student_enrollments_subjects`,
  `int_powerschool__bucket_programs`, `rpt_tableau__home_instruction`,
  `rpt_deanslist__hs_transcript_programs`, `rpt_deanslist__designations`
- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/dim_student_bucket_status.sql` (line
  30 subtraction) and `int_students__bucket_assignments.sql`

**Interfaces:**

- Produces: `int_students__program_enrollments` at the grain of
  `int_powerschool__spenrollments`, same columns, with `exit_date`/`exitdate`
  replaced by `last_enrolled_date`. A unique test on its grain,
  `severity: error`. `int_students__bucket_assignments.last_enrolled_date` is
  literal for both PowerSchool and Focus buckets.

- [ ] **Step 1: Write the failing unit test**
      `test_program_enrollments_literal_end` on
      `int_students__program_enrollments`. Given a `spenrollments` row with exit
      date 2026-01-16, expect `last_enrolled_date` 2026-01-15.
- [ ] **Step 2: Run it.** Expected: FAIL (the model does not exist).
- [ ] **Step 3: Write the model.** It reads `int_powerschool__spenrollments` and
      passes every column through except the exit date, which becomes
      `last_enrolled_date`. Add `"students"` folder membership if needed (A11
      already lists `students`).
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Re-point the 8 readers** and apply the Global Constraints join
      rewrite. The 2 DeansList feeds add the day back. In
      `int_students__bucket_assignments`, convert the PowerSchool branch and
      pass Focus through. In `dim_student_bucket_status`, read
      `last_enrolled_date` and drop its own `date_sub`.
- [ ] **Step 6: Build.**
      `uv run dbt build --select int_students__program_enrollments+ int_students__bucket_assignments+ --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`
      from `src/dbt/kipptaf`. Expected: no errors. Row counts match Task 0 for
      every re-pointed model.
- [ ] **Step 7: Commit**
      `refactor(dbt): convert program enrollment end dates in one domain model`.

### Task 3: School stints read the enrollments model

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__student_enrollments.sql`
  and its yml (`last_enrolled_date` description: the student's last enrolled day
  in the stint, clipped to the day before any next stint starts)
- Modify: the readers of `int_students__student_enrollment_union`:
  `rg -l 'int_students__student_enrollment_union' src/dbt/kipptaf/models src/dbt/kipptaf/tests`
  (every file it lists, except the union model itself)
- Modify: `dim_student_enrollments.sql` and `.yml` (read the enrollments model
  alone; `exit_date_key` → `last_enrolled_date_key`; unit test
  `test_student_enrollments_latest_flags` fixtures)
- Modify: `int_students__student_enrollment_union.yml` (`enabled: false`)

**Interfaces:**

- Consumes: Task 1's roster (no `DNE`).
- Produces: `dim_student_enrollments.last_enrolled_date_key` (date). Status dims
  and facts read `int_students__student_enrollments.last_enrolled_date`.

- [ ] **Step 1: Update the unit test** `test_student_enrollments_latest_flags`.
      Mock only `int_students__student_enrollments` and `int_students__schools`.
      Add `last_enrolled_date` and assert `last_enrolled_date_key` equals it.
      Add a grade-99 row with a null `entrydate` (Review Focus 3), and a Focus
      row with `last_enrolled_date` 2026-06-30 (Review Focus 4).
- [ ] **Step 2: Run it.** Expected: FAIL (the model still reads the union).
- [ ] **Step 3: Rewrite `dim_student_enrollments`** to read
      `int_students__student_enrollments` alone. Every column comes from it. The
      flags read its `rn_undergrad` and `rn_school_level` directly.
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Re-point the union readers** to
      `int_students__student_enrollments` and apply the join rewrite. The 5
      status dims (`dim_student_iep_status`, `_504_status`, `_ell_status`,
      `_meal_eligibility_status`, `dim_student_bucket_status`) drop their own
      `date_sub`. Disable the union model.
- [ ] **Step 6: Build.**
      `uv run dbt build --select int_students__student_enrollments+ --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod --exclude resource_type:unit_test`,
      then run the unit tests for `marts`. Expected: no errors.
      `dim_student_enrollments` has the Task 0 row count minus the Miami `DNE`
      and inverted rows.
- [ ] **Step 7: Commit**
      `refactor(dbt): read school stints from int_students__student_enrollments`.

### Task 4: Course enrollments

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__course_enrollments.sql`
  (lines 115 and 123 stop adding a day; PowerSchool branch subtracts one) and
  its yml
- Modify: readers of `cc_dateleft`, `dateleft` and course `exit_date`:
  `rg -lw 'cc_dateleft|dateleft|exit_date' src/dbt/kipptaf/models src/dbt/kipptaf/tests --glob '*.sql'`,
  excluding the `powerschool/` and `focus/` source folders and program or bucket
  models done in Task 2
- Modify: `dim_student_section_enrollments.sql` and `.yml` (`exit_date` →
  `last_enrolled_date`)

**Interfaces:**

- Produces: `int_students__course_enrollments.last_enrolled_date` (date), from
  Focus `effective_end_date` and PowerSchool `dateleft - 1`. `cc_dateleft` and
  `exit_date` removed.

- [ ] **Step 1: Write the failing unit test**
      `test_course_enrollments_literal_end`. Given a PowerSchool `cc` row with
      `dateleft` 2026-01-16, expect `last_enrolled_date` 2026-01-15. Given a
      Focus schedule row with `effective_end_date` 2026-01-15, expect
      2026-01-15. Given a PowerSchool dropped section with `dateleft` =
      `dateenrolled` = 2025-09-02, expect `last_enrolled_date` 2025-09-01 and
      the row kept.
- [ ] **Step 2: Run it.** Expected: FAIL.
- [ ] **Step 3: Implement** in `int_students__course_enrollments`. Remove
      `cc_dateleft` and `exit_date` from the output.
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Sweep the readers** with the join rewrite.
      `rpt_illuminate__roster` adds the day back.
- [ ] **Step 6: Build** `int_students__course_enrollments+` as in Task 3,
      Step 6. Expected: no errors. `dim_student_section_enrollments` row count
      matches Task 0.
- [ ] **Step 7: Commit** `refactor(dbt): literal section enrollment end dates`.

### Task 5: Retire the 2 PowerSchool pass-throughs

**Files:**

- Modify: `src/dbt/kipptaf/models/powerschool/base/properties/` yml for
  `base_powerschool__student_enrollments` and
  `base_powerschool__course_enrollments` (`enabled: false`)
- Modify: their 45 readers:
  `rg -l 'base_powerschool__(student|course)_enrollments' src/dbt/kipptaf/models src/dbt/kipptaf/tests | grep -v models/powerschool/base`

**Interfaces:**

- Produces: no kipptaf model refs either pass-through.

- [ ] **Step 1: Swap each ref** to `int_students__student_enrollments` or
      `int_students__course_enrollments`. Any end-date use gets the join
      rewrite. Check `tests/assets/test_assets_dbt.py` for their asset keys
      (`tests/CLAUDE.md`).
- [ ] **Step 2: Disable both pass-throughs.**
- [ ] **Step 3: Build** every changed model
      (`--select state:modified+ --state /workspaces/teamster/src/dbt/kipptaf/target/prod`,
      dev, defer, favor-state). Expected: no errors. Row counts match Task 0.
- [ ] **Step 4: Commit**
      `refactor(dbt): retire the PowerSchool enrollment pass-throughs`.

### Task 6: Sweep the remaining stint end dates

**Files:**

- Modify:
  `rg -lw 'exitdate|exitdate_clipped' src/dbt/kipptaf/models src/dbt/kipptaf/tests --glob '*.sql'`,
  excluding the `powerschool/` and `focus/` source folders. This includes
  `int_extracts__student_enrollments` and its readers, and the direct package
  readers `int_students__students`,
  `rpt_tableau__student_attrition_over_time_v1`,
  `rpt_tableau__student_info_audit`, `rpt_google_directory__users_import`, which
  move to the domain model.
- Modify: `int_students__student_enrollments` and
  `int_extracts__student_enrollments` (drop `exitdate` and `exitdate_clipped`
  from the output)

**Interfaces:**

- Produces: no kipptaf model outside the source folders outputs `exitdate`.

- [ ] **Step 1: Sweep** with the join rewrite. The system feeds add the day
      back. The 3 people-read Sheets switch to literal dates.
- [ ] **Step 2: Remove** `exitdate` and `exitdate_clipped` from both models'
      outputs and ymls.
- [ ] **Step 3: Verify none remain.**
      `rg -nw 'exitdate|exitdate_clipped' src/dbt/kipptaf/models src/dbt/kipptaf/tests | grep -vE 'models/(powerschool|focus)/'`.
      Expected: only system-feed lines and the conversion points.
- [ ] **Step 4: Build** `state:modified+` as in Task 5. Expected: no errors.
- [ ] **Step 5: Commit**
      `refactor(dbt): read literal last enrolled dates everywhere`.

### Task 7: Cube, rules and docs

**Files:**

- Modify: `src/cube/model/cubes/students/student_school_enrollments.yml`,
  `student_section_enrollments.yml`, and the 4 views listing `exit_date`
  (`rg -lw exit_date src/cube/model`)
- Modify: `tests/cube/test_cube_schema.py` (`TWINS`)
- Modify: `.claude/rules/dbt-sql.md` (S13 and its _Date-range joins_ section),
  `src/dbt/kipptaf/models/marts/CLAUDE.md` (_SCD2 status dims_ half-open exit
  bullet)

**Interfaces:**

- Consumes: Tasks 3 and 4's mart columns.

- [ ] **Step 1: Rename the Cube members** to `last_enrolled_date`
      (`sql: CAST(last_enrolled_date_key AS TIMESTAMP)` on school enrollments,
      `CAST(last_enrolled_date AS TIMESTAMP)` on sections). The description is
      the dbt column's, word for word. Update the 4 views.
      `rg -nw exit_date src/cube/model` returns nothing.
- [ ] **Step 2: Register the twins and run** `uv run pytest tests/cube/` (after
      `npm ci` in `src/cube` if `node_modules` is missing). Expected: all pass,
      0 skipped.
- [ ] **Step 3: Rewrite S13** for literal end dates: stints end on their last
      enrolled day, consecutive stints share no date, and
      `between entry and     last_enrolled_date` is correct. Keep the rule ID.
      Update the marts CLAUDE.md bullet the same way.
- [ ] **Step 4: Lint**
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed md, yml, sql> </dev/null`.
      Expected: no lint issues (formatting is the hook's).
- [ ] **Step 5: Commit**
      `refactor(cube): rename exit_date to last_enrolled_date`.

### Task 8: Verify against the baseline and push

**Files:**

- Create: `<session scratchpad>/verify_enddates.py` (not committed)

- [ ] **Step 1: Rerun Task 0's measures** against the dev builds, with every
      changed model selected and `--favor-state` (`dbt-local-dev`). Expected:
  - Enrolled counts on each sample date: equal, except Miami lower by the `DNE`
    students enrolled that day.
  - Last-day check (Review Focus 1): each region's count of students enrolled on
    their stint's last day is unchanged.
  - Day-after check (Review Focus 2): dashboard models that used
    `between ... exitdate` count fewer students on the day after a stint ends.
    Report the drop per model.
  - ADA and chronic absence: explained by the 2 changes above, per region.
  - System feeds (Review Focus 5): 0 changed values.
- [ ] **Step 2: Report each difference** to Charlie with its cause before
      pushing.
- [ ] **Step 3: Push** the branch. Watch CI and fetch the dbt Cloud warnings
      (`pr-ci-review`).
- [ ] **Step 4: Update the PR 6537 body** with the end-date change, the
      filled-value list for the enrollment owner, and the `DNE` assumption.
