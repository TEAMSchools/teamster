# FRESH Two-Year Enrollment View Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** FRESH shows the recruitment year and the year after it, behind one
year selector, without changing any current-year number.

**Architecture:** The five existing FRESH dbt models emit rows for two
enrollment years instead of one; no new models and no new var. The Tableau
workbook gets one parameter and one calculated field per data source that labels
the lowest year in the data `Current year`, so the workbook is correct on
one-year and two-year data and ships to production before the dbt change.

**Tech Stack:** dbt on BigQuery (`src/dbt/kipptaf`), Tableau `.twb` XML edited
through the `tableau-workbook-xml` skill, `tableauserverclient` under pytest for
credentialed steps.

**Spec:** `docs/superpowers/specs/2026-11-30-fresh-two-year-view-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-fresh-two-year-view`
  (called `<wt>` below). Every git call is `git -C <wt>`; every file path is
  absolute under `<wt>`; every dbt call is
  `uv run dbt ... --project-dir <wt>/src/dbt/kipptaf`.
- Invoke the `fresh-dashboard` skill before touching a FRESH model, the
  `dbt-local-dev` skill before the first dbt command, and the
  `tableau-workbook-xml` skill before any workbook step.
- The window is `var("finalsite_recruitment_year")` and that value plus one,
  written inline as `{{ var("finalsite_recruitment_year") }} + 1`. No new var,
  no macro, no new model, no new column for the selector.
- Every `academic_year = 2026` row of
  `rpt_tableau__fresh_dashboard_progress_to_goals`,
  `rpt_tableau__fresh_dashboard_aggregated` and
  `rpt_tableau__fresh_dashboard_qc` matches prod. A difference is a defect.
- `rpt_tableau__fresh_dashboard_qc` holds current-year rows only.
- Do not fix anything under _Known issues, need to fix_ in
  `docs/models/fresh-dashboard-data-model.md`.
- Claude does not write to the goals, crosswalk, exclude-ids or locations
  sheets.
- No student names, ids or row values in commits, the PR, or issue comments.
- Release order is fixed: stakeholder review on a review copy, then the
  production workbook, then the dbt merge. Do not merge the dbt PR before the
  production workbook carries the year logic.
- A production workbook publish needs the owner's two typed confirmations, as
  the `tableau-workbook-xml` skill states. Claude does not merge the PR.

## Review Focus

1. **A next-year record whose assigned school is not in the locations sheet**
   resolves to `schoolid = 0` and vanishes from Progress to Goals. Expected: it
   is counted and reported, not silently lost. Pinned in Task 5, step 4.
2. **`Next year` selected on a tab with no next-year rows.** Expected: the
   header still names the year and the tab is empty, not broken. Pinned in Task
   8, step 3.
3. **A `2027_28` export file starts loading.** Expected: next-year rows switch
   to it and a warning fires if records exist only in a newer file than the one
   read. Pinned in Task 2, step 2.
4. **The var is bumped to 2027.** Expected: every model compiles and the
   workbook needs no edit. Pinned in Task 4, step 6.
5. **A goals-sheet row for a year outside the window.** Expected: it reaches no
   `rpt_` model. Pinned in Task 4, step 1.

---

### Task 1: Read both years in the student scaffold

**Files:**

- Modify:
  `<wt>/src/dbt/kipptaf/models/extracts/tableau/intermediate/int_tableau__finalsite_student_scaffold.sql`
- Create:
  `<wt>/src/dbt/kipptaf/tests/test_int_tableau__finalsite_student_scaffold_window_years.sql`
- Modify: `<wt>/src/dbt/kipptaf/tests/properties.yml`

**Interfaces:**

- Consumes: `int_finalsite__status_report_unpivot` columns
  `enrollment_academic_year`, `file_year`, `_dagster_partition_key`.
- Produces: `int_tableau__finalsite_student_scaffold` with the same columns as
  today, now holding rows for both window years. Later tasks rely on
  `enrollment_academic_year` being in {var, var + 1}.

- [ ] **Step 1: Set up the worktree for dbt.** Run
      `uv run dbt deps --project-dir <wt>/src/dbt/kipptaf` in its own call, then
      refresh the prod manifest with
      `uv run dbt parse --target prod --project-dir <wt>/src/dbt/kipptaf --target-path target/prod`.

- [ ] **Step 2: Write the failing test.** The singular test returns one row per
      problem and passes when empty:

```sql
with
    years as (
        select
            min(enrollment_academic_year) as min_year,
            max(enrollment_academic_year) as max_year,
            count(distinct enrollment_academic_year) as n_years,
        from {{ ref("int_tableau__finalsite_student_scaffold") }}
    )

select min_year, max_year, n_years,
from years
where
    min_year != {{ var("finalsite_recruitment_year") }}
    or max_year != {{ var("finalsite_recruitment_year") }} + 1
    or n_years != 2
```

Register it in `tests/properties.yml` with `severity: error`.

- [ ] **Step 3: Run it and confirm it fails** on the missing 2027 row:
      `uv run dbt build --select int_tableau__finalsite_student_scaffold test_int_tableau__finalsite_student_scaffold_window_years --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state target/prod`

- [ ] **Step 4: Add the file picker.** New CTE `window_year_files`, one row per
      window year, read from `int_finalsite__status_report_unpivot`:
      `enrollment_academic_year` and `source_file_year`. `source_file_year` is
      the year itself when any row has `file_year = enrollment_academic_year`,
      else `var("finalsite_recruitment_year")`.

- [ ] **Step 5: Rewire `latest_status_calc`.** Inner join `window_year_files` on
      `enrollment_academic_year` and `r.file_year = source_file_year`; drop the
      `where` on the var. Join the crosswalk on `enrollment_type` and
      `detailed_status` only (keep `valid_detailed_status` and `not qa_flag`).

- [ ] **Step 6: Rewire the `Current` branch of `roster`.** Remove
      `r.enrollment_academic_year = u.file_year` from its crosswalk join; keep
      the other four keys.

- [ ] **Step 7: Scope the SIS lookups to the window.** In
      `focus_enrollments_with_finalsite` and the NJ branch of
      `enrollment_lookup`, replace `= var` with membership in the two window
      years (two plain comparisons joined by `or` break S10; use
      `between {{ var(...) }} and {{ var(...) }} + 1`).

- [ ] **Step 8: Take the first-day-of-school year from the row.** In
      `custom_fdos_dates`, each `date(...)` uses `enrollment_academic_year` in
      place of the var. Month and day literals stay.

- [ ] **Step 9: Run the build from step 3 and confirm the test passes** and the
      model's uniqueness test still passes.

- [ ] **Step 10: Commit** the three files:
      `feat(dbt): read both window years in the FRESH student scaffold`.

### Task 2: Warn when a window-year record sits only in a newer file

**Files:**

- Create:
  `<wt>/src/dbt/kipptaf/tests/test_int_finalsite__status_report_unpivot_window_year_newer_file.sql`
- Modify: `<wt>/src/dbt/kipptaf/tests/properties.yml`

**Interfaces:**

- Consumes: the file rule from Task 1 (a year reads from its home file when that
  partition has rows, else from the recruitment year's file).
- Produces: nothing later tasks read.

- [ ] **Step 1: Write the test.** It returns each `finalsite_enrollment_id` and
      `enrollment_academic_year` in the window whose every `file_year` is
      greater than the `source_file_year` its year reads from. Recompute
      `source_file_year` with the same expression as Task 1, step 4. Records
      that sit only in an older partition must not be returned.

- [ ] **Step 2: Register it** with `severity: warn`, and run it:
      `uv run dbt test --select test_int_finalsite__status_report_unpivot_window_year_newer_file --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state target/prod`.
      Expected: PASS with zero rows today. Prove it can fail: temporarily
      compare against `source_file_year - 1`, confirm it returns rows, revert.

- [ ] **Step 3: Commit:**
      `test(dbt): warn on window-year Finalsite records only in a newer file`.

### Task 3: Emit the enrollment scaffold for both years

**Files:**

- Modify:
  `<wt>/src/dbt/kipptaf/models/extracts/tableau/intermediate/int_tableau__fresh_enrollment_scaffold.sql`
- Create:
  `<wt>/src/dbt/kipptaf/tests/test_int_tableau__fresh_enrollment_scaffold_window_years.sql`
- Modify: `<wt>/src/dbt/kipptaf/tests/properties.yml`

**Interfaces:**

- Consumes: nothing from earlier tasks.
- Produces: `int_tableau__fresh_enrollment_scaffold` at the same grain
  `(enrollment_academic_year, region, schoolid, grade_level)`, with every SIS
  spine row present once per window year. `int_tableau__fresh_goals_scaffold`
  follows through its existing join and needs no edit.

- [ ] **Step 1: Write the failing test,** the same shape as Task 1, step 2, over
      this model. Register with `severity: error`. Build the model and confirm
      it fails on the missing 2027 row.

- [ ] **Step 2: Fan the SIS spine across the window.** In `school_directory`,
      both branches take `enrollment_academic_year` from a cross join to the
      two-element array of window years in place of the var literal.

- [ ] **Step 3: Make `finalsite_new` per year.** It selects
      `u.enrollment_academic_year`, keeps rows in the window, and anti-joins
      `existing_keys` on
      `(enrollment_academic_year, region, schoolid,     grade_level)`; add the
      year to `existing_keys`. The gate becomes
      `u.enrollment_academic_year != {{ var("current_academic_year") }}`.

- [ ] **Step 4: Build and confirm** the new test and both uniqueness tests pass:
      `uv run dbt build --select int_tableau__fresh_enrollment_scaffold int_tableau__fresh_goals_scaffold test_int_tableau__fresh_enrollment_scaffold_window_years --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state target/prod`

- [ ] **Step 5: Commit:**
      `feat(dbt): emit the FRESH enrollment scaffold for both window years`.

### Task 4: Reporting models

**Files:**

- Modify:
  `<wt>/src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__fresh_dashboard_progress_to_goals.sql`
- Modify:
  `<wt>/src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__fresh_dashboard_aggregated.sql`
- Modify:
  `<wt>/src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__fresh_dashboard_qc.sql`
- Create:
  `<wt>/src/dbt/kipptaf/tests/test_rpt_tableau__fresh_dashboard_years.sql`
- Modify: `<wt>/src/dbt/kipptaf/tests/properties.yml`

**Interfaces:**

- Consumes: both scaffolds from Tasks 1 and 3.
- Produces: the three `rpt_` models with unchanged columns. Progress to Goals
  and Aggregated hold window years only; QC holds the recruitment year only.

- [ ] **Step 1: Write the failing test.** One singular test, three branches
      unioned, each returning rows that break the rule: Progress to Goals and
      Aggregated rows whose `academic_year` is outside the window; QC rows whose
      `enrollment_academic_year` is not the recruitment year. Register with
      `severity: error`. Build the three models unchanged and confirm the QC
      branch fails on 2027 rows.

- [ ] **Step 2: Progress to Goals.** Both goal CTEs filter
      `gp.enrollment_academic_year` to the window with `between`.

- [ ] **Step 3: QC.** Add
      `enrollment_academic_year = {{ var("finalsite_recruitment_year") }}` to
      the `roster` CTE's `where`.

- [ ] **Step 4: Aggregated.** Read lines 256-271. If the join to
      `conversion_grouping_numerator` lacks
      `f.enrollment_academic_year = c.enrollment_academic_year`, add it. No
      other change.

- [ ] **Step 5: Build and confirm** the new test and the three uniqueness tests
      pass:
      `uv run dbt build --select int_tableau__fresh_enrollment_scaffold+ int_tableau__finalsite_student_scaffold+ test_int_finalsite__status_order_matches_crosswalk_ranking --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state target/prod`

- [ ] **Step 6: Prove the bump compiles.** Run
      `uv run dbt compile --select int_tableau__fresh_enrollment_scaffold+ int_tableau__finalsite_student_scaffold+ --vars '{finalsite_recruitment_year: 2027}' --project-dir <wt>/src/dbt/kipptaf --target dev --defer --favor-state --state target/prod`.
      Expected: compiles; `rg -n "2026" <wt>/src/dbt/kipptaf/target/compiled`
      over the five models shows only `current_academic_year` uses.

- [ ] **Step 7: Commit:**
      `feat(dbt): report both window years on FRESH and keep QC current-year`.

### Task 5: Prove current-year numbers did not change

**Files:** none committed. Keep query output in the session scratchpad.

**Interfaces:**

- Consumes: the dev build from Task 4, step 5.
- Produces: a results table for the PR body.

- [ ] **Step 1: Confirm prod and dev read the same data.** Compare
      `last_modified_time` of the prod `int_tableau__finalsite_student_scaffold`
      table with the dev build time. If a Finalsite load landed between them, or
      the date differs (`days_in_grouped_status` uses today's date), rebuild dev
      after the next 04:00 prod build and compare the same day.

- [ ] **Step 2: Compare each `rpt_` model,** dev against prod, on 2026 rows
      (`academic_year` for two models, `enrollment_academic_year` for QC), with
      the BigQuery MCP. For each: `count(*)` on both sides, and
      `select to_json_string(t) from prod ... except distinct select     to_json_string(t) from dev ...`
      in both directions. Expected: equal counts and zero rows in both
      directions.

- [ ] **Step 3: If anything differs, stop and fix the model.** Do not record a
      difference as accepted.

- [ ] **Step 4: Next-year sanity counts** from the dev build, aggregated only:
      students by region and `latest_status` for 2027 in the student scaffold;
      Progress to Goals 2027 rows by `row_type`; and the number of 2027 records
      in `int_finalsite__status_report_unpivot` with a non-null
      `assigned_school` and `schoolid = 0`. The last number goes in the PR with
      a pointer to the owner's locations-sheet task.

### Task 6: Docs and descriptions

**Files:**

- Modify: `<wt>/docs/models/fresh-dashboard-data-model.md`
- Modify:
  `<wt>/.claude/skills/fresh-dashboard/references/recruitment-year-rollover.md`
- Modify: `<wt>/.claude/skills/fresh-dashboard/SKILL.md`
- Modify: the five models' properties files under
  `<wt>/src/dbt/kipptaf/models/extracts/tableau/` and `intermediate/properties/`
- Modify: `<wt>/src/dbt/kipptaf/tests/properties.yml`

**Interfaces:** consumes the behavior built in Tasks 1 to 4; produces nothing
code reads.

- [ ] **Step 1: Find every restatement.** Run
      `rg -n "recruitment year|finalsite_recruitment_year|15 March|one school year|one year at a time|file_year = enrollment_academic_year" <wt>/docs/models <wt>/.claude <wt>/src/dbt/kipptaf --glob '*.{md,yml}'`
      and work the list.

- [ ] **Step 2: Data model doc.** Update: the year section (two-year window, the
      file rule, and the new bump rule: when SRE confirms it no longer needs the
      ending year, never before the school year ends, expected around 1 July);
      _The three row types_ (the gate is per year); the Progress to Goals and QC
      view sections; _Known data model caveats_ (SIS columns are NULL for the
      next year); the rollover steps; and remove the open question that says
      multi-year reporting is unsupported, replacing it with what is supported.

- [ ] **Step 3: Rollover reference.** Rewrite _When_ to the new rule. Fix step
      0c (new grades arrive for the next year all year), step 0d (the crosswalk
      no longer selects the file; a stale key no longer empties the dashboard),
      step 0g (the year comes from the row), the "holds one school year" line
      (it holds two; the bump still drops the oldest), and the list of var
      sites.

- [ ] **Step 4: Skill and properties.** In `SKILL.md`, fix the year rule and the
      two symptom rows that depend on the old gate and the old crosswalk join.
      In the properties files, fix each description that says the model is
      scoped to one year. State behavior only; no dates, counts or history.

- [ ] **Step 5: Lint** from inside `<wt>`:
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
      over every file this plan changed. Fix findings other than formatting.

- [ ] **Step 6: Commit:** `docs(dbt): describe the FRESH two-year window`.

### Task 7: Open the dbt pull request

**Files:** none.

- [ ] **Step 1: Push** the branch and open the PR from
      `.github/pull_request_template.md` with `Closes #6506`. The summary's
      first line says: do not merge until the production workbook carries the
      year selector. Include the Task 5 comparison table and counts.

- [ ] **Step 2: Offer** to watch CI and to respond to `claude-review`, per the
      root CLAUDE.md. Do not merge.

### Task 8: Workbook change

**Files:** all under the session scratchpad; nothing is committed. The base is a
fresh download of workbook `0decd81d-f1c0-464a-bf2f-3546af11d47c`.

**Interfaces:**

- Consumes: data source fields `academic_year` (progress_to_goals and aggregated
  sources) and `enrollment_academic_year` (student scaffold source), both
  strings in the workbook.
- Produces: `edited.twbx`, with parameter `Enrollment Year` (string list:
  `Current year`, `Next year`; default `Current year`) and, in each of the three
  data sources, calculated fields `Enrollment Year Window` and
  `Selected Enrollment Year`.

- [ ] **Step 1: Pull fresh and baseline.** Follow the skill's step 1: download
      with the extract, record `updated_at` and the revision number, run both
      checkers on the untouched base, and render the four dashboards at 1400x900
      as the baseline images.

- [ ] **Step 2: Probe before building.** On one worksheet only, add the
      parameter and the two calculated fields, put `Selected Enrollment Year` in
      that sheet's title with a literal `PROBE` marker, publish to the
      non-production project the owner names (ask first; default
      `GPA-monitor-temp`) as `ZZ-REVIEW ...`, and render with the parameter set
      each way. Formulas:

```text
Enrollment Year Window:
IF INT([academic_year]) = {FIXED : MIN(INT([academic_year]))}
THEN "Current year" ELSE "Next year" END

Selected Enrollment Year:
STR({FIXED : MIN(INT([academic_year]))} + IIF([Parameters].[Enrollment Year] = "Next year", 1, 0))
+ "-" +
RIGHT(STR({FIXED : MIN(INT([academic_year]))} + IIF([Parameters].[Enrollment Year] = "Next year", 1, 0) + 1), 2)
```

      Expected: the title reads `PROBE 2026-27` and `PROBE 2027-28`. If the
      title renders blank or literal, stop and report; do not build on it.

- [ ] **Step 3: Write the assertions, then edit.** Assertions first, failing on
      the base: every worksheet on Progress to Goals, SRE Team and School Ops
      Team has a filter
      `Enrollment Year Window = [Parameters].[Enrollment     Year]`; every
      Landing Page worksheet on the aggregated or progress_to_goals source has
      `Enrollment Year Window = "Current year"`; the three `... - Title`
      worksheets carry `Selected Enrollment Year` and no window filter; no
      `2026` or `2026-27` literal remains in a title, text zone or filter
      member; the parameter control zone exists on the three dashboards. Then
      make the edits, anchoring each substitution and asserting one match. The
      two Progress to Goals text zones read "the selected enrollment year".
      Leave `<devicelayouts>` untouched and say so.

- [ ] **Step 4: Check and repack** per the skill: `check_twb.py --ref base`,
      `check_geometry.py --baseline base` once for each of the three edited
      dashboards, then `repack.py` with the base `.twbx` as donor.

- [ ] **Step 5: Publish the review copy and render.** For each of the three
      tabs, with `Enrollment Year` = `Current year`: every number matches the
      baseline image. With `Next year`: the header names 2027-28, tables are
      empty, nothing shows `####`, a literal token, or overlap. The Landing Page
      matches its baseline under both values.

- [ ] **Step 6: Show two years on the review copy.** Point the review copy's
      three data sources at the dev build from Task 4 and refresh its extracts,
      then render both parameter values on the three tabs and compare the
      next-year counts with Task 5, step 4. If the repoint cannot be made to
      work in two attempts, stop and report: the spec's fallback (production
      workbook and dbt merge before the review) is the owner's call.

- [ ] **Step 7: Hand over.** Report what was verified, what was inferred, the
      regions looked at, and what needs a person: the owner opening the `.twbx`
      in Tableau Desktop, and the roster click-through on School Ops Team and
      Progress to Goals under each year. Delete the throwaway test file.

### Task 9: Release

Every step here waits on a person. Stop after Task 8 and resume when the owner
says the stakeholder review is done.

- [ ] **Step 1: Production workbook.** Only after the owner names production as
      the target in a typed message and answers yes to the skill's "Are you
      sure?" question. Record the prior revision number. Tell the owner to open
      the production workbook and check it.

- [ ] **Step 2: dbt merge.** The owner merges the PR. After prod builds and the
      04:00 and 05:00 refreshes, render the three tabs in production under both
      parameter values and compare the next-year counts with a prod query.

- [ ] **Step 3: Close out.** Comment the result on #6506, and tell the owner
      which Asana follow-ups under the 2026-10-27 meeting task are now done.
