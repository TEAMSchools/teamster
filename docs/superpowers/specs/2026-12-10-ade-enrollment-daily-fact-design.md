# Average daily enrollment on the daily attendance and enrollment fact

Issue: #6720. Replaces `fct_enrollment_ade_daily` from PR #6534 (review:
<https://github.com/TEAMSchools/teamster/pull/6534#pullrequestreview-6283997360>).
Refs #6003.

## Intent

The Enrollment & ADE dashboard needs average daily enrollment (ADE) for every
school. PR #6534 built a new fact for it, keyed on the dashboard's 10 filters.
Charlie, as data model owner, decided against that fact. A filter key breaks on
every new filter, many of its rows describe 1 student, and most of its numbers
are sums the existing daily fact already supports.

`fct_student_attendance_enrollment_daily` already holds 1 row per student per
calendar day of each stint, with `membership_value`. Daily enrollment, ADE so
far and projected ADE are sums over it. What it cannot hold today is Camden's
full-year credit. Under that rule, a student enrolled on the region's credit
date (April 30) counts 1 membership day on every later school day, even after
leaving. The fact has no row for a student after they leave, so the credit has
nowhere to go.

This change gives the fact those rows. #6534 then drops its own fact and builds
its Tableau views on this one.

## Goals

- Each stint's rows continue after its last enrolled day, so post-exit days
  exist for the credit.
- An `is_enrolled` flag tells enrolled days from post-exit days.
- An `is_full_year_credited` flag carries Camden's full-year credit.
- Every existing number stays the same for enrolled students: Cube measures, the
  periods fact, and attendance rates.
- The rules sheet and its models land here, so this PR merges before #6534.
- `resident_district_code` moves here from #6534.

## Non-goals

- ADE measures in Cube. #6534's Tableau views compute ADE. A Cube ADE measure
  can follow once a consumer asks for it.
- Rounding. Every rules-sheet row says `none` and `pending`.
- Point-in-time status (counting each day under that day's status). That waits
  on Finance (question 1 on #6534).
- Rows before a stint's first day.

## Anti-goals

- A count that changes for enrolled students. If `count_students`, a rate or a
  periods-fact row moves for anyone enrolled on that day, the change is wrong.
- 2 rows for 1 student on 1 day in 1 region. The fact's primary key forbids it.
- Attendance or status values on a day the student was not enrolled.

## Constraints

- `student_day_key` hashes `student_number`, `_dbt_source_project` and
  `calendardate`. The fact is 1 row per student per day per region, not per
  stint. Post-exit rows must stop before the student's next stint in the same
  region, or the key collides.
- The academic-year clamp on each stint's window stays (`kipptaf/CLAUDE.md`).
- `fct_student_attendance_enrollment_periods` reads
  `int_students__enrollment_daily` for identity and the fact for values. Both
  must agree on which days exist.
- A domain `int_` cannot read marts, so it cannot map a region name through
  `dim_regions`. The rules sheet keys on region name (`Newark`, `Camden`,
  `Paterson`, `Miami`).
- The fact is a table, partitioned by month, on cron `0 6,15 * * *`. Post-exit
  rows add about 4 to 5% per year: about 610,000 rows across AY2022 to AY2026,
  measured on prod.

## Approaches

1. **Rows in the `int_`, credit in the fact (chosen).**
   `int_students__enrollment_daily` extends each window and sets `is_enrolled`.
   The fact blanks post-exit attendance and computes the credit, reaching the
   region through `dim_locations` and `dim_regions`. Charlie picked this.
2. **Everything in the `int_`.** It keeps the fact thin, but the `int_` would
   need its own region-name mapping, duplicating `dim_regions`. Dropped.
3. **Rows extended in the fact only.** It leaves the `int_` alone, but the
   periods fact's identity read and the fact would then disagree on which days
   exist. Dropped.

Also decided: post-exit rows run until the student's next stint in the same
region begins, not to year end for every stint. Uncapped rows would collide on
the primary key.

## Design

### Rows: `int_students__enrollment_daily`

- `window_end` becomes the earliest of these:
  - the day before the student's next stint in the same `_dbt_source_project`
    and academic year, by `entrydate`
  - the school's last in-session day of the year
  - today
- Keep the existing `stint_last_day`.
- Add `is_enrolled`:
  `calendardate <= coalesce(stint_last_day, year_last_in_session)`. It is true
  on the stint's own days, exactly the rows that exist today.
- The next-stint lookup is a `lead(entrydate)` over student, project and
  academic year, in `stint_bounds`. Overlapping stints are already clipped
  upstream, so the next entry is always after the current last day.
- No-show stints (`stint_last_day < entrydate`, which PowerSchool produces for a
  student who never attended or a stint clipped to nothing) stay out of both the
  extension and the next-stint lookup. They produce no rows today and keep
  producing none, and they never cap the stint before them. Excluding them also
  removes same-`entrydate` ties from the `lead()`, which could otherwise cap a
  real stint to nothing. Builder: confirm on prod that no 2 non-no-show stints
  share an `entrydate` in one student, project and year. If any do, stop and
  report. (Design call made by Claude, not yet reviewed by Charlie.)
- `membershipvalue` on this model stays as is. The fact gates it (below).
- The uniqueness test (`student_number`, `_dbt_source_project`, `academic_year`,
  `entrydate`, `calendardate`) still holds.

### Gating and credit: `fct_student_attendance_enrollment_daily`

- Carry `is_enrolled` through.
- On a post-exit row:
  - `membership_value = 0`, even if an attendance row exists. Around the Focus
    cutover, an attendance record can land just outside a stint's dates, and the
    fact takes membership from it today.
  - `attendance_value`, `attendance_code`, `present_weight`,
    `attendance_category` and the `is_*` attendance flags are null.
  - `n_membership_days_ytd`, `n_present_days_ytd`, `ada_tier`,
    `is_chronically_absent`, `is_truant` and `n_absent_days_rolling_90` are
    null. With those null, `count_students_measured`, `count_chronically_absent`
    and `count_truants` exclude the row with no change to their filters. The
    `(ada_tier is null) = (is_truant is null)` test still holds.
  - The running windows still read the post-exit row, which contributes 0. A
    student who changes schools within the region keeps one running total, as
    today.
- Credit:
  - Join `location_key` → `dim_locations` → `dim_regions` →
    `int_finance__ade_rules` on region `name` and `academic_year`, for
    `full_year_credit_date`.
  - `has_full_year_credit`:
    `logical_or(is_enrolled and calendardate = full_year_credit_date)` over
    student, project and academic year, ordered by date, from the start to the
    current row. Calendar rows include break days, so the credit date always has
    a row for a stint that covers it.
  - Publish `is_full_year_credited` (bool):
    `not is_enrolled and has_full_year_credit`. It is true on every post-exit
    row the credit covers, break days included, and false everywhere else, never
    null. `has_full_year_credit` itself stays internal.
  - No credited-membership number column. A credited membership day is
    `is_full_year_credited and is_in_session_day`, read from the same row, so
    the mart rule against derivable columns leaves it out. Charlie decided this.
  - The flag also tells projected ADE who counts through year end on any date, a
    break day included: a student counts if `is_enrolled` or
    `is_full_year_credited` on that date.
  - `is_enrolled` stays false on credited rows. The credit is an ADE counting
    rule, not enrollment, so headcounts and attendance never see it.
  - The credit lands on whichever stint's post-exit row owns the day. With
    capped rows, a student who leaves a credited stint, joins another Camden
    school and leaves again gets the credit at the later school. Region and
    network totals are unchanged. Finance question 2 on #6534 can change this.
- ADE membership on a day is
  `membership_value + if(is_full_year_credited and is_in_session_day, 1, 0)`.
  The column descriptions say so. #6534's Tableau views are the reader of
  `is_full_year_credited`.

### Consumers

- Cube `student_attendance_enrollment_daily`: `count_students` gets the filter
  `{CUBE}.is_enrolled`. Every other measure already filters on
  `membership_value` or a column that is null after exit. Ship in the same PR.
- Cube also exposes `is_enrolled` as a dimension on the cube and on
  `student_attendance_enrollment_daily_view`. A dimension-only query (a list of
  students at a school on a date) would otherwise return leavers with no way to
  filter them out. Update the view description ("one row per student per
  calendar day they were enrolled") and the point-in-time headcount note in
  `.claude/rules/cube-authoring.md`. (Design call made by Claude, not yet
  reviewed by Charlie.)
- `fct_student_attendance_enrollment_periods`: no change. Period anchors are
  `membership_value = 1` days, so a post-exit row never becomes a period end,
  and a bucket with only post-exit rows produces no row. Its 5 unit tests prove
  it.
- `kipptaf/CLAUDE.md` says the fact "carries a row for every calendar day inside
  a stint." Update it to describe post-exit rows and `is_enrolled`. Do the same
  in the fact's description and the Cube `count_students` description.
- `docs/reference/marts-data-models.md` is generated by
  `scripts/generate_marts_reference.py`. Regenerate it if the output changes. No
  foreign key changes, so only column lists, if any, move.

### Rules sheet, moved from #6534

Bring these over from #6534's head (`abba8358c3`):

- the `src_google_sheets__finance__ade_rules` entry in
  `google/sheets/sources-external.yml`
- `stg_google_sheets__finance__ade_rules` (.sql, .yml), with every sheet column
  so the contract matches the sheet
- `int_finance__ade_rules` (.sql, .yml), selecting `region`, `academic_year`,
  `self_contained_handling`, `full_year_credit_date` and `notes`. It drops
  `rounding_rule`, `rounding_status` and `status_as_of_rule`, which nothing
  reads.

Run `stage_external_sources --target staging` for the new source before CI.
Charlie runs it, since it is a shared write.

### `resident_district_code`, moved from #6534

Bring over #6534's `districtcoderesident_stint` on
`int_students__student_enrollments` and `resident_district_code` on
`dim_student_enrollments`, unchanged, with their YAML and unit-test fixture
updates.

### Tests

- Unit tests on `int_students__enrollment_daily`:
  - a leaver's rows run to the school's last day, with `is_enrolled` false after
    the last enrolled day
  - a student with a second stint in the same region stops 1 day before it
  - a stint in another region does not cap the first
- Unit tests on the fact:
  - a post-exit day with a stray attendance row gets 0 membership and null
    attendance
  - status and year-to-date columns are null after exit
  - `is_full_year_credited` is true on every post-exit row after a stint that
    covered the credit date, break days included, and false for a stint that
    ended before the credit date
  - `is_full_year_credited` is false on every enrolled row
  - the flag moves to the later stint's rows when the student re-enrolls in the
    region and leaves again
- Existing unit tests on all 3 models keep passing with unchanged expected
  output. Update their fixtures for the new columns only.
- Rules-sheet tests land at `warn`, plus a coverage test (every region × every
  year in the 5-year window has a row). They become `error` gates only if
  Finance asks for a paused refresh (question 3 on #6534). The coverage test
  carries `tags: [google_sheet]` and `meta.dagster.ref` to the staging model.
  Its description names the owner: the data model owner (Charlie). A missing
  Camden row silently drops the credit.
- Set the uniqueness test on `int_students__student_enrollments` to `error`.
- The fact's `student_day_key` uniqueness test is the guard against the capping
  logic overlapping.

### Acceptance

- For every date in AY2022 to AY2026, the following match prod per school:
  `count(distinct student) where is_enrolled`, `sum(membership_value)` and the
  attendance rates.
- `fct_student_attendance_enrollment_periods` row count and values match prod.
- New rows about equal the measured 610,000 (± the days elapsed since).
- Camden has credited school days
  (`is_full_year_credited and is_in_session_day`) in AY2022 to AY2025. No other
  region has any `is_full_year_credited` row.

## Left to the builder

- CTE layout and exact column order (S6/S7).
- Whether `has_full_year_credit` is computed in the `running` CTE or its own.
- Unit-test fixture shapes.
- Whether the `dim_locations` and `dim_regions` joins push the fact past
  BigQuery's "query is too complex" limit. #6534 hit it on view-heavy reads. If
  so, map the region through `int_students__schools` or another domain `int_`
  that already carries the region name, and record the change here.
