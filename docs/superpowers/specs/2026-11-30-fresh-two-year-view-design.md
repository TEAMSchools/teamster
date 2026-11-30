# FRESH dashboard: current and next enrollment year

Refs [#6506](https://github.com/TEAMSchools/teamster/issues/6506).

## Intent

FRESH shows one enrollment year. From January to April, schools fill open seats
for this year while they enroll students for next year. School ops and SRE need
both counts, clearly apart: how many seats are filled for this year, and how
many for next year.

The SRE stakeholder asked for this on 2026-10-27. Progress to Goals is the tab
that has to be right. A final draft is reviewed the week of 2026-12-07,
production follows by the end of the next week, and schools need the next-year
view by January.

## Goals

- FRESH shows two enrollment years: the recruitment year
  (`var("finalsite_recruitment_year")`, 2026 today) and the year after it. The
  window always covers those two years and slides when the var is bumped.
- Progress to Goals, SRE Team and School Ops Team follow one year selector. It
  defaults to the current year, and each tab's header names the selected year.
- The Landing Page stays on the current year. Its data quality flags and its
  Finalsite vs SIS snapshot need a year the SIS has.
- Current-year numbers do not change. Every 2026 row of the three
  `rpt_tableau__fresh_dashboard_*` models matches prod before release.

## Non-goals

- Year-over-year comparison. SRE pulls that from Finalsite.
- New FRESH features, new goals, or fixes to the items under _Known issues, need
  to fix_ in `docs/models/fresh-dashboard-data-model.md`.
- A new Finalsite pipeline, or any change to the Finalsite ingestion.
- Reconciling goal values against SRE's workbook. Next-year goals arrive through
  the existing sheet handoff.

## Anti-goals

- A view where the two years add together. A count that mixes 2026-27 and
  2027-28 students is worse than no next-year view.
- A reader who cannot tell which year a tab is showing.
- A production window in which the workbook has no year logic but its data
  already holds two years.

## How it works today

Read `docs/models/fresh-dashboard-data-model.md` first. What matters here:

- Every FRESH model filters to `var("finalsite_recruitment_year")`. The sites
  are `int_tableau__fresh_enrollment_scaffold`,
  `int_tableau__finalsite_student_scaffold`,
  `rpt_tableau__fresh_dashboard_progress_to_goals`,
  `rpt_tableau__fresh_dashboard_qc`, and
  `test_int_finalsite__status_order_matches_crosswalk_ranking`.
- Finalsite already sends next-year records. Rows with
  `enrollment_academic_year = 2027` arrive in the `2026_27` status report
  partition. No `finalsite_enrollment_id` appears under both 2026 and 2027, so
  the year split is clean at the record level.
- The status crosswalk holds one year, keyed by `_dagster_partition_key` (the
  export file). `latest_status_calc` joins it on the partition key, which
  matches 2027 rows in the `2026_27` file. The `Current` branch of `roster`
  joins `r.enrollment_academic_year = u.file_year`, which drops every 2027
  `Current` row. Progress to Goals reads `Current` rows (`Enrolled`,
  `Enrollment In Progress`), so this blocks it.
- `stg_google_sheets__finalsite__goals` holds 2026 rows only.
- The workbook (LSID `0decd81d-f1c0-464a-bf2f-3546af11d47c`) has four dashboards
  and 18 worksheets over four embedded extracts:

  | Dashboard         | Data sources                        |
  | ----------------- | ----------------------------------- |
  | Landing Page      | aggregated, qc, progress_to_goals   |
  | Progress to Goals | progress_to_goals, student scaffold |
  | SRE Team          | aggregated, student scaffold        |
  | School Ops Team   | aggregated                          |

  "Student scaffold" is `int_tableau__finalsite_student_scaffold`, read
  directly. Almost no sheet filters on year, because the data has only ever held
  one. `2026-27` is typed into two dashboard text zones on Progress to Goals,
  into worksheet titles, and into a few filter members. Each dashboard has a
  `... - Title` worksheet that carries its header.

## Approaches

1. **One set of models, one year selector (chosen).** The existing models emit
   both years and the workbook picks one. Smallest build; the yearly rollover
   stays a one-line var bump. Risk: a reader on the wrong year, which the header
   has to prevent.
2. **One set of models, separate next-year tabs.** Hardest to misread, but it
   doubles the worksheets and every later fix is made twice.
3. **Separate next-year models and tabs.** Nothing touches current-year numbers,
   but all logic is duplicated in dbt and Tableau and drifts. Rejected.

The stakeholder asked for a year box and wants no FRESH work beyond new-year
data, so approach 1 fits.

## Design: dbt

The window is two years: `var("finalsite_recruitment_year")` and that value plus
one. Nothing else defines it. No new var.

### When the window slides

The rollover rule changes. Today the guide says to bump the var after 15 March,
once SRE says its cycle has advanced; that bump existed so SRE could see next
year's recruitment. The window now shows next year without it, and a March bump
would drop the current year's open-seat counts in the middle of backfill season.
The new rule: bump `finalsite_recruitment_year` when SRE confirms it no longer
needs the ending year, and never before the school year ends. Expect that to be
around 1 July, when each SIS rolls over and the Landing Page's SIS checks line
up with the dashboard's current year again. SRE still decides; the var is not
tied to `current_academic_year`. Rewrite the timing in
`docs/models/fresh-dashboard-data-model.md` and in the `fresh-dashboard` skill's
rollover reference to say so. The owner decided this on 2026-11-30. Whether SRE
needs the ending year after June is a question for the stakeholder review.

### `int_tableau__fresh_enrollment_scaffold`

- Emit the SIS spine once per window year. Next year's rows reuse this year's
  schools and grades: that is the best available guess before anyone is
  enrolled.
- `finalsite_new` runs per window year, reading Finalsite keys for that year.
  Its gate stays the same comparison, applied per year:
  `enrollment_academic_year != var("current_academic_year")`. Today that keeps
  the gate closed for 2026, exactly as now, and open for 2027.
- The `-9` school totals and the `schoolid = 0` region rollups already carry the
  year, so they follow.

### `int_tableau__finalsite_student_scaffold`

- Read both window years from `int_finalsite__status_report_unpivot`.
- Pick one export file per enrollment year. A year's home file is the partition
  whose `file_year` equals the enrollment year. Read a year from its home file
  when that partition holds rows; otherwise read it from the recruitment year's
  file. Today that means 2026 from `2026_27`, as now, and 2027 from `2026_27`
  until a `2027_28` file loads.

  Why: the home file is the complete one. Every 2026 record is in `2026_27`,
  while `2025_26` holds only the 2026 records that existed before September. So
  once Finalsite starts a `2027_28` file, new next-year records will most likely
  appear only there. Dagster already defines the `2027_28` partition; last
  cycle's new file first loaded in late February.

- The crosswalk no longer decides which file is read. Join it on
  `enrollment_type` and `detailed_status` only, in both `latest_status_calc` and
  the `Current` branch of `roster`. The crosswalk holds one year, so the join
  cannot fan out, and the single-year test guards that. For 2026 rows the result
  is the same as today's partition-key join.
- Scope both branches of `enrollment_lookup` to the window. Next-year SIS
  columns are NULL until each SIS rolls over; this is the existing documented
  behavior.
- Build the first-day-of-school date from each row's `enrollment_academic_year`,
  not from the var.

### Goals

- `int_tableau__fresh_goals_scaffold` already joins goals to the spine on year,
  so next-year funnel goals appear once the sheet has them.
- `rpt_tableau__fresh_dashboard_progress_to_goals` filters
  `int_google_sheets__finalsite__goals_pivot` to the window instead of the one
  year.
- Next-year goal rows are pasted into the Finalsite goals sheet through the
  handoff in the `fresh-dashboard` skill. Until then next-year goal cells are
  blank. That is expected and is not part of this change.

### `rpt_tableau__fresh_dashboard_aggregated`

Follows its two scaffolds. Check every student join carries
`enrollment_academic_year`, including the conversion numerator join, so a
next-year student cannot land on a current-year goal row.

### `rpt_tableau__fresh_dashboard_qc`

Stays current-year. Filter its student roster to
`var("finalsite_recruitment_year")`, since the student scaffold now holds two
years. A next-year student must never raise a flag.

### Tests and docs

- Uniqueness tests on the five models keep passing with the year in the key. Add
  the year to any key that lacks it.
- Add a test that each of the three `rpt_` models and both scaffolds holds
  exactly the window years and no others.
- `test_stg_google_sheets__finalsite__status_crosswalk_single_year` stays. The
  crosswalk is still one year.
- Update the properties descriptions that say "scoped to the recruitment year",
  `docs/models/fresh-dashboard-data-model.md` (the year section, the caveats,
  the rollover steps, and the open question on multi-year reporting), and the
  `fresh-dashboard` skill's rollover reference.

### Proving current-year numbers did not change

Before the PR is ready, build the five models in dev and compare each `rpt_`
model's `academic_year = 2026` rows with prod: row count, plus a count of
distinct full-row hashes. Any difference is a defect in this change, not an
accepted side effect. Report the comparison in the PR.

## Design: Tableau

All workbook work follows the `tableau-workbook-xml` skill: fresh pull, checkers
on every edit, a `ZZ-REVIEW` copy in a non-production project, render and look.

### The year selector

- One parameter, `Enrollment Year`, with two values: `Current year` (default)
  and `Next year`. A parameter, not a filter, because three data sources need it
  and the workbook already uses parameters this way.
- Each data source gets one calculated field that labels a row `Current year`
  when its year equals the lowest year in that data source, and `Next year`
  otherwise. Nothing in the workbook names a literal year, so the rollover needs
  no workbook edit. It also means the workbook is safe on one-year data: every
  row is `Current year`.
- Every worksheet on Progress to Goals, SRE Team and School Ops Team filters
  that field to the parameter. Every Landing Page worksheet on the aggregated or
  progress_to_goals source filters it to `Current year`, fixed.
- The parameter control sits with the existing filters on the three tabs.

### Showing the year

- Each tab's `... - Title` worksheet names the selected year in its header text,
  for example "enrollment year 2027-28". Compute the label from the parameter
  and the data source's lowest year, and do not filter the title sheet by year.
  A label read from filtered rows would go blank whenever the selected year has
  no rows, which is the normal state for next year on School Ops Team until
  next-year funnel goals exist. Dynamic text goes on worksheet titles only;
  dashboard text zones do not resolve fields.
- The two Progress to Goals text zones that say `2026-27` are reworded to "the
  selected enrollment year".
- Existing filters pinned to the members `2026` or `2026-27` are replaced by the
  year field above.

### Next-year behavior to expect

- Progress to Goals: Student Count and Enrollment In Progress fill in as
  Finalsite records arrive. Target columns are blank until next-year goals are
  pasted in. SIS-based flags are blank.
- SRE Team and School Ops Team: funnel counts appear only against goal rows, so
  they are empty for next year until next-year funnel goals exist.

## Release order

The stakeholder reviews before anything reaches production. In production the
workbook goes first, so production never holds two years of data under a
workbook with no year logic.

1. Build the dbt change in dev and run the current-year comparison.
2. Build the workbook change. Publish the review copy twice over: once on
   production data, to check that `Current year` matches production on every tab
   and `Next year` is empty, not broken; and once pointed at the dev build, so
   the review shows both years.
3. Review with the stakeholder the week of 2026-12-07, on the review copy.
4. Publish the workbook to production. This needs the owner's two typed
   confirmations, as the skill requires, and the owner opening the file in
   Tableau Desktop.
5. Merge the dbt PR. After prod builds and the extracts refresh, check both
   years in production.

If the review copy cannot be pointed at the dev build, fall back to steps 4 and
5 before the review. The only visible production change in that case is a year
selector whose `Next year` fills in when the dbt change lands.

## Risks and open points

- **Where next-year records live.** Three 2027 records today sit only in the
  `2025_26` file and are not read, the same way older-file rows are skipped now.
  Add a warn test that fires when a window-year record exists only in a
  partition newer than the one its year is read from. Do not let it fire on
  older partitions, or it warns from day one.
- **The day a `2027_28` file first loads**, next-year rows switch to it. If that
  first file is partial, next-year counts dip until it fills. Compare next-year
  record counts across the two files when it appears.
- **Schools opening in 2027-28.** Several are. A Finalsite record whose assigned
  school is not in the locations sheet with a PowerSchool id resolves to
  `schoolid = 0`, so `finalsite_new` skips it and its next-year students have no
  row to land on. The fix is a locations-sheet update, not code. The owner is
  gathering the details and will make the update by 2026-12-18, tracked in
  Asana. Until then, check for next-year records with an assigned school and
  `schoolid = 0`, and report the count in the PR.
- **A school or grade that closes** would show empty next-year rows copied from
  this year's spine. None is known. To confirm with SRE at the review.
- **A new grade with goals but no Finalsite record** has no scaffold row, so its
  seat target does not show until the first record is entered. This is the
  existing rule (the scaffold is never hand-entered). To confirm with SRE at the
  review.
- **Students who exist in both years** have one Finalsite record per year, so
  they count once in each year's view. That is what the stakeholder described.
- **Hover and click behavior** cannot be rendered. A person has to check the
  roster click-through on School Ops Team and Progress to Goals under each year.

## Left to the builder

- How the window is expressed in SQL (inline expression, a CTE, or a small
  macro).
- The exact calculated-field formula and filter placement in the workbook XML,
  and whether to check the two-year rendering before the dbt merge by pointing
  the review copy at a dev or PR dataset.
- Test names and severities, within the repo's dbt conventions.
