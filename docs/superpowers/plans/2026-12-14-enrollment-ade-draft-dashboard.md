# Enrollment & ADE draft dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Finance reviews a working Enrollment & ADE draft, grafted onto a
review copy of the Ops Dashboard, on Wednesday 12/16/2026, with projected ADE
after attrition beside the projection before it.

**Architecture:** One self-mergeable dbt PR adds 3 Tableau views
(`rpt_tableau__enrollment_attrition`, `rpt_tableau__miami_fte_surveys`, and a
reworked `rpt_tableau__enrollment_targets` over a new test-targets sheet) and a
July fix to `rpt_tableau__enrollment_ade_daily`. Anthony builds a Desktop
skeleton on a downloaded Ops Dashboard and publishes it to the review project;
Claude builds the pages with the `tableau-workbook-xml` loop; Anthony does the
final Desktop open, refresh, and publish.

**Tech Stack:** dbt (BigQuery, kipptaf project), Google Sheets externals,
Tableau Cloud via tableauserverclient (`docs/tableau-xml/scripts/`).

**Spec:**
[`docs/superpowers/specs/2026-12-14-enrollment-ade-draft-dashboard-design.md`](../specs/2026-12-14-enrollment-ade-draft-dashboard-design.md).
Read it with this plan; section numbers below (§1–§8) are the spec's.

## Global Constraints

- dbt files sit only under `src/dbt/kipptaf/models/extracts/` and
  `src/dbt/kipptaf/models/google/sheets/`.
- Do not change `rpt_tableau__ops_dashboard`, `int_finance__enrollment_targets`,
  or the finance targets sheet (`1yCW2pmQYwLQuTel72QWCyq83qlyQEemYbONLPAIvy7c`).
- Nothing publishes to the Production project. Review copies go to
  `GPA-monitor-temp`, id `c74d8e08-b856-4430-a759-ebacb061e376`, named
  `ZZ-REVIEW Ops Dashboard 2026-12-14` for every publish (one fixed name, so
  each publish overwrites the same review workbook).
- All tests on the views and new `int_` models run at `error` (the `extracts`
  folder already defaults to `error`; staging tests set severity explicitly).
- July is never a school month, in both the ADE and attrition views.
- Trend window: academic year `current - 4` through current. Attrition rate
  history: `current - 7` onward.
- The attrition view holds aggregates only; no student-level column.
- Funded FTE is summed, never averaged.
- PR body says `Refs #6003`, never `Closes`.
- Every shared write (`--target staging`, sheet edits, sheet sharing, named
  ranges, publishes) waits for Anthony's yes in the turn before it.
- Commands run from the worktree root,
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-enrollment-ade-workbook`.
  `DEV` below means
  `--project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`.

## Review Focus

1. A region whose schools keep different calendars: a month-end headcount uses
   each school's own last school day, a month counts as complete only after the
   latest of them, and a school that opens mid-year joins the rate from its
   second school month. Test: Task 4, `..._staggered_schools`.
2. An academic year both targets sheets cover: the lookup sheet's rows win, and
   a key duplicated on the lookup sheet drops out instead of doubling. Test:
   Task 2, `unit_int_tableau__enrollment_targets_lookup_years`.
3. A Miami as-of date after the Survey 3 week: the Survey 3 projection goes
   blank instead of reading as the current headcount. Test: Task 4,
   `..._proration_and_survey_3`, row D=2021-12-06.
4. A survey year with no window on the reporting terms sheet: the student's FTE
   still counts, with no school or grade. Test: Task 3, student `FL-C`.
5. A region-year missing from the ADE rules sheet: rows still appear, with no
   credit cutoff. Test: Task 4, `..._january_switch` (Newark has no rules row).

## Schedule

- Monday night: Tasks 1–4 (Claude) and Task 6 steps 1–3 (Anthony) in parallel.
- Tuesday morning: Task 5; Anthony merges.
- Tuesday: Tasks 6 steps 4–5, 7–10, then 11 once the merge has built in prod.
- Wednesday morning: Task 12.

---

## Task 1: July fix and days-left share on the ADE view

**Files:**

- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_ade_daily.sql`
- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/properties/rpt_tableau__enrollment_ade_daily.yml`

**Interfaces:**

- Produces: column `school_days_left_share` (float64) =
  `(n_school_days_in_year - school_day_number) / n_school_days_in_year`, the
  share of the school's year left after the row's date. Tableau's "students
  needed" (Task 7) divides by it. The spec needs this value and the view did not
  expose it.

- [ ] **Step 1: Confirm the branch is current.** `git status -sb` shows nothing
      ahead of or behind the remote branch; the merge of `origin/main`
      (a0cfd7bc46) went up with the plan commit.

- [ ] **Step 2: Write the failing unit test**
      `unit_rpt_tableau__enrollment_ade_daily_july_excluded` in the properties
      yml. `current_academic_year: 2026`. Every input as `format: sql`, shaped
      like the existing `..._ade_math` test. One Newark school, `loc-nwk`; one
      stint `stint-a`, grade 5, AY2025, enrolled every day. Calendar and
      `dim_dates` (with `extract(month from d) as month_number`): 2025-07-15,
      2025-09-08, 2025-09-09, all in session, academic year 2025. The fact has
      `membership_value 1.0` on all 3 days. `int_finance__ade_rules`:
      Newark 2025.

  ```yaml
  expect:
    rows:
      - date_key: 2025-09-08
        membership_days_to_date: 1.0
        projected_ade: 1.0
        school_days_left_share: 0.5
      - date_key: 2025-09-09
        membership_days_to_date: 2.0
        projected_ade: 1.0
        school_days_left_share: 0.0
  ```

  Add `extract(month from d) as month_number` to the `dim_dates` fixture of both
  existing unit tests.

- [ ] **Step 3: Run it and confirm it fails.**
      `uv run dbt test --select "rpt_tableau__enrollment_ade_daily,test_type:unit" DEV 2>&1 | tail -n 30`.
      Expected: the new test fails (a July row and `school_days_left_share` not
      found); the 2 existing tests pass.

- [ ] **Step 4: Implement.** In `school_days`, add `and dd.month_number != 7` to
      the `dim_dates` join `on`, with the comment
      `-- July is never a school month; past calendars count summer days`. Add
      `school_days_left_share` to the final select (it needs `school_day_number`
      and `n_school_days_in_year`, which `group_days` already carries). Add the
      column to the yml with a description.

- [ ] **Step 5: Run the unit tests and a dev build.** Unit tests as in step 3:
      all 3 pass. Then
      `uv run dbt build --select rpt_tableau__enrollment_ade_daily DEV 2>&1 | tail -n 30`:
      PASS, grain test included.

- [ ] **Step 6: Lint and commit.**
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <both files> </dev/null`,
      fix findings, then
      `git add -u && git commit -m "fix(dbt): drop July school days from the ADE view"`.

## Task 2: Test targets from the lookup sheet

**Files:**

- Modify: `src/dbt/kipptaf/models/google/sheets/sources-external.yml`
- Create:
  `src/dbt/kipptaf/models/google/sheets/staging/stg_google_sheets__finance__enrollment_targets_lookup.sql`
- Create:
  `src/dbt/kipptaf/models/google/sheets/staging/properties/stg_google_sheets__finance__enrollment_targets_lookup.yml`
- Create:
  `src/dbt/kipptaf/models/extracts/tableau/intermediate/int_tableau__enrollment_targets.sql`
- Create:
  `src/dbt/kipptaf/models/extracts/tableau/intermediate/properties/int_tableau__enrollment_targets.yml`
- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_targets.sql`
  and its properties yml

**Interfaces:**

- Produces: `rpt_tableau__enrollment_targets` with `is_self_contained` read from
  the sheet; grain academic_year × location_key × grade_level ×
  is_self_contained. Columns unchanged otherwise (`location_key`,
  `academic_year`, `grade_level`, `target_enrollment`, `target_ade`,
  `school_name`, `region_name`, `is_self_contained`).

- [ ] **Step 1: Sheet access (ask first).** Read the permissions on the finance
      targets sheet (`get_file_permissions`) to find the BigQuery and Dagster
      service account. Ask Anthony, in a paragraph of its own: share the lookup
      sheet `1-gPNVOq-_Jur2wKN2OdajKkrqaGoszKfii2KlcR9FJQ` with that account as
      viewer, and add the named range `src_finance__enrollment_targets_lookup`
      over `'Enrollment Targets'!A:O`. Do both only after his yes, then read
      back the permission and the named range.

- [ ] **Step 2: Source entry.** Add
      `src_google_sheets__finance__enrollment_targets_lookup` beside
      `src_google_sheets__finance__enrollment_targets`: the lookup sheet's uri,
      `sheet_range: src_finance__enrollment_targets_lookup`,
      `skip_leading_rows: 1`, asset key
      `[kipptaf, google, sheets, finance, enrollment_targets_lookup]`, and
      source-level `columns:` in sheet order A–O: `fiscal_year` int64, `region`
      string, `schoolid` int64, `school_name` string, `grade_level` int64,
      `target_enrollment` int64, `adjustment` int64, `attrition_factor` float64,
      `financial_model_enrollment` float64, `grade_band_ratio` float64,
      `at_risk_and_lep_ratio` float64, `at_risk_only_ratio` float64,
      `lep_only_ratio` float64, `sped_ratio` float64, `self_contained` bool.
      Stage it into your dev schema:
      `uv run dbt run-operation stage_external_sources --args "select: google_sheets.src_google_sheets__finance__enrollment_targets_lookup" --project-dir src/dbt/kipptaf --target dev`.
      If the read fails on Drive permission, stop and report; do not work around
      it.

- [ ] **Step 3: Staging model.** `select * except (self_contained)`, then
      `self_contained as is_self_contained` and
      `fiscal_year - 1 as academic_year`, `where fiscal_year is not null`.
      Properties: every column with `data_type` and description; model-level
      `dbt_utils.unique_combination_of_columns` on fiscal_year, schoolid,
      grade_level, is_self_contained at `severity: warn` (description: the
      lookup sheet repeats a school, grade, and self-contained key; fix the row
      on the sheet); `relationships` on `schoolid` to
      `ref('int_students__schools')` field `school_number`, `severity: warn`.

- [ ] **Step 4: Write the failing int unit test**
      `unit_int_tableau__enrollment_targets_lookup_years`, all inputs
      `format: sql`:
  - `int_finance__enrollment_targets`: (AY2025, `loc-a`, grade 5,
    target_enrollment 50, financial_model_enrollment 50.0) and (AY2026, `loc-a`,
    grade 5, 52, 52.0).
  - `stg_google_sheets__finance__enrollment_targets_lookup`: school 100 AY2026
    grade 5 `false` 48 / 48.0; school 100 AY2026 grade 5 `true` 4 / 4.0; school
    100 AY2026 grade 6 `false` 30 / 30.0 twice (the duplicated key).
  - `int_students__schools`: school_number 100 → `loc-a`, `kippnewark`.

  ```yaml
  expect:
    rows:
      - {
          academic_year: 2025,
          location_key: loc-a,
          grade_level: 5,
          is_self_contained: false,
          financial_model_enrollment: 50.0,
        }
      - {
          academic_year: 2026,
          location_key: loc-a,
          grade_level: 5,
          is_self_contained: false,
          financial_model_enrollment: 48.0,
        }
      - {
          academic_year: 2026,
          location_key: loc-a,
          grade_level: 5,
          is_self_contained: true,
          financial_model_enrollment: 4.0,
        }
  ```

  Write the rows in block style in the file (yamllint).

- [ ] **Step 5: Run it and confirm it fails** (model missing).
      `uv run dbt test --select "int_tableau__enrollment_targets,test_type:unit" DEV 2>&1 | tail -n 30`.

- [ ] **Step 6: Implement `int_tableau__enrollment_targets`.** Columns:
      academic_year, location_key, grade_level, is_self_contained,
      target_enrollment, financial_model_enrollment. CTEs: lookup keys counted
      per (academic_year, schoolid, grade_level, is_self_contained); lookup rows
      kept only where that count is 1 (comment: a duplicated key on the
      hand-kept sheet drops out; the staging test warns); joined to
      `int_students__schools` on `schoolid = school_number` as
      `int_finance__enrollment_targets` does (comment: drops lookup rows with an
      unknown school id; the staging test warns); lookup years (academic_year
      with `count(*)`); finance rows for years the lookup does not cover, by
      left join and `where ... is null`, with `false as is_self_contained`.
      `union all` with the same column order (S17). Properties: description per
      column; model-level `unique_combination_of_columns` on the 4 grain columns
      (folder default `error`).

- [ ] **Step 7: Rework the targets view.** Read
      `int_tableau__enrollment_targets`, take `is_self_contained` from it,
      delete the `TODO(#6003)` line, and add `is_self_contained` to the grain
      test.

- [ ] **Step 8: Test and build.**
      `uv run dbt build --select stg_google_sheets__finance__enrollment_targets_lookup+ DEV 2>&1 | tail -n 30`.
      Expected: unit test PASS, grain tests PASS, staging warns 0.

- [ ] **Step 9: Lint and commit.** `git add -u` plus the new files by path;
      `git commit -m "feat(dbt): read test enrollment targets from the lookup sheet"`.

## Task 3: Miami survey counts

**Files:**

- Create:
  `src/dbt/kipptaf/models/extracts/tableau/intermediate/int_tableau__miami_fte_surveys_unpivot.sql`
  and `properties/int_tableau__miami_fte_surveys_unpivot.yml`
- Create:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__miami_fte_surveys.sql`
  and `properties/rpt_tableau__miami_fte_surveys.yml`

**Interfaces:**

- Produces: `int_tableau__miami_fte_surveys_unpivot`, 1 row per student_id ×
  academic_year × survey_number (2, 3): student_id, student_number,
  academic_year, survey_number, fte_capped, location_key, grade_level,
  `_dbt_source_project`.
- Produces: `rpt_tableau__miami_fte_surveys`, 1 row per academic_year ×
  survey_number × location_key × grade_level: `miami_fte_survey_key`,
  academic_year, survey_number, location_key, school_name, grade_level,
  n_students, fte_capped_total.

- [ ] **Step 1: Survey weeks on the reporting terms sheet (ask first).** Read
      the FTE rows on the reporting terms sheet
      (`1azcq9FsGDjYpvK7VBIHtGOsY8Yd-E5hFrxWuk5hFLH0`, range
      `src_reporting__terms`) with `get_values`, and list the academic years on
      the FTE file (row counts by `academic_year` on the prod
      `int_fldoe__fte_pivot`). Find each missing year's Survey 2 and Survey 3
      weeks, plus 2026-27's, on the Florida Department of Education's published
      survey calendar, citing each source. Show Anthony the proposed rows,
      copying every other column from the existing 2023-24 FTE rows, and write
      them only after his yes.

- [ ] **Step 2: Write the failing unit test**
      `unit_int_tableau__miami_fte_surveys_unpivot_survey_school`, inputs
      `format: sql`:
  - `int_fldoe__fte_pivot` (`_dbt_source_project` `kippmiami`): FL-A AY2025 0.5
    / 0.5; FL-B AY2025 0.5 / null; FL-C AY2024 0.5 / 0.5; FL-D AY2025 0.5 /
    null.
  - `stg_google_sheets__reporting__terms`: type FTE, name FTE2, AY2025,
    2025-10-06 to 2025-10-10; FTE3, AY2025, 2026-02-09 to 2026-02-13. No AY2024
    rows.
  - `int_students__student_enrollments` (`kippmiami`, AY2025 unless noted): FL-A
    school 1001 2025-08-11 to 2025-12-19 grade 3, and school 1002 2026-01-05 to
    2026-06-04 grade 3; FL-B 1001 2025-08-11 to 2026-06-04 grade 7; FL-C 1001
    AY2024 2024-08-12 to 2025-06-04 grade 2; FL-D 1001 2025-08-11 to 2025-10-08
    grade 4.
  - `int_students__schools`: 1001 → `loc-m1`, 1002 → `loc-m2`, both `kippmiami`.

  Expected rows (student_id, academic_year, survey_number, location_key,
  grade_level, fte_capped): FL-A 2025 2 loc-m1 3 0.5; FL-A 2025 3 loc-m2 3 0.5;
  FL-B 2025 2 loc-m1 7 0.5; FL-C 2024 2 null null 0.5; FL-C 2024 3 null null
  0.5; FL-D 2025 2 loc-m1 4 0.5. FL-A is the campus change; FL-C is Review Focus
  4; FL-D left during the window, so the stint active on its start date stands
  in.

- [ ] **Step 3: Run it and confirm it fails.**

- [ ] **Step 4: Implement the int.** Survey rows: `union all` of survey 2 and
      survey 3 from `int_fldoe__fte_pivot`, skipping null FTE. Windows: FTE2 and
      FTE3 rows of `stg_google_sheets__reporting__terms`, as a named
      `survey_number` column so the filter stays a plain comparison (S10).
      School and grade: 2 left joins to `int_students__student_enrollments` on
      `state_studentnumber = student_id`, academic_year, `_dbt_source_project`,
      and the window's `end_date` (first join) or `start_date` (second) between
      `entrydate` and `last_enrolled_date`; `coalesce` end before start. No row
      pick. Location from `int_students__schools` on `schoolid = school_number`
      and `_dbt_source_project`. Properties: grain
      `unique_combination_of_columns` on student_id, academic_year,
      survey_number; `config.meta.contains_pii: true` on student_id,
      student_number, fte_capped, grade_level (tiers 1–3).

- [ ] **Step 5: Implement the rpt.** Group by academic_year, survey_number,
      location_key, grade_level; `count(*) as n_students`,
      `sum(fte_capped) as fte_capped_total`; school name from `dim_locations`;
      key from `generate_surrogate_key` over the 4 grain columns; `unique` on
      the key. The yml description says to sum FTE across surveys for the funded
      figure, never average it.

- [ ] **Step 6: Test and build.**
      `uv run dbt build --select int_tableau__miami_fte_surveys_unpivot+ DEV 2>&1 | tail -n 30`:
      all PASS.

- [ ] **Step 7: Lint and commit.**
      `git commit -m "feat(dbt): add Miami survey counts by school and grade"`.

## Task 4: Attrition view

**Files:**

- Create:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_attrition.sql`
- Create:
  `src/dbt/kipptaf/models/extracts/tableau/properties/rpt_tableau__enrollment_attrition.yml`

**Interfaces:**

- Consumes: `dim_school_calendars`, `dim_dates`, `dim_locations`, `dim_regions`,
  `fct_student_attendance_enrollment_daily`, `int_finance__ade_rules`
  (`full_year_credit_date`), `dim_terms` (`type = 'FTE'`, `term_name = 'FTE3'`,
  `end_date`).
- Produces: 1 row per region × as-of date × school month of that academic year.
  Columns and types: `enrollment_attrition_key` string (surrogate of
  region_name, as_of_date, month_start_date), `academic_year` int64,
  `as_of_date` date, `region_name` string, `month_start_date` date,
  `month_end_school_date` date, `is_month_complete` bool, `month_end_headcount`
  int64, `prior_month_end_headcount` int64, `net_change` int64,
  `net_change_rate` float64, `three_year_average_rate` float64, `rate_used`
  float64, `headcount_on_as_of_date` int64, `expected_change` float64,
  `ade_weight` float64, `expected_ade_change` float64,
  `expected_change_to_survey_3` float64, `projected_enrollment_survey_3`
  float64, `projected_enrollment_year_end` float64. Tableau relates this view to
  the ADE view on `region_name` and `as_of_date` = `date_key`.

### How the method maps to the SQL

The spec (§1) fixes the method; these are the choices it leaves open:

- `school_days`: `dim_school_calendars` × `dim_dates` (in session,
  `month_number != 7`, academic year ≥ `current - 7`) × locations and regions.
  Per school year: `school_day_number`, `n_school_days_in_year`,
  `next_school_date` (lead within the school year; `'9999-12-31'` on the last
  day); `month_start_date`.
- Daily headcount per school: `countif(is_enrolled)` on the fact, grouped by
  location and date, school days only.
- As-of dates for a region: every date ≤ today in the trend window that is a
  school day at any of its schools.
- School months: first and last `school_day_number`, `n_school_days_in_month`,
  `last_school_date`, and whether the calendar month before is a school month of
  the same school year. Month-end headcount is the headcount on
  `last_school_date`.
- Region month changes: sum over schools that have school days in both the month
  and the month before; null when no school qualifies (each year's first school
  month). `month_end_school_date` is the latest `last_school_date` of the
  region's schools; `is_month_complete` = that date ≤ as-of date. Actual columns
  show only for complete months.
- Rate series: each region's own series, plus a pooled series over the ADE
  regions (net changes summed ÷ prior headcounts summed). A `rate_series` column
  sends Paterson to the pooled series (comment: Paterson's own history is too
  short; finance's method pools New Jersey). Miami is the one region not funded
  by ADE (comment): a named `is_funded_by_ade` column, not a repeated literal.
- `three_year_average_rate`: `avg` of the series' rate for that calendar month
  over academic years −1 to −3 (`avg` skips years without a rate).
- Last-3 rate: per series × as-of date, the complete months with a rate, ranked
  newest first, averaged over ranks ≤ 3. `rate_used` is a `case`: complete month
  → null; as-of date before January 1 of the school year (a named column) →
  `three_year_average_rate`; otherwise the last-3 rate. No fallback when the
  last-3 rate is null.
- Per school × as-of date: the school's latest school day ≤ D
  (`date_key <= D and next_school_date > D`), its `school_day_number`, and
  headcount. A school with no school day yet drops out (its headcount is 0).
- Per school year, cutoff positions as counts: days through
  `full_year_credit_date` (all days when null) and days through the FTE3
  `end_date`.
- Per school × D × month on or after D's month, plain arithmetic, no day-level
  expansion: `lo = greatest(first_day_number, d_day_number + 1)`,
  `hi = least(last_day_number, cutoff_position)`,
  `n_counted = greatest(hi - lo + 1, 0)`, share
  `n_counted / n_school_days_in_month`, middle `lo + div(n_counted + 1, 2) - 1`,
  weight `(n_school_days_in_year - middle) / n_school_days_in_year`, and weight
  0 when `n_counted = 0`. Keep each step its own column (S8). Compute the share
  once with the credit cutoff and once with the Survey 3 cutoff.
- Region × D × month: `expected_change = rate_used × Σ(headcount × share)`;
  `expected_ade_change = rate_used × Σ(headcount × share × weight)`, ADE regions
  only; `ade_weight` = the second sum ÷ the first (`safe_divide`), ADE regions
  only; `expected_change_to_survey_3` with the Survey 3 share, Miami only.
- Miami projections (window sums over region and as-of date, repeated on each
  month row; the yml says to take MIN in Tableau): year end =
  `headcount_on_as_of_date + coalesce(sum(expected_change), 0)`; Survey 3 = the
  same with `expected_change_to_survey_3`, null when D is after the FTE3
  `end_date` or the year has no FTE3 row.

### Steps

- [ ] **Step 1: Write the 5 failing unit tests.** All use
      `current_academic_year: 2025`, so as-of dates are AY2021 onward and
      AY2018–2020 are rate history only. Mock every ref; an unused input is an
      empty `select ... where false`. Build fact rows from
      `(location, date, headcount)` structs with
      `cross join unnest(generate_array(1, n))`, all `is_enrolled` and
      `is_in_session_day`. `dim_dates` carries `month_number`.

  **`unit_rpt_tableau__enrollment_attrition_january_switch`** (spec: January
  switch, July and first-month rule; Review Focus 5). Newark, 1 school, no ADE
  rules rows. Headcounts: AY2018 2018-12-14 64, 2019-01-15 32, 2019-02-15 32;
  AY2019 2019-12-16, 2020-01-15, 2020-02-14 at 64; AY2020 2020-12-15 64,
  2021-01-15 48, 2021-02-15 48; AY2021 2021-07-15 16 (July, ignored), 2021-12-15
  64, 2022-01-15 56, 2022-02-15 56. Assert as_of_date, month_start_date,
  net_change_rate, rate_used, expected_change (9 rows):

  | as_of      | month   | net_change_rate | rate_used | expected_change |
  | ---------- | ------- | --------------- | --------- | --------------- |
  | 2021-12-15 | 2021-12 | null            | null      | null            |
  | 2021-12-15 | 2022-01 | null            | -0.25     | -16.0           |
  | 2021-12-15 | 2022-02 | null            | 0.0       | 0.0             |
  | 2022-01-15 | 2021-12 | null            | null      | null            |
  | 2022-01-15 | 2022-01 | -0.125          | null      | null            |
  | 2022-01-15 | 2022-02 | null            | -0.125    | -7.0            |
  | 2022-02-15 | 2021-12 | null            | null      | null            |
  | 2022-02-15 | 2022-01 | -0.125          | null      | null            |
  | 2022-02-15 | 2022-02 | 0.0             | null      | null            |

  **`unit_rpt_tableau__enrollment_attrition_pooled_paterson`**. AY2018–2020,
  each year: Newark 12-15 128 and 01-15 64; Camden 64 and 64; Paterson 64
  and 64. AY2021 Paterson only: 2021-12-15 64, 2022-01-14 64. Assert as_of_date,
  month_start_date, net_change_rate, three_year_average_rate, rate_used,
  expected_change (4 rows):

  | as_of      | month   | net_change_rate | 3yr avg | rate_used | expected_change |
  | ---------- | ------- | --------------- | ------- | --------- | --------------- |
  | 2021-12-15 | 2021-12 | null            | null    | null      | null            |
  | 2021-12-15 | 2022-01 | null            | -0.25   | -0.25     | -16.0           |
  | 2022-01-14 | 2021-12 | null            | null    | null      | null            |
  | 2022-01-14 | 2022-01 | 0.0             | -0.25   | null      | null            |

  **`unit_rpt_tableau__enrollment_attrition_camden_credit_cutoff`**. Camden, ADE
  rules AY2021 `full_year_credit_date` 2022-05-17. Headcounts 2022-03-15 64,
  2022-04-15 48, 2022-05-15 48, 2022-05-20 48; no history. Assert as_of_date,
  month_start_date, rate_used, expected_change, expected_ade_change (12 rows):
  every row null except as-of 2022-04-15 May (-0.25, -6.0, -1.5) and as-of
  2022-05-15 May (-0.25, 0.0, 0.0).

  **`unit_rpt_tableau__enrollment_attrition_proration_and_survey_3`** (spec:
  current-month proration; Review Focus 3). Newark and Miami, one school each,
  identical data. AY2018–2020: 11-15 64, 12-15 48 each year (December average
  -0.25). AY2021: 2021-12-01, 12-02, 12-03, 12-06 at 64. `dim_terms`: FTE3
  AY2021, 2021-11-29 to 2021-12-03 (December, so the 3-year rate applies; the
  real Survey 3 is in February). Assert region_name, as_of_date,
  expected_change, expected_ade_change, expected_change_to_survey_3,
  projected_enrollment_survey_3, projected_enrollment_year_end (8 rows):

  | region | as_of      | exp   | exp ADE | exp to S3 | proj S3 | proj year end |
  | ------ | ---------- | ----- | ------- | --------- | ------- | ------------- |
  | Newark | 2021-12-01 | -12.0 | -3.0    | null      | null    | null          |
  | Newark | 2021-12-02 | -8.0  | -2.0    | null      | null    | null          |
  | Newark | 2021-12-03 | -4.0  | 0.0     | null      | null    | null          |
  | Newark | 2021-12-06 | null  | null    | null      | null    | null          |
  | Miami  | 2021-12-01 | -12.0 | null    | -8.0      | 56.0    | 52.0          |
  | Miami  | 2021-12-02 | -8.0  | null    | -4.0      | 60.0    | 56.0          |
  | Miami  | 2021-12-03 | -4.0  | null    | 0.0       | 64.0    | 60.0          |
  | Miami  | 2021-12-06 | null  | null    | null      | null    | 64.0          |

  **`unit_rpt_tableau__enrollment_attrition_staggered_schools`** (Review Focus
  1). Newark, school A: 2021-11-15 40, 2021-12-15 40, 2021-12-17 40. School B
  opens in December: 2021-12-15 24, 2021-12-16 24. Assert as_of_date,
  month_start_date, is_month_complete, month_end_headcount,
  prior_month_end_headcount, net_change_rate, headcount_on_as_of_date (8 rows).
  November is complete with null headcounts and rate on every as-of date.
  December is incomplete (nulls) through 2021-12-16 and complete on 2021-12-17
  with 40, 40, 0.0. headcount_on_as_of_date: 40 on 2021-11-15, 64 on every
  December date.

- [ ] **Step 2: Run them and confirm they fail** (model missing).
      `uv run dbt test --select "rpt_tableau__enrollment_attrition,test_type:unit" DEV 2>&1 | tail -n 30`.

- [ ] **Step 3: Implement the view** per _How the method maps to the SQL_.
      Properties: model description (method in plain words, a pointer to the
      spec section, and that past as-of dates are rebuilt from today's records);
      a description on every column; `unique` on `enrollment_attrition_key`; no
      PII tags.

- [ ] **Step 4: Run the unit tests, then build.** Unit tests: 5 PASS.
      `uv run dbt build --select rpt_tableau__enrollment_attrition DEV 2>&1 | tail -n 30`:
      PASS.

- [ ] **Step 5: Lint and commit.**
      `git commit -m "feat(dbt): add the enrollment attrition view"`.

## Task 5: Acceptance checks and the dbt PR

**Files:** none new; results go in the PR body.

- [ ] **Step 1: Run the spec's acceptance checks (§8) against the dev builds.**
      Find the dev schema with the `INFORMATION_SCHEMA.SCHEMATA` query in
      `dbt-local-dev`. Each check is one query; record the numbers.
  1. Month-end headcount: for Newark October 2025 and Miami March 2025,
     `month_end_headcount` equals the count of distinct enrolled students on
     each school's last school day, from the fact.
  2. Back-test: for Newark and Camden, 2023-24 to 2025-26, as of the first
     school day on or after November 1, January 1, and March 1, projected ADE
     after attrition (region sum of `projected_ade` + sum of
     `expected_ade_change` at that date) against the year's final ADE. Average
     misses near 10, 10, and 5 ADE; explain any larger gap.
  3. Miami: `rpt_tableau__miami_fte_surveys` students and FTE by year and survey
     equal the non-null counts and sums on `int_fldoe__fte_pivot`.
  4. Targets: `target_ade` summed by region for 2026-27 equals the lookup
     sheet's Financial Model Enrollment totals (`get_values`).
  5. July fix: current-year rows of the dev ADE view equal prod's; past-year
     differences appear only at schools with July days in their calendars.

  Also record the bytes the attrition view reads (BigQuery dry run of
  `select * from` the dev view).

- [ ] **Step 2: Lint every changed file** with `trunk check --force --no-fix`,
      fix findings, and run `uv run python scripts/check_dbt_standard.py --diff`
      (or the `dbt-layer-check` invocation in `.trunk/trunk.yaml`); expect A2
      notes for the 2 views that read new domain `int_` models.

- [ ] **Step 3: Ask about A2.** New A2 edges: `rpt_tableau__miami_fte_surveys`
      reads `int_tableau__miami_fte_surveys_unpivot`;
      `rpt_tableau__enrollment_targets` reads `int_tableau__enrollment_targets`;
      `rpt_tableau__enrollment_attrition` reads `int_finance__ade_rules`. Ask
      Anthony with `AskUserQuestion` whether to file one mart-gap issue covering
      them (the rule requires a linked issue). File only on his yes.

- [ ] **Step 4: Stage the new sheet source for CI (ask first).** In its own Bash
      call, after Anthony's yes in the turn before:
      `uv run dbt run-operation stage_external_sources --args "select: google_sheets.src_google_sheets__finance__enrollment_targets_lookup" --project-dir src/dbt/kipptaf --target staging`.

- [ ] **Step 5: Push and open the PR.** Body from
      `.github/pull_request_template.md`: `Refs #6003`, the acceptance numbers
      (aggregates only), the A2 issue link, and the note that the review copy is
      not in `models/exposures/tableau.yml` by design (spec §5). Then offer to
      watch CI and answer `claude-review` (`pr-ci-review`).

- [ ] **Step 6: After Anthony merges,** confirm each new prod view and the new
      staging table exist in `INFORMATION_SCHEMA.TABLES`; if one is missing
      after the deploy, launch that one asset with
      `mcp__dagster-plus__launch_asset_run`.

## Task 6: Review copy skeleton (Anthony, in Desktop)

Can start before Task 5 merges; it uses the 4 views already on `main`.

- [ ] **Step 1 (Anthony):** download the production Ops Dashboard
      (`d4124f15-087a-4f27-8694-e47d2ce6ae9c`); add
      `rpt_tableau__enrollment_ade_daily`, `rpt_tableau__enrollment_all_year`,
      `rpt_tableau__enrollment_roster`, and `rpt_tableau__enrollment_targets` as
      extracts, related (not joined): totals to targets on academic_year,
      location_key, grade_level, and `is_target_self_contained` =
      `is_self_contained`; the roster's row-level security copied from the
      existing data source.
- [ ] **Step 2 (Anthony):** one rough worksheet per kind: number tile, table
      with color bands, line over dates, dot plot; one empty fixed-size
      dashboard per page, each named with the shared prefix (e.g.
      `E&A ·     Overview`, `E&A · Schools & grades`, `E&A · Trends`,
      `E&A · Definitions`, `E&A · Attrition detail`).
- [ ] **Step 3 (Anthony):** publish as `ZZ-REVIEW Ops Dashboard 2026-12-14` to
      `GPA-monitor-temp` with credentials embedded, and tell Claude it is up.
- [ ] **Step 4 (Claude): set up the session file.** Copy
      `docs/tableau-xml/scripts/tsc_session.py` to
      `tests/test_zz_enrollment_ade_review.py`; set `WORKBOOK_LUID` to the
      review copy's LUID and `TEMP_PROJECT` to
      `c74d8e08-b856-4430-a759-ebacb061e376`. Pull with `include_extract=True`
      (`uv run pytest tests/test_zz_enrollment_ade_review.py -s -k download`),
      record `updated_at`, and keep the `.twbx` as the donor and base.
- [ ] **Step 5 (Claude): base checks.** Both checkers on the untouched base
      (`check_twb.py base.twb --ref base.twb`; `check_geometry.py` per new
      dashboard against itself): a failure is a checker bug. Render the 7
      existing views on the review copy and on production at the same size and
      compare; record any difference before editing anything.

## Tasks 7–10: Pages, one loop per page

Every page runs the skill's loop: assertion first (fails on the base), edit
(`encoding="utf-8", newline=""`, each anchor asserted to match once), both
checkers against the Task 6 base, `repack.py` with the Task 6 donor, gated
publish to the recorded project id and name with `hidden_views` (publishable
sheets minus the review copy's live views minus sheets this edit added), render
each new page and each existing view, crop and read the regions touched. Before
each page, read its slide in the mockup deck (linked in the spec). New
worksheets are cloned from Anthony's rough sheet of the same kind. Each page's
draft caveats are worksheet titles or captions, never dashboard text zones.
Commit nothing to the repo from these tasks; artifacts stay in the scratchpad.

### Task 7: Overview

- Tiles: enrolled today (`n_students_enrolled` at the as-of date), projected
  ADE, target ADE, students needed. Students needed = (target ADE − projected
  ADE) ÷ the region's share of school days left: per-school
  `school_days_left_share` fixed on location and date, then averaged across
  schools.
- By-region table: projected ADE and target ADE, with the after-attrition
  columns added in Task 11.
- As-of presets parameter: Today, Oct 15, Mar 15, All year; each resolves to the
  latest school day on or before that date in the selected year.
- Caveat captions: targets are test values; rounding pending.
- "Data updated": the extract refresh time in a worksheet title (spec §5). Probe
  it first on one sheet with a literal `PROBE ` marker; if the render shows the
  token unresolved, hand this element to Anthony's Desktop pass.
- Assertion: the dashboard holds zones for each tile sheet and the table; each
  caveat string appears in a worksheet title or caption with
  `show-title='true'`.

### Task 8: Schools & grades

- Schools and grades table with the goal bands (share of goal: below 95%, 95 to
  98%, 99 to 101% on goal, 102 to 105%, above 105%), the schools /
  schools-and-grades toggle, IEP, English learner, free and reduced lunch, and
  504 columns, and the click-through to the roster.
- Band colors off when any student-group filter is on.
- Caveats: 504 data incomplete; self-contained status moving to IEP program
  codes; targets are test values.
- Assertion: band calc defines exactly 5 bands at those cut points; the
  filter-off rule appears in the color calc; the roster action targets the
  roster sheet.

### Task 9: Trends

- This year against last year (projected ADE by date); the projection as it
  looked on past dates; finance's 2 rules of thumb from the mockup deck's Trends
  slide.
- Caveats: Paterson's past calendars have extra days; the oldest year's
  projection leans on 2019-20 and 2020-21.
- Assertion: both line sheets present on the dashboard; caveats as above.

### Task 10: Definitions

- The method in plain words (spec §1, §2), the rules sheet notes
  (`ade_rule_notes`), and every draft caveat in one list, including Miami grade
  from Focus.
- Assertion: each caveat string present once.

## Task 11: Attrition and Miami pieces (after the dbt PR merges)

- [ ] **Step 1 (Anthony):** add `rpt_tableau__enrollment_attrition` (related to
      the ADE view on region_name and as_of_date = date_key) and
      `rpt_tableau__miami_fte_surveys` as extracts; add one rough sheet on each;
      publish over the review copy.
- [ ] **Step 2 (Claude):** pull fresh (new base and donor), diff the worksheet
      and parameter lists against the Task 6 base, then loop:
  - Overview: projected ADE after attrition tile (New Jersey) =
    `SUM(projected_ade) + SUM(expected_ade_change)` at the as-of date; the
    by-region table's before and after columns side by side; students needed
    shown twice for New Jersey (against each projection), once for Miami;
    Miami's Survey 2 and 3 counts and its Survey 3 and year-end projections
    (`MIN` of the repeated columns).
  - Attrition detail page: the region × month table for 1 as-of date
    (month_end_headcount, net_change, net_change_rate, three_year_average_rate,
    rate_used, expected_change, ade_weight, expected_ade_change), on its own
    sheet so finance can download it.
  - Trends: projected ADE after attrition as it looked on past dates.
  - Assertion: no sheet shows an after-attrition figure without the
    before-attrition figure on the same dashboard (anti-goal).

## Task 12: Hand-over

- [ ] **Step 1 (Claude):** final render pass: every new page at each as-of
      preset, every existing view against production. Report what was verified,
      what was inferred, the regions looked at, what still needs a human hover
      or click (tooltips, the roster click-through, the toggle), the extract's
      `updated_at`, and the review copy's revision before the last publish.
      Delete `tests/test_zz_enrollment_ade_review.py`.
- [ ] **Step 2 (Anthony):** open the final `.twbx` in Desktop (the only real
      check that Desktop accepts it), refresh the extracts, publish over the
      review copy with credentials embedded, and give finance view permission on
      the workbook after this last publish.
