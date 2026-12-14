# Average Daily Enrollment on the Daily Fact Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give `fct_student_attendance_enrollment_daily` post-exit rows, an
`is_enrolled` flag and an `is_full_year_credited` flag, so #6534 can compute ADE
from it, and move the rules sheet and `resident_district_code` here from #6534.

**Architecture:** `int_students__enrollment_daily` extends each stint's window
to the student's next stint in the same region (or the school's last day) and
flags enrolled days. The fact blanks post-exit attendance and status, and
computes Camden's credit through `dim_locations` → `dim_regions` →
`int_finance__ade_rules`. Cube filters `count_students` on `is_enrolled`.

**Tech Stack:** dbt (BigQuery), Cube YAML, trunk.

**Spec:**
`docs/superpowers/specs/2026-12-10-ade-enrollment-daily-fact-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-ade-enrollment-daily-fact`.
  Every `git` call is `git -C <worktree>`. Every command runs with `uv run` from
  the worktree root. Never touch `/workspaces/teamster/src`.
- Dev build:
  `uv run dbt build --select <selector> --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`.
  Run builds in the foreground, bounded with `2>&1 | tail -n 30`. Load the
  `dbt-local-dev` skill before the first build.
- Unit tests:
  `uv run dbt test --select "test_type:unit,<model>" --project-dir src/dbt/kipptaf --target dev`
  plus the same `--defer --favor-state --state` flags.
- Never run `--target staging` or `--target prod`. Hand
  `stage_external_sources --target staging` to Charlie.
- Files moved from #6534 come from git ref `abba8358c3`. Read them with
  `git -C <worktree> show abba8358c3:<path>`.
- `student_day_key` (`student_number`, `_dbt_source_project`, `calendardate`)
  must stay unique. Post-exit rows never overlap another stint of the same
  student in the same `_dbt_source_project` and academic year.
- No count, sum, rate or periods-fact value changes for a student on a day they
  are enrolled.
- No rounding columns. Every rules-sheet row says `none` and `pending`.
- Unit-test fixtures for models not yet in the warehouse
  (`int_finance__ade_rules`, the changed `int_students__enrollment_daily`) use
  `format: sql`.
- Stage files by name in `git add`. Commits follow conventional commits and end
  with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Before pushing SQL, YAML or markdown:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
  from the worktree root. Fix lint findings. Formatting is the commit hook's
  job.
- Comments and descriptions follow `.claude/rules/comments.md`: the why only,
  with no counts, dates or history.

## Review Focus

1. **A student who leaves and re-enrolls at the same school in the same year.**
   The second stint must cap the first stint's post-exit rows, exactly as a
   school change does. Test it in Task 3
   (`test_..._same_school_reentry_caps_tail`).
2. **A stint that closes on the school's last in-session day.** It gets no
   post-exit rows, and `is_enrolled` is true on its last day. Test it in Task 3
   (`test_..._exit_on_last_day_has_no_tail`).
3. **A stray attendance row on a post-exit day.** This happens around the Focus
   cutover. The row gets 0 membership and no attendance, and it never moves
   `n_membership_days_ytd`. Test it in Task 4.
4. **A credit date on a weekend.** The calendar row exists with
   `is_enrolled = true` when the stint covers the date, so the credit still
   applies. Test it in Task 4 (`test_..._credit_date_on_weekend`).
5. **A region with no rules row for a year.** `full_year_credit_date` is null,
   so no credit, no error, and no dropped rows from the left join. Test it in
   Task 4 (`test_..._missing_rules_row_no_credit`). Task 1's coverage test flags
   the gap.

---

### Task 1: Rules sheet models

**Files:**

- Modify: `src/dbt/kipptaf/models/google/sheets/sources-external.yml`: add the
  `src_google_sheets__finance__ade_rules` entry from `abba8358c3`.
- Create:
  `src/dbt/kipptaf/models/google/sheets/staging/stg_google_sheets__finance__ade_rules.sql`
  and `.../staging/properties/stg_google_sheets__finance__ade_rules.yml`, from
  `abba8358c3`.
- Create:
  `src/dbt/kipptaf/models/finance/intermediate/int_finance__ade_rules.sql` and
  `.../intermediate/properties/int_finance__ade_rules.yml`, from `abba8358c3`.
- Create: `src/dbt/kipptaf/tests/finance/test_ade_rules_coverage.sql`, plus its
  entry in `src/dbt/kipptaf/tests/properties.yml`.

**Interfaces:**

- Produces: `int_finance__ade_rules`, unique on (`region` string,
  `academic_year` int64), with columns `region`, `academic_year`,
  `self_contained_handling` string, `full_year_credit_date` date and `notes`
  string. `region` values match `dim_regions.name`.

- [ ] **Step 1:** Copy the 5 files. Do not take #6534's other
      `sources-external.yml` hunks; there are none, but confirm with
      `git diff origin/main...abba8358c3 -- <file>`.
- [ ] **Step 2:** Trim `int_finance__ade_rules.sql` and its YAML to the 5
      columns above. Drop `rounding_rule`, `rounding_status` and
      `status_as_of_rule`. The staging model keeps every sheet column.
- [ ] **Step 3:** Set every test on the staging YAML to
      `config: severity: warn`. Rewrite the model description's "Every test is
      an error gate…" sentence: the tests warn, and they become gates only if
      Finance asks for a paused refresh. Keep `not_null` paired with each
      `accepted_values`. The `int_` uniqueness test stays `error`.
- [ ] **Step 4:** Write the coverage test. It returns 1 row per (region,
      academic_year) missing from `stg_google_sheets__finance__ade_rules`, for
      regions `Newark`, `Camden`, `Paterson`, `Miami` × years
      `{{ var("current_academic_year") }} - 4` through
      `{{ var("current_academic_year") }}`. Build the expected set with
      `unnest`, not a ref to a mart. In `tests/properties.yml`, give it a
      description naming the fix (add the row to the ADE Attrition Rules tab)
      and the owner (data model owner), `config: severity: warn`,
      `tags: [google_sheet]` and
      `meta.dagster.ref: {name: stg_google_sheets__finance__ade_rules}`.
- [ ] **Step 5:** Stage the source into dev (personal schema, no authorization
      needed):
      `uv run dbt run-operation stage_external_sources --args "select: google_sheets.src_google_sheets__finance__ade_rules" --project-dir src/dbt/kipptaf --target dev`.
      Then build `stg_google_sheets__finance__ade_rules+1` (the dev build
      command, selector
      `stg_google_sheets__finance__ade_rules int_finance__ade_rules test_ade_rules_coverage`).
      Expected: all pass, coverage test 0 rows.
- [ ] **Step 6:** Lint the 7 files, then commit:
      `feat(dbt): add the ADE rules sheet models`.

### Task 2: `resident_district_code` and the enrollment uniqueness test

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__student_enrollments.sql`
  and `.../properties/int_students__student_enrollments.yml`.
- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollments.sql`
  and `.../properties/dim_student_enrollments.yml` (column + unit-test fixture).

**Interfaces:**

- Produces: `int_students__student_enrollments.districtcoderesident_stint`
  (string, nullable) and `dim_student_enrollments.resident_district_code`
  (string, `Unknown` when null).

- [ ] **Step 1:** Apply #6534's hunks for these 4 files:
      `git -C <worktree> diff origin/main...abba8358c3 -- <4 paths> | git -C <worktree> apply -3`.
      Resolve any conflict against current `main` by keeping main's code and
      re-adding #6534's lines.
- [ ] **Step 2:** On `int_students__student_enrollments.yml`, set the model's
      `dbt_utils.unique_combination_of_columns` test to
      `config: severity: error`.
- [ ] **Step 3:** Build
      `int_students__student_enrollments dim_student_enrollments` with the dev
      build command, and run their unit tests. Expected: pass, including
      `test_student_enrollments_latest_flags` with the
      `districtcoderesident_stint` fixture column.
- [ ] **Step 4:** Lint, then commit:
      `feat(dbt): add the district of residence to student enrollments`.

### Task 3: Post-exit rows in `int_students__enrollment_daily`

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__enrollment_daily.sql`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__enrollment_daily.yml`

**Interfaces:**

- Produces: new column `is_enrolled` (bool, never null) on
  `int_students__enrollment_daily`. Row set: today's rows, plus post-exit rows
  from `stint_last_day + 1` through
  `least(next_entrydate - 1, year_last_in_session, today)`, where
  `next_entrydate` is the next non-no-show stint's `entrydate` for the same
  `student_number`, `_dbt_source_project` and `academic_year`. Other columns are
  unchanged. `membershipvalue` on post-exit rows keeps the calendar's value.
  Task 4 gates it.

- [ ] **Step 1: Prod check for ties.** Run with the BigQuery MCP: count
      (`student_number`, `_dbt_source_project`, `academic_year`, `entrydate`)
      groups with more than 1 row in
      `kipptaf_extracts.int_extracts__student_enrollments` (or wherever the
      relation lives; find it in `INFORMATION_SCHEMA`), where
      `last_enrolled_date >= entrydate or last_enrolled_date is null`.
      Expected: 0. If it's not 0, stop and report to Charlie.
- [ ] **Step 2: Write the failing unit tests** in the YAML (`format: sql`
      inputs, same 4 refs as
      `test_int_students__enrollment_daily_stint_windows`):
  - `test_int_students__enrollment_daily_leaver_tail_runs_to_year_end`: a stint
    ending mid-year has rows through `year_last_in_session`. `is_enrolled` is
    true through the last enrolled day and false after.
  - `test_int_students__enrollment_daily_next_stint_caps_tail`: 2 stints at
    different schools, same region. The first's last row is the day before the
    second's `entrydate`, with no date appearing twice.
  - `test_int_students__enrollment_daily_same_school_reentry_caps_tail`: as
    above, same school.
  - `test_int_students__enrollment_daily_other_region_does_not_cap`: the second
    stint is in another `_dbt_source_project`. The first's tail still runs to
    year end.
  - `test_int_students__enrollment_daily_no_show_has_no_rows_and_no_cap`: a
    stint with `last_enrolled_date < entrydate` produces 0 rows and does not cap
    the stint before it.
  - `test_int_students__enrollment_daily_exit_on_last_day_has_no_tail`.
  - Add `is_enrolled: true` to every expected row of the 2 existing unit tests.
    Their expected rows change in no other way.
- [ ] **Step 3:** Run the unit tests. Expected: the new ones FAIL (no
      `is_enrolled` column, no tail rows).
- [ ] **Step 4: Implement.** In `stint_bounds`, exclude no-shows
      (`last_enrolled_date < entrydate`) and add
      `lead(entrydate) over (partition by student_number, _dbt_source_project, academic_year order by entrydate) as next_entrydate`.
      In `enrollment_windows`, keep the enrolled end as `enrolled_end` (today's
      `window_end` expression) and set
      `window_end = least(coalesce(date_sub(next_entrydate, interval 1 day), year_last_in_session), year_last_in_session, current_date(...))`.
      Select `d.date_key <= w.enrolled_end as is_enrolled`. Keep the S6 order.
- [ ] **Step 5:** Run the unit tests. Expected: all 8 pass. Then build the model
      (dev build command, `--select int_students__enrollment_daily`). Expected:
      uniqueness test passes.
- [ ] **Step 6:** YAML: add `is_enrolled` with a description (true on the
      stint's own days; false on the days after it ends, through the student's
      next stint in the region or the school's last day). Update the model
      description's row rule the same way.
- [ ] **Step 7:** Lint, then commit:
      `feat(dbt): extend enrollment days past each stint's exit`.

### Task 4: Gating and credit in `fct_student_attendance_enrollment_daily`

**Files:**

- Modify:
  `src/dbt/kipptaf/models/marts/facts/fct_student_attendance_enrollment_daily.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/facts/properties/fct_student_attendance_enrollment_daily.yml`

**Interfaces:**

- Consumes: `int_students__enrollment_daily.is_enrolled` (Task 3) and
  `int_finance__ade_rules.full_year_credit_date` keyed on (`region`,
  `academic_year`) (Task 1).
- Produces: fact columns `is_enrolled` (bool, not null) and
  `is_full_year_credited` (bool, not null). Read by Task 5 (Cube) and #6534.

- [ ] **Step 1: Write the failing unit tests** (`format: sql`; add
      `dim_locations`, `dim_regions` and `int_finance__ade_rules` inputs):
  - `test_days_post_exit_row_is_blank`: a post-exit day with a stray attendance
    row (`membershipvalue = 1`, `attendancevalue = 1`) yields
    `membership_value = 0`. Null: `attendance_value`, `attendance_code`,
    `present_weight`, `attendance_category`, every `is_*` attendance flag,
    `n_membership_days_ytd`, `n_present_days_ytd`, `ada_tier`,
    `is_chronically_absent`, `is_truant` and `n_absent_days_rolling_90`. The
    next enrolled day's `n_membership_days_ytd` equals the count before the gap.
  - `test_days_credit_after_exit`: Camden rules row with
    `full_year_credit_date = 2025-04-30`. A stint covering it exits 2025-05-15.
    Post-exit rows have `is_full_year_credited = true` on school days and on a
    Saturday. Enrolled rows have false.
  - `test_days_no_credit_when_exit_before_credit_date`: exit 2025-04-15, all
    false.
  - `test_days_credit_date_on_weekend`: credit date is a Saturday the stint
    covers, so the flag is true after exit.
  - `test_days_credit_moves_to_later_stint`: credited stint exits, a second
    Camden stint starts and exits. The second stint's post-exit rows are true,
    and the second stint's enrolled rows are false.
  - `test_days_missing_rules_row_no_credit`: no rules row, so the flag is false
    and the row count is unchanged.
  - Add the 3 new inputs (empty, `select ... where false`) to the 4 existing
    unit tests, plus `is_enrolled: true` on their
    `int_students__enrollment_daily` rows. Their expected outputs don't change
    except the 2 new columns.
- [ ] **Step 2:** Run the unit tests. Expected: the new ones FAIL.
- [ ] **Step 3: Implement.** In `daily`, carry `ed.is_enrolled`. Replace
      `coalesce(ada.membershipvalue, ed.membershipvalue)` with
      `if(ed.is_enrolled, coalesce(ada.membershipvalue, ed.membershipvalue), 0)`.
      Take every attendance column through
      `if(ed.is_enrolled, ada.<col>, null)`. Don't put `ed.is_enrolled` in the
      `ada` join's `on`: S11 bans a from-table filter in a left join's `on`.
      Join `dim_locations` on `location_key`, `dim_regions` on `region_key`, and
      `int_finance__ade_rules` on
      `dr.name = ar.region and ed.academic_year = ar.academic_year` (all
      `left join`). In `running`, add
      `logical_or(is_enrolled and calendardate = full_year_credit_date) over (partition by student_number, _dbt_source_project, academic_year order by calendardate rows between unbounded preceding and current row) as has_full_year_credit`.
      In the final select:
  - wrap `n_membership_days_ytd`, `n_present_days_ytd`, `ada_tier`,
    `is_chronically_absent`, `is_truant` and `n_absent_days_rolling_90` in
    `if(is_enrolled, <expr>, null)`
  - add `is_enrolled`
  - add
    `coalesce(not is_enrolled and has_full_year_credit, false) as is_full_year_credited`
- [ ] **Step 4:** Run the unit tests. Expected: all 10 pass.
- [ ] **Step 5:** Build the fact (dev build command,
      `--select fct_student_attendance_enrollment_daily fct_student_attendance_enrollment_periods`).
      Expected: both build, `student_day_key` and `student_period_key` stay
      unique, the `ada_tier`/`is_truant` expression test passes, and the 5
      periods unit tests pass unchanged. If BigQuery refuses the plan as "query
      is too complex", map the region through a domain `int_` that carries the
      region name instead of `dim_locations`/`dim_regions`. Record the switch in
      a dated revision section at the end of the spec.
- [ ] **Step 6:** YAML: add `is_enrolled` and `is_full_year_credited` with
      descriptions. Say that ADE membership on a day is `membership_value` plus
      1 when `is_full_year_credited and is_in_session_day`, and that headcounts
      filter `is_enrolled`. Add `not_null` on `is_enrolled` (not guaranteed by
      this model's SQL: it passes through from the `int_`). Skip `not_null` on
      `is_full_year_credited`, which the `coalesce` guarantees. Update the model
      description: rows run past each stint's last day, and `is_enrolled` marks
      the student's own enrolled days. Update the descriptions of the blanked
      columns to say they're null after exit.
- [ ] **Step 7:** Lint, then commit:
      `feat(dbt): add enrollment and full-year credit flags to the daily fact`.

### Task 5: Cube and docs

**Files:**

- Modify:
  `src/cube/model/cubes/students/student_attendance_enrollment_daily.yml`
- Modify:
  `src/cube/model/views/students/student_attendance_enrollment_daily_view.yml`
- Modify: `.claude/rules/cube-authoring.md` (point-in-time headcount note, near
  line 428)
- Modify: `src/dbt/kipptaf/CLAUDE.md` (the _Point-in-time enrollment headcount_
  paragraph)
- Regenerate: `docs/reference/marts-data-models.md` via
  `uv run scripts/generate_marts_reference.py` (only if output changes)

**Interfaces:**

- Consumes: fact columns `is_enrolled` and `is_full_year_credited` (Task 4).

- [ ] **Step 1:** Read `src/cube/CLAUDE.md` and load the rules it names before
      editing. Add filter `{CUBE}.is_enrolled` to `count_students`, and say in
      its description that it counts students enrolled on the day. Add an
      `is_enrolled` boolean dimension to the cube and include it in the view.
      Rewrite the view description's "one row per student per calendar day they
      were enrolled" to describe post-exit rows and the `is_enrolled` filter.
      Don't expose `is_full_year_credited` in Cube (non-goal).
- [ ] **Step 2:** Run
      `uv run pytest tests/cube/test_cube_schema.py -q 2>&1 | tail -n 20`.
      Expected: pass. If it needs live credentials and is skipped, say so in the
      PR.
- [ ] **Step 3:** Update the `cube-authoring.md` note and the kipptaf
      `CLAUDE.md` paragraph. The fact carries a row for every calendar day of a
      stint and the days after it ends until the student's next stint in the
      region. A headcount filters `is_enrolled`. Grep for other copies first:
      `rg -n "every calendar day inside a stint" .claude src docs`.
- [ ] **Step 4:** Run the marts reference generator. Commit its output only if
      it changed.
- [ ] **Step 5:** Lint, then commit:
      `feat(cube): count only enrolled days in student headcounts`.

### Task 6: Acceptance against prod

**Files:** none. This task is queries and the PR.

- [ ] **Step 1:** With the BigQuery MCP, compare the dev fact
      (`zz_<user>_kipptaf_marts.fct_student_attendance_enrollment_daily`) to
      prod `kipptaf_marts`, for AY2022 to AY2026, grouped by `academic_year`,
      `date_key` and `location_key`:
  - `count(distinct student_enrollment_key)` where dev `is_enrolled`
  - `sum(membership_value)`
  - `sum(attendance_value)` where `membership_value = 1`
  - `countif(is_chronically_absent)`

  Expected: 0 differing groups. The only exception is days after the prod build
  date; compare through the earlier of the two build dates.

- [ ] **Step 2:** Compare `fct_student_attendance_enrollment_periods` dev vs
      prod: row count and `count(distinct student_period_key)` per academic
      year. Expected: equal.
- [ ] **Step 3:** Count dev rows with `not is_enrolled` per academic year.
      Expected: near 126K / 146K / 127K / 172K / 41K for AY2022 to AY2026, the
      spec's measurement. Grow AY2026 by the days elapsed. A large gap (more
      than 10%) means stop and report.
- [ ] **Step 4:** Count `is_full_year_credited and is_in_session_day` by region
      and year. Expected: Camden > 0 for AY2022 to AY2025, and 0 for every other
      region.
- [ ] **Step 5:** Hand Charlie the staging command for the new source:
      `uv run dbt run-operation stage_external_sources --args "select: google_sheets.src_google_sheets__finance__ade_rules" --project-dir src/dbt/kipptaf --target staging`.
      Wait for confirmation that it ran before pushing.
- [ ] **Step 6:** Push. Open the PR with `.github/pull_request_template.md`,
      `Closes #6720` and `Refs #6534`, and give the acceptance results as counts
      only, with no student values. Then invoke `pr-ci-review` and follow it for
      CI and `claude-review`.
