# Enrollment and ADE core models Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the dbt models behind the new Enrollment & ADE dashboard:
enrollment and ADE totals for every school day, targets, all-year counts, the
region rules sheet, and a student roster.

**Architecture:** One new table mart, `fct_enrollment_ade_daily`, does all the
ADE math from the daily enrollment fact, the school calendar and a region rules
sheet. Four thin `rpt_tableau__*` views shape it, the targets sheet and the
student marts for Tableau. Two new columns on `dim_student_enrollments` supply
out-of-district status and each stint's district of residence.

**Tech Stack:** dbt (BigQuery) in the kipptaf project, Google Sheets external
source, dbt unit tests.

**Spec:**
`docs/superpowers/specs/2026-10-19-enrollment-ade-data-model-design.md`
(sections 1, 2, 2b, 3, 4, 5, 9 and 11). Sections 2c (attrition), 6 (Miami
surveys) and 8 (monthly snapshot) get their own plans. The Tableau workbook, its
exposure, and retiring the old Ops Dashboard enrollment views get the Tableau
plan.

## Global Constraints

- Worktree:
  `WT=/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-enrollment-ade-models`.
  Use `git -C $WT` and absolute paths on every call. `uv run` for every dbt or
  python command. IDE Pyright errors on worktree files are false positives.
- Before the first dbt command:
  `uv run dbt deps --project-dir $WT/src/dbt/kipptaf` in its own Bash call.
- Local build (dev schema, defer to prod), run in the foreground:
  `uv run dbt build --select <selector> --project-dir $WT/src/dbt/kipptaf --target dev --defer --state /workspaces/teamster/src/dbt/kipptaf/target/prod`.
  Invoke the `dbt-local-dev` skill before the first build.
- Read every file under `src/dbt/` with the Read tool, so the path rules load
  (`.claude/rules/dbt-*.md`, `ferpa-pii.md`). They are binding: A1-A12, S1-S20,
  R1-R10, and _Tests on marts and `rpt_` models_.
- Years: keep `academic_year >= {{ var("current_academic_year") }} - 4` (the
  current year plus 4 prior). Today is
  `current_date('{{ var("local_timezone") }}')`.
- Marts: contract enforced (folder default), every test `error`. A table mart
  records FKs under `config.meta.foreign_key`, never as constraints, and its
  `primary_key` constraint carries `warn_unsupported: false` and
  `warn_unenforced: false`. Every new mart goes in `models/exposures/cube.yml`
  `cube_semantic_layer.depends_on`.
- `rpt_tableau__*`: views (folder default), contract enforced, one grain test at
  `error`, enumerated final select (A9).
- ADE measures are `numeric`, so sums of per-student values are exact decimals.
- ADE never appears per student. The roster carries no ADE column.
- Do not edit `rpt_tableau__ops_dashboard`. The old dashboard keeps running
  until the Tableau plan retires its enrollment views.
- Commits: conventional commit messages ending with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. `git add` names
  each file; never `-u`, `-A` or `.`.
- Before pushing, lint every changed SQL and YAML file:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
  with cwd inside `$WT`.

## Decisions this plan makes (not in the spec)

- `is_self_contained` already lives on `dim_student_enrollment_status`, one row
  per stint, and Cube reads it there. The mart reads it from there. Only
  `is_out_of_district` and `resident_district_code` go on
  `dim_student_enrollments`.
- The per-stint residence code is computed in
  `int_students__student_enrollment_union`, the model `dim_student_enrollments`
  reads. The student-level `districtcoderesident` on
  `int_students__student_enrollments` is left alone, because the old Ops
  Dashboard reads it.
- A missing residence code becomes `Unknown` in `dim_student_enrollments`, so
  the mart, the all-year counts and the roster all show the same value.
- Rounding is per stint, not per student and school. A student with 2 stints at
  one school in a year rounds twice. Task 8 counts how often that happens.
- 504 is a measure (`n_students_504_enrolled`), not a grain column. The charter
  asks for 504 counts at every level, and a grain column would double the row
  count.
- Weekend and holiday as-of dates resolve through `next_school_date` on each
  mart row: a row answers for every date from its own `date_key` up to the day
  before `next_school_date`.
- Targets carry `is_self_contained = false` on every row until Laz and Charlie
  add the sheet column. Adding it is a later change to
  `int_finance__enrollment_targets`.

## Prerequisites (need the user)

1. **Rules sheet (done 2026-11-30).** The rules live on the
   `ADE Attrition Rules` tab of the Finance & Accounting spreadsheet
   (`https://docs.google.com/spreadsheets/d/1yCW2pmQYwLQuTel72QWCyq83qlyQEemYbONLPAIvy7c`),
   the same URI as `src_google_sheets__finance__enrollment_targets`, so access
   is already set up. The named range `src_finance__ade_rules` covers columns A
   to H with open-ended rows. Because the tabs share a spreadsheet, an edit to
   any of them re-runs every tab's asset; that is cheap here. The tab holds
   these rows, with headers exactly as shown, and `full_year_credit_date`
   formatted `yyyy-mm-dd`:

   | region   | academic_year | rounding_rule | rounding_status | status_as_of_rule | self_contained_handling | full_year_credit_date           | notes                                                                                                                       |
   | -------- | ------------- | ------------- | --------------- | ----------------- | ----------------------- | ------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
   | Newark   | 2022–2026     | none          | pending         | latest            | broken_out              | (blank)                         | (blank)                                                                                                                     |
   | Camden   | 2022–2026     | none          | pending         | latest            | broken_out              | April 30 of `academic_year + 1` | Camden counts a student enrolled on April 30 as enrolled for the rest of the year, as the Camden City School District does. |
   | Paterson | 2022–2026     | none          | pending         | latest            | rolled_in               | (blank)                         | (blank)                                                                                                                     |
   | Miami    | 2022–2026     | none          | pending         | latest            | rolled_in               | (blank)                         | (blank)                                                                                                                     |

   One row per region per year: 20 rows. Newark's rounding stays `none` and
   `pending` until Susie Chu decides; changing it is a sheet edit, not code.

2. **Staging write for CI.** Before the PR's CI can pass, the new external must
   be staged with `--target staging` (a shared write). Ask the user to authorize
   it in the turn before you run it (Task 8).

## Review Focus

1. A stint whose school has no in-session calendar rows for the year: the spine
   has nothing to join, so the student vanishes from every total. A person
   expects every enrolled student to count. Task 8 check 2 compares enrolled
   counts with the daily fact.
2. A stint whose `location_key` is null (a school number missing from
   `int_students__schools`): its rows would group under a null school. Task 3
   adds `not_null` on the mart's `location_key`.
3. A region and year with no rules row: `rounding_rule` comes out null and the
   official number silently falls back to unrounded. Task 3 adds `not_null` on
   `rounding_rule`.
4. A Camden student who enrolls after April 30: they must count from their first
   day, not get credit for the year. Task 3's credit test includes a stint that
   starts after the credit date.
5. Today's row on a weekend: the dashboard asks for Saturday, and each school
   must answer with its Friday. Task 3's math test asserts `next_school_date`.

---

### Task 1: Per-stint residence and out-of-district on `dim_student_enrollments`

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__student_enrollment_union.sql`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__student_enrollment_union.yml`
- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollments.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/properties/dim_student_enrollments.yml`

**Interfaces:**

- Produces: `int_students__student_enrollment_union.districtcoderesident_stint`
  (string). `dim_student_enrollments.is_out_of_district` (bool, never null) and
  `dim_student_enrollments.resident_district_code` (string, `Unknown` when
  missing).

- [ ] **Step 1: Write the failing unit test**

  In the union model's properties yml, add
  `unit_int_students__student_enrollment_union_residence_per_stint`. Mock every
  ref the model reads with `format: sql`, listing only the columns the SQL
  selects from each (follow `dim_student_enrollment_status.yml`):
  - `int_powerschool__student_enrollment_union`: 2 NJ stints for 1 student,
    `_dbt_source_project = 'kippnewark'`, `students_dcid = 9`. Stint 1:
    `reenrollments_dcid = 501`, `academic_year = 2024`. Stint 2:
    `reenrollments_dcid` null, `academic_year = 2025`.
  - `stg_powerschool__s_nj_ren_x`: `reenrollmentsdcid = 501`,
    `districtcoderesident = '0730'`, `kippnewark`.
  - `stg_powerschool__s_nj_stu_x`: `studentsdcid = 9`,
    `districtcoderesident = '1390'`, `kippnewark`.
  - The Focus roster ref: 1 Miami stint.

  Expect `districtcoderesident_stint`: stint 1 → `0730`, stint 2 → `1390`, Miami
  → null.

- [ ] **Step 2: Run it and see it fail**

  Run:
  `uv run dbt test --select "int_students__student_enrollment_union,test_type:unit" --project-dir $WT/src/dbt/kipptaf --target dev --defer --state /workspaces/teamster/src/dbt/kipptaf/target/prod`
  Expected: FAIL, `districtcoderesident_stint` not found.

- [ ] **Step 3: Add the column to the union model**

  In the PowerSchool branch, alias the `from` model and left join
  `stg_powerschool__s_nj_stu_x` (on `students_dcid = studentsdcid`) and
  `stg_powerschool__s_nj_ren_x` (on `reenrollments_dcid = reenrollmentsdcid`),
  both also on `_dbt_source_project` (A10). Select
  `if(enr.reenrollments_dcid is not null, njr.districtcoderesident, njs.districtcoderesident) as districtcoderesident_stint`.
  In the Focus branch, select
  `cast(null as string) as districtcoderesident_stint` at the same position
  (S17). Document the column in the yml: the district of residence recorded for
  this stint, from the re-enrollment record for an earlier stint and from the
  student record for the current one; null for Miami.

- [ ] **Step 4: Run the unit test and see it pass**

  Same command as Step 2. Expected: PASS.

- [ ] **Step 5: Add the 2 columns to `dim_student_enrollments`**

  Left join `int_students__student_enrollments` as `se` on `student_number`,
  `_dbt_source_project`, `academic_year`, `entrydate` and `schoolid`. Select
  `coalesce(se.is_out_of_district, false) as is_out_of_district` and
  `coalesce(enr.districtcoderesident_stint, 'Unknown') as resident_district_code`.
  Add both to the yml contract with descriptions. The out-of-district flag is a
  special education placement outside KIPP, set for the year, not the student's
  home district. `resident_district_code` is the New Jersey district of
  residence for the stint, `Unknown` when the SIS has no code, and always
  `Unknown` for Miami.

- [ ] **Step 6: Build the changed models and their direct children**

  Run the local build with `--select int_students__student_enrollment_union+1`.
  Expected: every model builds and every test passes or warns as on main. A
  contract error on a child means it selects `*` from the union model: add the
  column to that child's contract.

- [ ] **Step 7: Check the new columns are populated**

  With BigQuery MCP, against your dev `dim_student_enrollments` for
  `academic_year = 2026`: `countif(resident_district_code = 'Unknown')` by
  region, and `countif(is_out_of_district)` by region. Expected: Miami is all
  `Unknown`. New Jersey `Unknown` is under 1% of stints. Out-of-district stints
  number at least the 3 Camden and 14 Newark out-of-district students enrolled
  on Nov 13.

- [ ] **Step 8: Commit**

  `feat(dbt): add out-of-district and per-stint residence to dim_student_enrollments`

---

### Task 2: Region rules sheet (`stg_google_sheets__finance__ade_rules`, `int_finance__ade_rules`)

Needs prerequisite 1.

**Files:**

- Modify: `src/dbt/kipptaf/models/google/sheets/sources-external.yml`
- Create:
  `src/dbt/kipptaf/models/google/sheets/staging/stg_google_sheets__finance__ade_rules.sql`
- Create:
  `src/dbt/kipptaf/models/google/sheets/staging/properties/stg_google_sheets__finance__ade_rules.yml`
- Create:
  `src/dbt/kipptaf/models/finance/intermediate/int_finance__ade_rules.sql`
- Create:
  `src/dbt/kipptaf/models/finance/intermediate/properties/int_finance__ade_rules.yml`

**Interfaces:**

- Produces: `int_finance__ade_rules`, one row per `region` (string: Newark,
  Camden, Paterson, Miami) and `academic_year` (int64), with `rounding_rule`,
  `rounding_status`, `status_as_of_rule`, `self_contained_handling` (string),
  `full_year_credit_date` (date) and `notes` (string).

- [ ] **Step 1: Add the source**

  New entry `src_google_sheets__finance__ade_rules`, modeled on
  `src_google_sheets__finance__enrollment_targets`: the spreadsheet URI from
  prerequisite 1, `sheet_range: src_finance__ade_rules`, `skip_leading_rows: 1`,
  and asset key `[kipptaf, google, sheets, finance, ade_rules]`. Declare
  `columns:` at the source level: `region` STRING, `academic_year` INT64,
  `rounding_rule` STRING, `rounding_status` STRING, `status_as_of_rule` STRING,
  `self_contained_handling` STRING, `full_year_credit_date` DATE, `notes`
  STRING.

- [ ] **Step 2: Stage it in dev**

  Run:
  `uv run dbt run-operation stage_external_sources --args "select: google_sheets.src_google_sheets__finance__ade_rules" --vars '{ext_full_refresh: true}' --target dev --project-dir $WT/src/dbt/kipptaf`
  Expected: the external is created in your dev schema.

- [ ] **Step 3: Write the staging model and its tests**

  `select *, from source where region is not null` (drops phantom sheet rows).
  The data team owns this sheet and would rather pause the refresh than drop a
  region's rules, so every test is an `error` gate with explicit severity:
  - `unique_combination_of_columns` on `region` and `academic_year`
  - `not_null` and `accepted_values` on each of these columns:
    - `region`: Newark, Camden, Paterson, Miami
    - `rounding_rule`: none, nearest_tenth
    - `rounding_status`: confirmed, pending
    - `status_as_of_rule`: latest
    - `self_contained_handling`: broken_out, rolled_in
  - `not_null` on `academic_year`

  Describe every column from spec section 3.

- [ ] **Step 4: Write `int_finance__ade_rules`**

  Select each column by name from the staging model; no other logic. A1 does not
  let the mart or an `rpt_` read a `stg_`, so this model exists. Add a
  `unique_combination_of_columns` test on `region` and `academic_year` with
  `config: severity: error`.

- [ ] **Step 5: Build**

  Run the local build with `--select stg_google_sheets__finance__ade_rules+1`.
  Expected: 20 rows in each model, all tests pass.

- [ ] **Step 6: Commit**

  `feat(dbt): add the region ADE rules sheet`

---

### Task 3: `fct_enrollment_ade_daily`

**Files:**

- Create: `src/dbt/kipptaf/models/marts/facts/fct_enrollment_ade_daily.sql`
- Create:
  `src/dbt/kipptaf/models/marts/facts/properties/fct_enrollment_ade_daily.yml`
- Modify: `src/dbt/kipptaf/models/exposures/cube.yml`

**Interfaces:**

- Consumes: Task 1's `dim_student_enrollments` columns. Task 2's
  `int_finance__ade_rules`. Existing: `fct_student_attendance_enrollment_daily`
  (`student_enrollment_key`, `date_key`, `membership_value`),
  `dim_school_calendars` (`date_key`, `location_key`, `is_in_session`),
  `dim_dates` (`academic_year`), `dim_student_enrollment_status`
  (`is_self_contained`, `special_education_code`, `is_ell`, `meal_eligibility`,
  `is_504`), `dim_locations` (`region_key`), and `dim_regions` (`name`).
- Produces: one row per `academic_year`, `date_key` (a school day at that
  location, up to today), `location_key`, `grade_level`, `is_self_contained`,
  `special_education_code`, `is_ell`, `meal_eligibility`, `is_out_of_district`
  and `resident_district_code`. Columns:

  | Column                                                                                                                          | Type      | Meaning                                                                                                       |
  | ------------------------------------------------------------------------------------------------------------------------------- | --------- | ------------------------------------------------------------------------------------------------------------- |
  | `enrollment_ade_daily_key`                                                                                                      | string    | PK, `generate_surrogate_key` of the 10 grain columns above                                                    |
  | `academic_year`, `grade_level`                                                                                                  | int64     | grain                                                                                                         |
  | `date_key`                                                                                                                      | date      | grain; FK `dim_dates`                                                                                         |
  | `location_key`                                                                                                                  | string    | grain; FK `dim_locations`                                                                                     |
  | `is_self_contained`                                                                                                             | bool      | grain; null for Miami                                                                                         |
  | `special_education_code`, `meal_eligibility`, `resident_district_code`                                                          | string    | grain                                                                                                         |
  | `is_ell`, `is_out_of_district`                                                                                                  | bool      | grain                                                                                                         |
  | `is_target_self_contained`                                                                                                      | bool      | `coalesce(is_self_contained, false)` where the region's `self_contained_handling` is `broken_out`, else false |
  | `rounding_rule`                                                                                                                 | string    | the region's rule for the year                                                                                |
  | `next_school_date`                                                                                                              | date      | this location's next school day; `9999-12-31` if none                                                         |
  | `built_timestamp`                                                                                                               | timestamp | `current_timestamp()` at build; the dashboard's "last updated" (spec section 9)                               |
  | `n_students_enrolled`, `n_students_504_enrolled`                                                                                | int64     | stints covering the date                                                                                      |
  | `daily_membership`, `membership_days_to_date`, `ade_so_far`, `projected_ade`, `projected_ade_rounded`, `official_projected_ade` | numeric   | sums of per-stint values                                                                                      |

- [ ] **Step 1: Write the failing unit tests**

  All in the new yml. Every input uses `format: sql`. Calendar fixture, shared
  by tests 1 and 2: 5 school days at one location, academic year 2026: d1 =
  2026-09-08, d2 = 09-09, d3 = 09-10, d4 = 09-11 (Friday), d5 = 09-14. Add
  `dim_dates` rows for each with `academic_year = 2026`. Every stint in a test
  shares the same grain columns, so each date gives 1 output row. Exit dates are
  half-open, as on `dim_student_enrollments`. Fact rows exist only on the
  stint's enrolled school days, each with `membership_value = 1.0`.

  `unit_fct_enrollment_ade_daily_ade_math` (Newark, `rounding_rule = 'none'`).
  Stint A enters d1 and exits d3. Stint B enters d2 and has no exit. Expect:

  | date | n_students_enrolled | daily_membership | membership_days_to_date | ade_so_far  | projected_ade | next_school_date |
  | ---- | ------------------- | ---------------- | ----------------------- | ----------- | ------------- | ---------------- |
  | d1   | 1                   | 1                | 1                       | 1           | 1.0           | d2               |
  | d2   | 2                   | 2                | 3                       | 1.5         | 1.8           | d3               |
  | d3   | 1                   | 1                | 4                       | 1.333333334 | 1.2           | d4               |
  | d4   | 1                   | 1                | 5                       | 1.25        | 1.2           | d5               |
  | d5   | 1                   | 1                | 6                       | 1.2         | 1.2           | 9999-12-31       |

  `official_projected_ade` equals `projected_ade` on every row. `ade_so_far` at
  d3 is 2/3 + 2/3 in NUMERIC, which rounds half away from zero at 9 decimals.

  `unit_fct_enrollment_ade_daily_camden_full_year_credit` (Camden, rules row
  with `full_year_credit_date = d3`). Stint C enters d1 and exits d4, so it
  covers d3 and gets credit. Stint D enters d1 and exits d3, so it does not.
  Stint E enters d4, after the credit date, with no exit. Expect:

  | date | n_students_enrolled | daily_membership | projected_ade |
  | ---- | ------------------- | ---------------- | ------------- |
  | d1   | 2                   | 2                | 2.0           |
  | d2   | 2                   | 2                | 2.0           |
  | d3   | 1                   | 1                | 1.4           |
  | d4   | 1                   | 2                | 1.8           |
  | d5   | 1                   | 2                | 1.8           |

  C keeps 1.0 after it exits, and its credited days count in `daily_membership`
  but not in `n_students_enrolled`. E projects (1 + 1) / 5 = 0.4 from d4.

  `unit_fct_enrollment_ade_daily_rounds_each_stint`: 8 school days (2026-09-08
  to 09-17, weekdays) at 2 locations: Newark with
  `rounding_rule = 'nearest_tenth'`, and Paterson with `rounding_rule = 'none'`.
  Neither has a credit date. Each location has 2 stints that enter on day 1 and
  exit on day 2. Expect, at each location:
  - Day 1: `projected_ade` 2.0, `projected_ade_rounded` 2.0 and
    `official_projected_ade` 2.0.
  - Days 2 to 8: `projected_ade` 0.25 and `projected_ade_rounded` 0.2.
    `official_projected_ade` is 0.2 at Newark and 0.25 at Paterson.

  `unit_fct_enrollment_ade_daily_target_self_contained`: 1 school day. Expect
  `is_target_self_contained`:
  - a Newark stint with `is_self_contained = true` (`broken_out`) → true
  - a Paterson stint with `is_self_contained = true` (`rolled_in`) → false
  - a Miami stint with `is_self_contained` null → false

- [ ] **Step 2: Run the tests and see them fail**

  Run:
  `uv run dbt test --select "fct_enrollment_ade_daily,test_type:unit" --project-dir $WT/src/dbt/kipptaf --target dev --defer --state /workspaces/teamster/src/dbt/kipptaf/target/prod`
  Expected: FAIL, the model does not exist.

- [ ] **Step 3: Write the model**

  The CTE chain below is the algorithm. The SQL style rules decide everything
  else. Windows partition by location, never network-wide: calendars end on
  different days.

  ```text
  school_days  dim_school_calendars (is_in_session) x dim_dates.academic_year,
               years in range. Per location_key and academic_year:
               school_day_number = row_number() over (order by date_key)
               n_school_days_in_year = count(*) over ()
               next_school_date = coalesce(lead(date_key) over
                 (partition by location_key order by date_key), '9999-12-31')
  stints       dim_student_enrollments (grade_level != 99, years in range)
               -> dim_locations -> dim_regions; left join
               dim_student_enrollment_status; left join int_finance__ade_rules
               on dim_regions.name = region and academic_year.
               is_full_year_credit = credit date >= entry_date_key and
                 credit date < coalesce(exit_date_key, '9999-12-31')
  stint_days   stints x school_days on location_key and academic_year,
               date_key >= entry_date_key; left join the daily fact on
               student_enrollment_key and date_key.
               is_enrolled = fact row exists
               credited_membership = fact.membership_value if is_enrolled,
                 1 if is_full_year_credit and date_key >= exit_date_key, else 0
               is_counted_to_year_end = is_enrolled or (is_full_year_credit and
                 date_key >= exit_date_key)
               membership_days_to_date = running sum of credited_membership
                 per student_enrollment_key ordered by date_key
               ade_so_far = membership_days_to_date / school_day_number
               projected_ade = (membership_days_to_date
                 + if(is_counted_to_year_end,
                      n_school_days_in_year - school_day_number, 0))
                 / n_school_days_in_year
               projected_ade_rounded = round(projected_ade, 1)
               official = rounded if rounding_rule = 'nearest_tenth' else
                 projected_ade
               keep date_key <= today
  final        group by the 10 grain columns plus is_target_self_contained,
               rounding_rule and next_school_date (all fixed by the grain);
               countif and sum the per-stint values.
  ```

  Cast membership to `numeric` before dividing.

  Properties yml:
  - `materialized: table`, `partition_by` on `date_key` by month,
    `meta.dagster.automation_condition.cron_schedule: 0 6,15 * * *` (the daily
    fact's tick).
  - PK constraint on `enrollment_ade_daily_key`, with `unique`.
  - `not_null` on `location_key` and `rounding_rule`.
  - `config.meta.foreign_key` on `location_key` and `date_key`.
  - Descriptions from spec sections 2 and 3.

  Add `ref("fct_enrollment_ade_daily")` to `cube.yml`.

- [ ] **Step 4: Run the unit tests and see them pass**

  Same command as Step 2. Expected: 4 PASS.

- [ ] **Step 5: Build in dev**

  Run the local build with `--select fct_enrollment_ade_daily`. Expected:
  builds, and `unique` and both `not_null` tests pass.

- [ ] **Step 6: Check one real number**

  With BigQuery MCP, sum `n_students_enrolled` by region for
  `date_key = '2026-10-16'` in your dev table. Expected (spec, verified
  2026-10-19): Newark about 6,550, Camden about 2,182, Miami about 1,498,
  Paterson about 832. A count can have shifted by a few students since then;
  anything off by more than 1% means the spine is wrong.

- [ ] **Step 7: Commit**

  `feat(dbt): add fct_enrollment_ade_daily`

---

### Task 4: `rpt_tableau__enrollment_ade_daily`

**Files:**

- Create:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_ade_daily.sql`
- Create:
  `src/dbt/kipptaf/models/extracts/tableau/properties/rpt_tableau__enrollment_ade_daily.yml`

**Interfaces:**

- Consumes: Task 3's mart, Task 2's `int_finance__ade_rules`, `dim_locations`
  and `dim_regions`.
- Produces: every mart column, plus `region_name`, `school_name`,
  `school_abbreviation`, `rounding_status` and `rounding_notes`.

- [ ] **Step 1: Write the view**

  Select the mart's columns by name. Join `dim_locations` and `dim_regions` for
  the 3 name columns, and `int_finance__ade_rules` on region name and
  `academic_year` for `rounding_status` and `notes as rounding_notes`. No other
  logic. In the yml, add `unique` on `enrollment_ade_daily_key`, the full
  contract, and descriptions.

- [ ] **Step 2: Build**

  Run the local build with `--select rpt_tableau__enrollment_ade_daily`.
  Expected: builds, `unique` passes, and the row count equals the mart's.

- [ ] **Step 3: Commit**

  `feat(dbt): add rpt_tableau__enrollment_ade_daily`

---

### Task 5: `rpt_tableau__enrollment_targets`

**Files:**

- Modify:
  `src/dbt/kipptaf/models/finance/intermediate/int_finance__enrollment_targets.sql`
- Modify:
  `src/dbt/kipptaf/models/finance/intermediate/properties/int_finance__enrollment_targets.yml`
- Create:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_targets.sql`
- Create:
  `src/dbt/kipptaf/models/extracts/tableau/properties/rpt_tableau__enrollment_targets.yml`

**Interfaces:**

- Produces: one row per `academic_year`, `location_key`, `grade_level` and
  `is_self_contained`, with `region_name`, `school_name`, `target_enrollment`
  (int64, the seat target) and `target_ade` (float64, from
  `financial_model_enrollment`). Tableau relates it to Task 4's view on
  `academic_year`, `location_key`, `grade_level` and
  `is_self_contained = is_target_self_contained`.

- [ ] **Step 1: Add `location_key` to `int_finance__enrollment_targets`**

  Select `sch.location_key` from its existing `int_students__schools` join, and
  document it. The model's uniqueness test runs at the project default, `warn`.
  Query prod for duplicates on `academic_year`, `schoolid` and `grade_level`. If
  there are none, set the test to `config: severity: error` (an intermediate
  grain test must be `error`).

- [ ] **Step 2: Write the view**

  Read `int_finance__enrollment_targets` for years in range. Select
  `false as is_self_contained`, with a `TODO` comment that it waits on the
  targets sheet's self-contained column. Join `dim_locations` and `dim_regions`
  for the names. Out-of-district students get no rows (spec section 2). In the
  yml, add a model-level `unique_combination_of_columns` on the 4 grain columns
  at `error`, `not_null` on `location_key` at `error`, the contract, and
  descriptions.

- [ ] **Step 3: Build**

  Run the local build with
  `--select int_finance__enrollment_targets rpt_tableau__enrollment_targets`.
  Expected: 104 rows for `academic_year = 2026`, all tests pass.

- [ ] **Step 4: Commit**

  `feat(dbt): add rpt_tableau__enrollment_targets`

---

### Task 6: `rpt_tableau__enrollment_all_year`

**Files:**

- Create:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_all_year.sql`
- Create:
  `src/dbt/kipptaf/models/extracts/tableau/properties/rpt_tableau__enrollment_all_year.yml`

**Interfaces:**

- Produces: `enrollment_all_year_key` (string, PK), `academic_year`,
  `aggregation_level` (`school_grade`, `school`, `region` or `network`),
  `region_name` (null at network), `location_key` (null above school),
  `grade_level` (null above school_grade), the 6 status and residence columns
  from Task 3's grain, and `n_students` (int64, distinct students).

- [ ] **Step 1: Write the failing unit test**

  `unit_rpt_tableau__enrollment_all_year_school_change`. Student S1 has a grade
  5 stint at school L1 and another at L2 (same region). Student S2 has one at
  L1. Both are on the daily fact, and every status column matches. Expect
  `n_students`:
  - school_grade: L1 = 2, L2 = 1
  - school: L1 = 2, L2 = 1
  - region = 2
  - network = 2

- [ ] **Step 2: Run it and see it fail**

  Run:
  `uv run dbt test --select "rpt_tableau__enrollment_all_year,test_type:unit" --project-dir $WT/src/dbt/kipptaf --target dev --defer --state /workspaces/teamster/src/dbt/kipptaf/target/prod`
  Expected: FAIL, the model does not exist.

- [ ] **Step 3: Write the view**

  Stints in the year are the distinct `student_enrollment_key` values on the
  daily fact for years in range. That is a grain projection, so annotate the
  `distinct` (S12). Join `dim_student_enrollments`,
  `dim_student_enrollment_status`, `dim_locations` and `dim_regions`. Count
  `distinct student_key` with `group by grouping sets`, one set per level, each
  including the status columns. Derive `aggregation_level` with `grouping()` in
  a `case` (S15). The PK is `generate_surrogate_key` of the level and every
  group column. In the yml, add `unique` on the PK, the contract, and
  descriptions. One description must say the levels cannot be summed into each
  other.

- [ ] **Step 4: Run the unit test and see it pass, then build**

  Same test command, then the local build with
  `--select rpt_tableau__enrollment_all_year`. Expected: PASS, and `unique`
  passes.

- [ ] **Step 5: Commit**

  `feat(dbt): add rpt_tableau__enrollment_all_year`

---

### Task 7: `rpt_tableau__enrollment_roster`

**Files:**

- Create:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_roster.sql`
- Create:
  `src/dbt/kipptaf/models/extracts/tableau/properties/rpt_tableau__enrollment_roster.yml`

**Interfaces:**

- Produces: one row per `student_enrollment_key`, with:
  - `academic_year`
  - `student_number` (from `dim_students.lea_student_identifier`)
  - `student_name` (from `full_name`)
  - `region_name`, `school_name`, `grade_level`
  - `entry_date`, `exit_date`
  - `is_self_contained`, `special_education_code`, `is_iep`, `is_ell`, `is_504`,
    `meal_eligibility`
  - `is_out_of_district`, `resident_district_code`
  - `school_leader_tableau_username`

- [ ] **Step 1: Write the view**

  Same stint population as Task 6: distinct `student_enrollment_key` on the
  daily fact, years in range. That keeps the roster and the totals on the same
  students. Join:
  - `dim_student_enrollments`
  - `dim_students`
  - `dim_student_enrollment_status`
  - `dim_locations` and `dim_regions`
  - `int_people__leadership_crosswalk`, on
    `dim_locations.school_id = home_work_location_powerschool_school_id`, for
    `school_leader_sam_account_name as school_leader_tableau_username`. This is
    the row-level security pattern `rpt_tableau__student_course_grades` uses.
    Finance users match no row.

  `entry_date` is `entry_date_key`. `exit_date` is the last enrolled day:
  `exit_date_key` minus 1 day.

  In the yml, add `unique` on `student_enrollment_key`, the contract, and
  descriptions. Tag PII per column with `config.meta.contains_pii: true`:
  - Tier 1: `student_number`, `student_name`.
  - Tier 3: every status and residence column, and `is_out_of_district`.

  Confirm the tagging scope with the user in one line; tiers 1 to 3 is the
  default.

- [ ] **Step 2: Build**

  Run the local build with `--select rpt_tableau__enrollment_roster`. Expected:
  builds and `unique` passes.

- [ ] **Step 3: Commit**

  `feat(dbt): add rpt_tableau__enrollment_roster`

---

### Task 8: Acceptance checks and pull request

- [ ] **Step 1: Run the acceptance checks against your dev tables**

  BigQuery MCP; aggregate queries only, no student rows in output.
  1. Every region and year with enrollment has a rules row: no
     `fct_enrollment_ade_daily` row has a null `rounding_rule` (spec check 9).
  2. For 3 dates (2026-10-15, 2026-11-02 and the latest school day), the mart's
     `n_students_enrolled` summed by region equals the distinct
     `student_enrollment_key` count on the daily fact for that date (spec check
     2, Review Focus 1).
  3. For 2026-10-15, roster stints with `entry_date <= date <= exit_date`,
     counted by school, equal the mart's `n_students_enrolled` summed by school
     for that date. Report any difference with its cause (spec check 3).
  4. The mart's `ade_so_far` summed to region on a date equals membership days
     to date over school days to date, computed straight from the daily fact and
     calendar for that date (spec check 7).
  5. Every school and grade with `is_out_of_district = false` rows in the mart
     for 2026 has a targets row (spec check 8). The one known extra is the KIPP
     Miami Technical High grade 8 target row.
  6. Count students with 2 stints at one school in one year (the per-stint
     rounding note).
  7. `rg` the new models: only the roster selects a student name or student
     number (spec check 10).

  Hand the user spec checks 1, 4 and 5, which need a live PowerSchool search,
  Laz's draft query, or the unidentified Paterson flag.

- [ ] **Step 2: Lint**

  Run trunk check on every changed SQL and YAML file. Fix findings. Formatting
  is left to the commit hook.

- [ ] **Step 3: Ask about the mart-gap issues (A2)**

  3 new `rpt_` edges read a domain `int_` because no mart covers the entity:
  - `int_finance__ade_rules`
  - `int_finance__enrollment_targets`
  - `int_people__leadership_crosswalk`

  Ask the user with `AskUserQuestion`, for each: file a mart-gap issue now, or
  decline. Link each one filed in the PR body.

- [ ] **Step 4: Stage the new external for CI**

  The user must authorize this in the turn before you run it. Then, in its own
  Bash call:
  `uv run dbt run-operation stage_external_sources --args "select: google_sheets.src_google_sheets__finance__ade_rules" --target staging --project-dir $WT/src/dbt/kipptaf`

- [ ] **Step 5: Push and open the PR**

  `git -C $WT push -u origin anthonygwalters/feat/claude-enrollment-ade-models`.
  Open the PR with `mcp__github__create_pull_request`, with the body from
  `.github/pull_request_template.md` in plain language, and `Refs #6003` (never
  `Closes`; the issue outlives this PR). List these in Reviewer Notes:
  - the plan's decisions
  - the acceptance check results
  - that changing `int_students__student_enrollment_union` makes CI rebuild its
    children

  Then offer to watch CI and answer `claude-review`.
