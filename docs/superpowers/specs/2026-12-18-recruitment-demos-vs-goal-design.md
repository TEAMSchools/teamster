# Recruitment demos-vs-goal view: design

Issue: [#6948](https://github.com/TEAMSchools/teamster/issues/6948). Size: a
small change, so this is the short design.

## Intent

Recruitment wants the Recruitment Dashboard to show each school's completed
demos against its weekly demo goal, plus a "Needs a school" table of meetings
with no school. The new view runs beside the current `demo_calendar` views for 2
weeks, and then the dashboard switches to it. The requester's build steps and
check counts are in the issue.

## Goals

- 1 row per school per live week, with goal, completed, and goal met.
- A biweekly school's completed count adds the previous live week's count, so
  the count stays correct when someone filters the view to 1 week.
- Meeting-level rows for an organizer filter and the "Needs a school" table.

## Non-goals

- Changing or removing the `demo_calendar` views or their embedded datasource.
- Moving the existing Recruitment Dashboard extracts onto marts (#5812). That
  work goes in a separate PR after this one, from its own branch.
- Re-deciding what counts as a demo. `counts_as_demo` from the recruitment
  team's skill is the only filter on completed demos.

## Anti-goals

- A count that changes when a Tableau filter removes the previous week.
- An applicant or staff name on any outbound surface (commits, PR, issue).

## Approaches

- Picked: staging, then a domain `int_`, then a thin `rpt_`. It follows the
  layer rules (A1), and the 2-week sum lives in SQL, where a unit test covers
  it.
- Rejected: an `rpt_` that reads staging directly, as
  `rpt_tableau__seat_tracker` does. It needs fewer models but adds new A1 debt
  to the baseline.
- Rejected: a new mart. It needs data model owner review, which is too slow for
  a 2-week side-by-side run.
- Rejected: all logic in Tableau with `LOOKUP(…, -1)`, as requested. A week
  filter removes the previous row before the table calculation runs, so biweekly
  counts break.

The user picked the first approach.

## Design

### Sources

Add 2 entries to `src/dbt/kipptaf/models/google/sheets/sources-external.yml`,
next to `src_google_sheets__recruitment__school_projections`, on the same sheet
URI:

- `src_google_sheets__recruitment__interview_events`,
  `sheet_range: interview_events`
- `src_google_sheets__recruitment__weekly_goals`, `sheet_range: weekly_goals`

Each declares `columns:` at the source level so autodetect cannot drop an
all-null column or retype one. Dagster asset keys follow the existing pattern
(`kipptaf / google / sheets / recruitment / <tab>`).

### Staging

`stg_google_sheets__recruitment__interview_events`:

- Drop phantom grid rows with `where event_id is not null`.
- Parse `start_time` as a `datetime` with no time zone conversion; the text is
  already Eastern.
- `week_start` = the Monday on or before the `start_time` date.
- Cast `counts_as_demo` and `is_canceled` to `bool`.
- Unique on `event_id`.

`stg_google_sheets__recruitment__weekly_goals`:

- Drop phantom rows with `where week_start_date is not null`.
- Cast `week_start_date` to `date`, and `seats` and `goal_completed` to `int64`.
- Unique on `school` and `week_start_date`.

### Intermediates (domain, `models/people/intermediate/`)

`int_people__recruitment_interview_events`: 1 row per meeting. It carries the
staging columns plus `is_missing_school`, which is true when `school` is null
and `event_type` is not `Phone Interview`.

`int_people__recruitment_demo_goals`: 1 row per school per live week, driven by
`weekly_goals`.

1. Count `counts_as_demo` rows by `school` and `week_start`.
2. Left join from `weekly_goals` on `school` and `week_start_date` =
   `week_start`; a live week with no demos gets 0.
3. Biweekly rows add the same school's previous `weekly_goals` row's count,
   ordered by `week_start_date`, with `lag`. A dead week has no row, so the
   previous row is the previous live week. The first biweekly row has no
   previous row and keeps its own count.
4. `is_goal_met` = completed >= `goal_completed`, and null when `goal_completed`
   is null.

A dbt unit test covers steps 2 to 4: a weekly school, a biweekly school across a
dead week, a week with 0 demos, and a blank goal.

### Reports (`models/extracts/tableau/`)

- `rpt_tableau__recruitment_demo_goals` reads
  `int_people__recruitment_demo_goals`.
- `rpt_tableau__recruitment_interview_events` reads
  `int_people__recruitment_interview_events`.

Both list their columns explicitly (A9), enforce contracts, and are added to the
`recruitment_dashboard` exposure in `models/exposures/tableau.yml`.

### PII

Tag `config.meta.contains_pii: true` on applicant columns (`candidate_name`,
`candidate_key`, `subject`) and staff identifiers (`organizer`, `logged_by`, and
`event_id`, which embeds an email) in every model that carries them.

### Tableau

The user adds the new sheets to the Recruitment Dashboard workbook in Tableau
Desktop, connected to the 2 `rpt_` extracts. The `demo_calendar` views stay as
they are.

## Constraints

- A brand-new Sheets external must be staged with
  `stage_external_sources --target staging` before dbt Cloud CI can read it.
  That write touches shared `zz_stg_*` datasets, so it runs only with the user's
  go-ahead.
- Every tab on 1 sheet URI triggers its Dagster assets together. The daily skill
  write to `interview_events` also triggers `school_projections`, which already
  happens on any edit to the sheet.

## Acceptance checks

- Step 1 counts match the requester's numbers: week of Nov 30, Rise 1; week of
  Dec 7, Rise 1 and TEAM 1; week of Dec 14, LSM 1 and Seek 1, plus TEAM 1 from a
  meeting the skill marked as a demo before it happened.
- `weekly_goals` starts at the week of 2027-01-11, so December is absent from
  the joined view on purpose. Check the join and the biweekly sum once that week
  has data.

## Left to the builder

- The exact `parse_datetime` format for `start_time` values like `7:45` (single
  digit hour).
- Column order and descriptions, per the dbt YAML conventions.
