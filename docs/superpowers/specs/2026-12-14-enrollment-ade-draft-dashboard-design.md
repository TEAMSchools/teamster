# Enrollment & ADE dashboard: draft for the 12/16 finance review

Refs #6003. Builds on
[`2026-10-19-enrollment-ade-data-model-design.md`](2026-10-19-enrollment-ade-data-model-design.md)
(cited below as "the data model design"), PR #6534 (the 4 Tableau views) and PR
#6729 (enrollment and ADE on the daily fact).

Source documents, on the project's shared drive:

- [Project charter](https://docs.google.com/document/d/1nk-UnTTVKsUdzKbvXvHmzXdk1b0OCevENDG7ID_dOy0/edit):
  scope, success measures, and the decision log.
- [Mockup deck](https://docs.google.com/presentation/d/114GOW3nvwgtCQAqtDgltXh3_a__z9KoAl3ZfGFn2iKo/edit):
  page layouts, revised after the 10/26 finance review.
- [Attrition memo](https://docs.google.com/document/d/1pXTTPmHh5wuaA3QSGERZ4sVhIcM-kktTThlk4lAWfok/edit)
  (11/3), with Susie Chu's sign-off comment and the back-test.

## Intent

Finance reviews a working draft of the Enrollment & ADE pages on Wednesday,
December 16, 2026. The pages are grafted onto the existing Ops Dashboard
workbook, where finance already looks for enrollment, rather than built as a
separate workbook. The date is fixed. The draft must show projected ADE after
attrition, because that was the condition of Susie Chu's 11/30 sign-off on the
attrition method: finance always sees current numbers, the projection before
attrition sits next to the projection after it, and a downloadable table shows
each region's monthly net change and the rate the projection used.

The draft uses test targets from the approved targets lookup sheet. Real values
replace them after finance approves the design.

## Goals

- A review copy of the Ops Dashboard workbook with the charter's pages added:
  Overview, Schools & grades, Trends and Definitions, plus Attrition detail.
- Projected ADE after attrition for Newark, Camden, Paterson and the network
  (the 3 New Jersey regions), and Miami's projected enrollment at its Survey 3
  week and at year end, using the method finance approved on 11/20 (data model
  design, section 2c).
- Miami's Survey 2, Survey 3 and funded average by school and grade.
- Test targets by school, grade and self-contained, from the lookup sheet.
- Anthony can merge every dbt change without an outside approval: files sit only
  under `src/dbt/kipptaf/models/extracts/` and
  `src/dbt/kipptaf/models/google/sheets/`.

## Non-goals

- Attrition as shared marts. That waits for the data model owner's sign-off
  after the review.
- Switching the live finance targets, or the Ops Dashboard's existing views, to
  the new sheet.
- Changing or retiring the Ops Dashboard's existing views (Enrollment Dashboard,
  Enrollment (Sch/Gr), Student Demographics, SPED, the 2 attrition reasons
  views, Recent Enrollment Changes).
- Miami grade from the state survey file. The draft takes each student's grade
  from their Focus enrollment during the survey week. The state file has a grade
  on every record, but the kippmiami survey pivot drops it, and carrying it
  through is a kippmiami change outside the folders Anthony can merge alone.
- The monthly snapshot, rounding, and a build-time column on the daily fact.
  These ship at launch or wait on finance.
- The FRESH comparison. It is out of this project, not deferred: the SIS and
  Finalsite comparison lives on the FRESH dashboard's QC worklist (data model
  design, revision 2026-11-03).
- Fixing the school calendars in PowerSchool (Asana: "Clean up past-year school
  calendars that count summer days as school days").

## Anti-goals

- Publishing to the production Ops Dashboard before launch, or changing anything
  its existing views read (`rpt_tableau__ops_dashboard`,
  `int_finance__enrollment_targets` and the finance targets sheet).
- An attrition figure without the before-attrition figure next to it.
- An attrition number finance cannot rebuild by hand from the downloadable
  table.
- Test targets that could be mistaken for real ones.

## Constraints

- Layer rules: a Tableau view (`rpt_`) may read marts and domain `int_` models.
  A domain `int_` may not read a mart (`scripts/check_dbt_standard.py`,
  `ALLOWED`). The attrition math needs the daily fact
  `fct_student_attendance_enrollment_daily`, a mart.
- Calendar defect: July counts as school days for Newark and Camden in 2023-24
  and 2024-25, and for Miami in 2023-24 through 2025-26 (21 to 23 days). These
  are the 3 prior years this year's attrition averages use. Paterson's 2022-23
  and 2023-24 calendars have extra June and August days.
- Miami data: the 2026-27 state survey file has not loaded (latest is 2025-26).
  The state file carries 1 school number for both Miami campuses. The reporting
  terms sheet holds Miami survey weeks (`type = 'FTE'`, FTE2 and FTE3) only for
  2023-24.
- History on the daily fact starts in 2004 (Newark), 2014 (Camden), 2018 (Miami)
  and 2023-24 (Paterson).
- Tableau reads every `rpt_` through an extract, so the views stay views.

## Approaches

### Where the attrition math lives

- Marts, as the data model design names them
  (`fct_enrollment_net_change_monthly`, `fct_enrollment_attrition_daily`). A
  mart may read the daily fact, so this is the clean home. It needs the data
  model owner's sign-off on grain and keys, and it sits outside the folders
  Anthony can merge alone.
- A domain `int_` in `extracts/tableau/intermediate/`. Ruled out: it would read
  a mart, which the layer check fails.
- Inside the attrition view itself. A view may read the daily fact, and the file
  sits in `extracts/`. The cost: these views are meant to be thin, and this one
  carries the whole method.

Picked: inside the view, for the draft. The math moves into marts after the
review, with the data model owner's sign-off.

### How the draft gets its data

Merge before Wednesday, or point the draft at a personal dev build. Picked:
merge. Anthony can merge changes in `extracts/` and `google/sheets/`, and merged
views refresh on the normal schedule instead of freezing.

### Targets

The live finance targets (no self-contained split, nothing new to build), or a
new source over the lookup sheet. Picked: the lookup sheet, so the draft shows
the approved layout with self-contained targets.

### Miami school and grade

Extend the kippmiami survey pivot with the state file's school and grade (data
model design, section 6), or take both from the student's Focus enrollment
during the survey week. Picked: Focus. The state file's 1 school number covers
both campuses, so school must come from Focus either way, and the kippmiami
change sits outside the folders Anthony can merge alone.

### How the workbook gets built

- A new Enrollment & ADE workbook, with the old Ops Dashboard enrollment views
  turned into a page that links to it (data model design, section 10). Finance
  would have to learn a second place to look, and every workbook-level piece
  (row-level security, refresh schedule, exposure, permissions) would be built
  again.
- Graft the new pages onto the existing Ops Dashboard workbook. Finance already
  uses it, it already has row-level security, an hourly refresh, an exposure and
  permissions, and the `tableau-workbook-xml` skill edits existing workbooks,
  which is what it is built for. The new pages sit next to the old enrollment
  views until those retire.

Picked by Anthony: graft onto the Ops Dashboard. This replaces the separate
workbook in the data model design, section 10.

## Design

### 1. Attrition view (`rpt_tableau__enrollment_attrition`)

Grain: region × as-of date × month. Regions are Newark, Camden, Paterson and
Miami. Tableau sums the 3 New Jersey regions for the network figure. As-of dates
are every school day in the trend years (academic year 4 years back through this
year, matching `rpt_tableau__enrollment_ade_daily`). Months are the school
months of the as-of date's academic year.

Reads `fct_student_attendance_enrollment_daily`, `dim_locations`, `dim_regions`,
`dim_dates` as needed, and `int_finance__ade_rules` for each region's
`full_year_credit_date`.

The method, from the data model design section 2c, with the July rule added:

- Month-end headcount: students enrolled (`is_enrolled`) on each school's own
  last school day of the month, counted once per region. In the as-of date's
  month, the as-of date stands in for the month end.
- School months: July is never a school month. A month has a net change only
  when the month before it is a school month of the same academic year, so each
  year's first school month has none. The July rule also settles the data model
  design's warning about Miami's August records: with July dropped, Miami's
  August-to-September changes for 2023-24 through 2025-26 fall within 8
  students.
- Net change rate: this month's headcount minus last month's, divided by last
  month's. A student who moves schools inside a region does not count. A school
  joins a region's count from its second school month, so a school that opens in
  September does not read as September growth: both months' headcounts sum over
  the same schools, those with school days in both months.
- Rate used for each remaining month, as of date D:
  - Before January 1: the region's average rate for that calendar month over the
    3 prior academic years, using the years that have a rate. The pandemic years
    stay in, as in the method finance approved: the memo's back-test of 2023-24
    already averaged over 2020-21. Trends notes that the oldest year's
    projection line leans on 2019-20 and 2020-21.
  - From January 1: the average of the region's rates for the last 3 complete
    months of this year, used for every remaining month.
  - Paterson: the same rules over the pooled New Jersey series, meaning the 3
    regions' net changes summed and divided by their summed prior month-end
    headcount.
- Expected change (students): rate used × the region's headcount on D. The month
  containing D counts in proportion to its school days left after D.
- Weight: the share of the year's school days left after the month's middle
  school day. For the month containing D, the middle of its school days left
  after D, since the memo values a lost student by the school days left after
  they leave.
- Expected ADE change: expected change × weight. Camden's expected changes after
  its `full_year_credit_date` count zero. The month containing the date counts
  only its school days on or before the date.
- Miami is in students, not ADE: projected enrollment at the Survey 3 week
  (headcount on D plus expected changes through the FTE3 window's end date, from
  the reporting terms sheet) and at year end (plus every remaining month).
- Each as-of date uses only rates known on that date, so Trends shows the
  projection as it looked then. Past dates are rebuilt from today's records.

Columns, at minimum: the key, academic year, as-of date, region, month start,
month-end school day, whether the month is complete as of D, month-end
headcount, prior month-end headcount, actual net change and rate, the same
month's 3-year average rate, rate used, headcount on D, expected change, weight,
expected ADE change (blank for Miami), and Miami's 2 projected enrollments.

Projected ADE after attrition (New Jersey) is projected ADE before attrition,
summed to region from `rpt_tableau__enrollment_ade_daily`, plus the sum of the
expected ADE changes for D. Tableau relates the 2 views on region and date and
does the addition, so neither view repeats the other's math.

The downloadable table is this view filtered to 1 as-of date: by region and
month, headcount, actual net change, the 3-year average and the rate used.

The view holds aggregates only. No student-level column, so no PII tags.

### 2. ADE view July fix (`rpt_tableau__enrollment_ade_daily`)

Apply the same July rule to the existing view's school-day counts and
membership: July days never count as school days. This corrects past-year ADE on
Trends (about 10% low today for the affected schools) without waiting for the
PowerSchool cleanup. Current-year numbers do not change, because 2026-27 has no
July school days. Paterson's extra June and August days stay, with a caveat on
Trends.

### 3. Miami surveys

`int_tableau__miami_fte_surveys` (`extracts/tableau/intermediate/`): 1 row per
student × academic year × survey (2 and 3) with capped FTE, school and grade.
This is the interface model the data model design section 6 calls for: when the
Focus export replaces the state files, only this model's inputs change.

- FTE: `survey_2` and `survey_3` from `int_fldoe__fte_pivot`, joined to students
  on state student number as `int_students__student_enrollments` does.
- School and grade: the student's Miami stint active during that survey's window
  (reporting terms sheet, `type = 'FTE'`, names FTE2 and FTE3, Miami rows). A
  survey year with no window row gets no school, so the gap shows rather than
  guessing.
- Student-level, so tag its student columns per `.claude/rules/ferpa-pii.md`.

`rpt_tableau__miami_fte_surveys`: academic year × school × grade × survey, with
students counted and FTE summed. The funded average is FTE summed across both
surveys in Tableau (`fte_capped` tops out at 0.5 per survey). Never average FTE
values.

Before a survey's file loads, that survey shows no number, and finance watches
Focus headcount on the totals view.

Prerequisite (a sheet edit, confirmed before writing): FTE2 and FTE3 rows on the
reporting terms sheet for every survey year on file and for 2026-27, from the
survey weeks the Florida Department of Education publishes.

### 4. Test targets

- Source: a new `sources-external.yml` entry over the lookup sheet
  (`1-gPNVOq-_Jur2wKN2OdajKkrqaGoszKfii2KlcR9FJQ`, tab "Enrollment Targets",
  columns A to O), with a new named range and declared `columns:`. The sheet
  must be shared with the BigQuery connection's service account first (confirmed
  before sharing).
- Staging model: casts and renames; `Self Contained` (TRUE or FALSE) becomes
  `is_self_contained`; fiscal year 2027 becomes academic year 2026; drop the
  sheet's empty rows.
- `int_tableau__enrollment_targets` (`extracts/tableau/intermediate/`): maps
  school ids to locations through `int_students__schools`, as
  `int_finance__enrollment_targets` does. Takes the lookup sheet's rows for the
  years it covers and `int_finance__enrollment_targets` for earlier years
  (self-contained false), so past-year targets stay.
- `rpt_tableau__enrollment_targets` reads the new `int_` and uses the real
  `is_self_contained`, which resolves its `TODO(#6003)`. Grain: academic year ×
  location × grade × self-contained.
- The Ops Dashboard keeps reading `int_finance__enrollment_targets` unchanged.

### 5. Data freshness

The draft shows Tableau's extract refresh time as "Data updated". A build-time
column on the daily fact replaces it at launch.

The review copy is not in `models/exposures/tableau.yml`, so Dagster does not
refresh it. Its data is as of Anthony's last refresh in Desktop, which he runs
before the review.

### 6. Workbook

Pages follow the charter and the mockup deck, with the deck's later cuts
applied: no "ADE so far" tile, no FRESH column, no Reconciliation tab.

- Overview: tiles for enrolled today, projected ADE, projected ADE after
  attrition (New Jersey), target ADE and students needed; a by-region table with
  projected ADE before and after attrition side by side; Miami's survey counts
  and its Survey 3 and year-end projections.
- Students needed: the ADE gap to target divided by the share of the year's
  school days left, meaning how many students would have to enroll on the as-of
  date to close the gap (the mockup's 37 ADE short becomes 44 students). Shown
  twice for New Jersey: against projected ADE, and against projected ADE after
  attrition. Miami shows the first only.
- Schools & grades: the schools and grades table with goal color bands, the
  schools or schools-and-grades toggle, IEP, English learner, free and reduced
  lunch and 504 columns, and click-through to the roster. Bands, as a share of
  goal: below 95%, 95 to 98%, on goal at 99 to 101%, 102 to 105%, above 105%.
  Colors turn off when a student-group filter is on, since goals cover all
  students.
- Trends: this year against last year, the projection as it looked on past
  dates, and finance's 2 rules of thumb.
- Definitions: the method, the rules sheet notes, and the draft caveats.
- Attrition detail: the downloadable region × month table, on its own sheet so
  finance can download it.
- Filters and as-of presets as in the mockup (Today, Oct 15, Mar 15, All year).
- Draft caveats shown on the pages they affect: targets are test values; 504
  data is incomplete; self-contained status is moving to IEP program codes;
  rounding is pending; Miami grade comes from Focus; Paterson's past calendars
  have extra days.
- Page names start with a shared prefix, so the new pages read as one group in
  the Ops Dashboard's tab strip and never collide with an existing sheet name.

#### Build method

The base is a review copy of the production Ops Dashboard. The production
workbook is not touched before launch.

Anthony's part, in Desktop, on a downloaded copy of the Ops Dashboard:

- Add the new views as extract data sources, related rather than joined: totals
  (`rpt_tableau__enrollment_ade_daily`) to targets on academic year, location,
  grade and `is_target_self_contained` to `is_self_contained`; the attrition
  view on region and date. The 4 views on `main` go in first. The attrition and
  Miami survey views join once the dbt PR merges, added in Desktop, because
  adding a data source by editing XML is unproven.
- Put the same row-level security on the roster as the workbook's existing data
  source uses.
- Add one rough worksheet for each kind the pages need (a number tile, a table
  with color bands, a line over dates, a dot plot) on the new data sources.
  Claude clones new sheets from these, since a worksheet written from nothing in
  XML misses elements Desktop requires.
- Add an empty dashboard for each new page, at a fixed size.
- Publish it as `ZZ-REVIEW Ops Dashboard <date>` to the review project,
  `GPA-monitor-temp` (under TEMP-Walters, id
  `c74d8e08-b856-4430-a759-ebacb061e376`), and give finance view permission on
  the workbook. The project's permissions are managed by its owner, Anthony.

Claude then follows the `tableau-workbook-xml` loop for every change: pull,
assertion first, edit, both checkers, repack, publish to the review project
under the `ZZ-REVIEW` name, render and look. The existing views are left as they
are and are checked against the production render after each publish. Nothing
publishes to the Production project.

Each publish from the loop drops the embedded credentials, so the review copy's
data stays as of Anthony's last Desktop refresh. The last step is Anthony's:
open the final `.twbx` in Desktop, which is also the only real check that
Desktop accepts the file, refresh the extracts, and publish it with credentials
embedded.

### 7. Tests

All tests on the views and new `int_` models run at `error`:

- A grain test on every new model, and on the targets view at its new grain.
- Unit tests on `rpt_tableau__enrollment_attrition`: the January switch, the
  Camden credit-date cutoff, the pooled Paterson rate, the July and first-month
  rule, and the current month's proration.
- A unit test on the ADE view's July rule.
- A unit test on `int_tableau__miami_fte_surveys` for a student who changes
  campuses between surveys.

### 8. Acceptance checks

One-time checks during the build:

1. Month-end headcounts match distinct enrolled students on the daily fact for
   sample regions and months.
2. Projections as of November 1, January 1 and March 1, Newark and Camden,
   2023-24 to 2025-26, land near the memo's back-test: an average miss of about
   10, 10 and 5 ADE. The memo valued losses with finance's 1.0-to-0.1 monthly
   weights, not exact school days, so small differences are expected and get
   explained.
3. Miami survey counts by school sum to the state file's totals for every year
   on file.
4. Test targets by region sum to the lookup sheet's totals.
5. Current-year ADE is unchanged by the July fix; past-year ADE moves only for
   the schools the calendar defect affects.

## After the review

Tracked, not built here:

- Attrition math into marts, with the data model owner's sign-off. The build PR
  links an issue for the missing mart (rule A2), filed with Anthony's OK.
- Live targets onto the new sheet layout (`int_finance__enrollment_targets`,
  which the Ops Dashboard reads).
- Miami grade from the state file (kippmiami `int_fldoe__fte_pivot`).
- Build-time column on the daily fact, monthly snapshot, rounding.
- Calendar cleanup in PowerSchool (the Asana task).
- Launch: publish the new pages to the production Ops Dashboard, add the new
  views to the `ops_dashboard` exposure's `depends_on`, and set a date to retire
  the Enrollment Dashboard and Enrollment (Sch/Gr) views.
- Refresh cost at launch: the Ops Dashboard refreshes hourly, and a workbook
  refresh pulls every extract in it, so the new views would refresh hourly
  though the daily fact rebuilds twice a day. The ADE view alone reads about 1.5
  to 1.8 GB per pull, about 40 GB a day at hourly. Decide at launch whether to
  accept that or move the new pages onto a published data source with its own
  schedule.

## Left to the builder

- Model and column names within repo conventions, and the targets source and
  named range names.
- The region's school days for the weight. Default: compute the share per school
  and average it, weighting each school by its headcount on the as-of date.
- How the month-end count picks each school's last school day in June, when
  schools end on different dates.
- Tableau layout within the mockup's structure, and how the as-of presets
  resolve to school days.

## Revision 2026-12-22: any school day as the as-of date

Section 6 listed only the mockup's 4 as-of presets. The data model design's
goal, which finance reviewed, is that any school day can be the as-of date, with
Today, Oct 15, Mar 15 and All year as presets, and the mockup's Overview
promises its figures "on any day". This spec dropped that by omission, not by
decision. Restored:

- The As of control gains a fifth choice, "Pick a date", which reads a new Date
  control. Each school counts as of its latest school day on or before the date,
  as with the presets.
- The School year control stays in charge. A date before the selected year's
  first school day moves to that day; a date after the year's latest data date
  moves to that date. Page titles show the date used.
- The rule covers the Overview, Schools & grades and its roster (capped at
  today, as the presets are), and Attrition detail, whose expected attrition
  uses each region's latest attrition day on or before the date. Trends has no
  as-of date.
- Not in this revision, and listed for finance: the mockup's Survey 2 and Survey
  3 weeks as Miami presets, and "anyone enrolled this year" as the meaning of
  All year. The mockup's 1st of each month is covered by any date.
- Changed by the build's final review (same day): the roster has no school
  calendar, so for it a date outside the year moves to each school's own first
  or last enrollment date, as All year already does for past years. The
  network's first and last dates belong to one region and emptied the other
  regions' lists.
- Changed at hand-over (same day, Anthony's call on a review finding): when a
  picked date moves into the school year, the title adds "(moved into school
  year)" after the date used. Otherwise the move showed only as an unexpected
  date in the title.
