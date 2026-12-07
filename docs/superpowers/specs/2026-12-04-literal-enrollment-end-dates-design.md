# Literal enrollment end dates

Lands in PR #6537 (`cristinabaldor/feat/claude-stat-student-test-dimensions`).
No tracking issue. Charlie Bini is the data model owner and decided the
approach.

## Why

A date should mean the date it says. PowerSchool stores an enrollment's exit
date as the day after the last day the student was enrolled
([PowerSchool: Student Enrollment](https://ps-compliance.powerschool-docs.com/pssis-ms/latest/student-enrollment)).
Course enrollments (`cc.dateleft`) follow the same rule. Focus stores the actual
last day (`int_focus__student_enrollment_roster.yml`, `exitdate`: "Enrollment
end date, inclusive").

Today the PowerSchool meaning leaks through every layer:

- `int_students__student_enrollment_union` adds a day to Focus exit dates so
  that Miami matches PowerSchool.
- `int_students__student_enrollments` does not add the day. So the two models
  disagree on every Miami exit date, which blocks `dim_student_enrollments` from
  reading one model.
- At least 8 dashboard models join `between entrydate and exitdate`. On a
  day-after date, an inclusive join counts each student 1 extra day after they
  left. Examples: `rpt_tableau__attendance_dashboard`,
  `rpt_tableau__attendance_chronic_absenteeism_log`,
  `rpt_tableau__dibels_dashboard`, `rpt_gsheets__community_service_upload`.

## Goals

1. Every enrollment end date in kipptaf's domain models, marts, `rpt_` models
   and Cube means the student's actual last enrolled day.
2. The PowerSchool conversion happens in exactly 1 domain model per entity.
   Every kipptaf model that reads a PowerSchool end date today reads it from
   that domain model instead.
3. The column is renamed, so no consumer silently changes meaning.
4. `dim_student_enrollments` reads `int_students__student_enrollments` alone.
5. Focus no-shows are dropped, the way PowerSchool no-shows already are.

## Non-goals

- The PowerSchool source package (`src/dbt/powerschool`) stays in PowerSchool's
  convention. Its attendance and membership logic mirrors PowerSchool's own
  math, and it models PowerSchool's world.
- No district project changes. The one package change is the Focus no-show drop
  (Decisions after the builder check, item 1).
- Date columns that are already literal stay as they are, such as term `lastday`
  and section term dates.

## Anti-goals

- A day silently lost or gained anywhere. Every join that used the day-after
  date as an exclusive bound (`exitdate > d`) must become an inclusive one
  (`last_enrolled_date >= d`). A missed join drops each stint's last day, and no
  test catches it.
- An outside system receiving different dates without its owner agreeing.

## Scope: which end dates

The PowerSchool day-after end dates (4 source columns, 3 entities), each entity
with one conversion point:

| Entity                               | PowerSchool source                                                                                                                                                         | Domain model (conversion point)                                                               |
| ------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| School enrollment stint              | `stg_powerschool__students.exitdate`, `stg_powerschool__reenrollments.exitdate` (via `base_powerschool__student_enrollments`, `int_powerschool__student_enrollment_union`) | `int_students__student_enrollments`                                                           |
| Course / section enrollment          | `stg_powerschool__cc.dateleft` (via `base_powerschool__course_enrollments`, `int_powerschool__course_enrollments_union`)                                                   | `int_students__course_enrollments`                                                            |
| Program (special program) enrollment | `stg_powerschool__spenrollments.exitdate` (via `int_powerschool__spenrollments`, `int_powerschool__bucket_programs`)                                                       | `int_students__bucket_assignments` and a domain program-enrollment model (see Open questions) |

## Design

### Conversion

In each domain model, the PowerSchool branch computes
`date_sub(<day-after date>, interval 1 day) as last_enrolled_date`. The Focus
branch passes its date through unchanged. The day-after column is not carried
past the domain model.

`int_students__student_enrollments` and `int_extracts__student_enrollments`
already carry a `last_enrolled_date`. On the PowerSchool branch it is
`date_sub(exitdate_clipped, interval 1 day)`
(`int_students__student_enrollments.sql:288`), and on the Focus branch it is the
roster `exitdate`. It stays clipped (my call): a clipped date guarantees
consecutive stints never overlap, so `between` joins are safe. In prod, the
clipped and unclipped dates differ on 2 NJ stints only. `exitdate` and
`exitdate_clipped` are not carried past the domain model.

`int_students__course_enrollments` carries 2 end columns today, `cc_dateleft`
and `exit_date`. Both already add a day to the Focus dates (lines 115 and 123),
so the change removes that conversion on Focus and adds the reverse on
PowerSchool. They differ on 11 Miami rows only (Focus `end_date` vs
`effective_end_date`). They collapse into one `last_enrolled_date` from the
effective end date (my call), and `cc_dateleft` is retired, with its readers
moved.

### Naming

- Domain models: `last_enrolled_date` on every entity.
- Marts: `exit_date_key` becomes `last_enrolled_date_key` on
  `dim_student_enrollments`. `dim_student_section_enrollments.exit_date` becomes
  `last_enrolled_date`.
- `dim_student_iep_status`, `_504_status`, `_ell_status`,
  `_meal_eligibility_status` and `dim_student_bucket_status` carry no exit date.
  Each subtracts a day from the upstream exit date itself (for example
  `dim_student_iep_status.sql:15`, `dim_student_bucket_status.sql:30`). They get
  a join-sweep fix: read `last_enrolled_date` and drop the subtraction, in the
  same commit as their upstream's conversion.
- Cube: `exit_date` members become `last_enrolled_date` on
  `student_school_enrollments` and `student_section_enrollments`, and in the 4
  views that include them. Their descriptions are rewritten and twinned per
  `.claude/rules/cube-authoring.md`.

### Re-pointing direct readers

kipptaf's `base_powerschool__student_enrollments` and
`base_powerschool__course_enrollments` are `select *` pass-throughs over the
domain models (`models/powerschool/base/`). Their own comments say to delete
them once their consumers migrate. A `select *` view keeps the columns it was
created with, so a rename strands them. They are retired (disabled), and their
consumers move to the domain model, with no change to the rows they read:
`int_extracts__student_enrollments`, `int_extracts__course_enrollments_by_term`,
`int_extracts__student_enrollments_subjects`, `int_kippadb__roster`,
`int_assessments__course_enrollments`,
`int_students__promotional_status_metrics`, `int_reporting__promotional_status`,
`rpt_tableau__college_assessment_dashboard_historic`, `rpt_tableau__iready_apm`.

These models read a PowerSchool or Focus end date from the source package
directly, and move to their domain model:

- `int_students__students`, `rpt_tableau__student_attrition_over_time_v1`
  (`stg_powerschool__students`)
- `rpt_tableau__student_info_audit` (`stg_powerschool__cc`)
- `rpt_google_directory__users_import` (the Focus roster)
- The 8 `int_powerschool__spenrollments` readers (see Open questions)

Re-pointing can change which rows a model reads: a domain model keeps alumni
placeholders, unions regions, and applies its own filters. Each re-pointed model
gets a before-and-after row count against prod, and any difference is explained
before merge.

### Join sweep

Every consumer of an end date is rewritten against `last_enrolled_date`:

- `d < exitdate` becomes `d <= last_enrolled_date`.
- `d between entrydate and exitdate` becomes
  `d between entrydate and last_enrolled_date`. This is the fix for the 1 extra
  day.
- `exitdate >= <date>` filters are checked one by one for intent.

S13 in `.claude/rules/dbt-sql.md` (half-open intervals for stints) is rewritten.
With literal end dates, consecutive stints no longer share a date, so `between`
is correct.

`exitdate_clipped` (a stint cut off at the next stint's entry date) becomes
`last_enrolled_date` clipped to the day before the next entry date.

### No-shows

A Focus stint with exit code `DNE` is a no-show and is dropped where Focus
stints enter the domain model, in the same way that
`int_powerschool__student_enrollment_union.sql:39` drops PowerSchool no-shows
(`exitdate > entrydate`). Prod has 104 such stints.

Every other Focus stint that starts and ends on the same day is a real 1-day
enrollment and stays. Prod has 68.

The 12 Focus stints that end before they start are dropped as bad data, with a
`warn` test on the Focus roster naming them (warn, defend, error in
`.claude/rules/dbt-yaml.md`).

Assumption to confirm: `DNE` means "did not enter" in Florida's withdrawal
codes. This comes from memory, not a checked source.

### Outbound feeds

Feeds that send an end date to an outside system keep sending today's values
until each feed's owner confirms what their system expects. Each such `rpt_`
adds the day back explicitly, with a comment naming the system's convention:

- `rpt_illuminate__enrollment` (`09 Leave Date`)
- `rpt_illuminate__roster` (`12 Leave Date`, from `cc_dateleft`)
- `rpt_illuminate__programs` (`11 Program End Date`)
- `rpt_clever__enrollments`
- `rpt_deanslist__student_misc`, `rpt_deanslist__hs_transcript_programs`,
  `rpt_deanslist__designations`
- `rpt_gsheets__njsmart_transfer_unverified`
- `rpt_gsheets__kfwd_taf_contact_feed`, `rpt_gsheets__laptop_assignments`,
  `rpt_gsheets__absence_streak_roster` (Google Sheets read by people; see Open
  questions)

### Consolidating the 2 school-enrollment models

`dim_student_enrollments` reads `int_students__student_enrollments` alone and
drops `int_students__student_enrollment_union`.

The 2 models hold the same 133,898 rows in prod. The values they differ on are
listed below. After this change, only the last 2 rows are left:

| Column                                     | Rows   | Resolution                                            |
| ------------------------------------------ | ------ | ----------------------------------------------------- |
| Miami exit date                            | 10,107 | Gone: both literal                                    |
| Miami `cohort_primary`, `is_retained_year` | 10,107 | The union has nulls; the enrollments model fills them |
| NJ `year_in_network`                       | 610    | The union has nulls; the enrollments model fills them |
| NJ `is_retained_year`                      | 7      | false in the union, true in the enrollments model     |

The filled values and the 7 flips change what the dimension reports. They go to
the enrollment domain owner to confirm before merge.

## Verification

- Before and after, per region, from prod: enrolled-student counts on sample
  dates, ADA, chronic absence, and the attrition counts. Every difference is
  explained as either the 1-extra-day fix or the no-show drop.
- Every re-pointed model: row count before and after.
- Unit tests on each conversion point: a PowerSchool stint, a Focus stint, a
  Focus no-show (`DNE`), and a 1-day Focus stint.
- `uv run pytest tests/cube/` with nothing skipped.
- dbt Cloud CI on the PR. It builds kipptaf `state:modified+`, which covers
  every changed model.

## Approaches considered

- A. Convert where data enters the cross-source domain models (chosen). The
  PowerSchool package stays in its own convention, and every cross-source model
  sees literal dates. No district project changes.
- B. Convert in PowerSchool staging. Rejected: about 30 package models,
  including attendance and ADA math, would have to be rewritten. It also changes
  a source package's contract.
- C. Add `last_enrolled_date` next to `exitdate` and migrate over time.
  Rejected: 2 columns with different meanings would live side by side and drift.

Within A, every direct reader of a PowerSchool end date is re-pointed to its
domain model (chosen), rather than each reader converting through a shared
macro.

## Decisions after the builder check

1. Focus `DNE` no-shows are dropped in the Focus package, in
   `int_focus__student_enrollment_roster`, so its `rn_year`, `rn_all`,
   `year_in_school` and `year_in_network` rank without them. This is a package
   change, an exception to the "no package changes" non-goal: no-show handling
   is Focus-specific logic. kipptaf reads the roster through `source()`, so the
   PR follows the single-PR cross-project workflow in
   `src/dbt/kipptaf/CLAUDE.md`. The 12 stints that end before they start are
   dropped in the same place, with their warn test.
2. Course enrollments that never had a day are kept. 2,007 of 878,702 rows in
   `dim_student_section_enrollments` end on or before the day they start. 530
   are flagged `is_dropped_section`, and 136 carry stored grades. The mart
   already keeps dropped sections and flags them. In prod they follow
   PowerSchool workflows, not entry errors: a section closed when the student
   exits before it starts, pre-scheduling for a year the student never attends,
   and a same-day enrollment added after the term ends to post a grade. With
   literal dates, their `last_enrolled_date` falls before their entry date, so
   no date-range join matches them. Do not add a test that `last_enrolled_date`
   is on or after the entry date.
3. `int_students__student_enrollment_union` is retired (disabled). Its 16 other
   consumers move to `int_students__student_enrollments`.
4. A new domain model, `int_students__program_enrollments`, is the one
   conversion point for program enrollments. All 8 readers of
   `int_powerschool__spenrollments` move to it.
5. The 3 Google Sheets feeds read by people switch to literal dates. Only the
   system feeds (Illuminate, Clever, DeansList, NJSMART) add the day back.

## Former open questions

1. `int_students__student_enrollment_union` has 16 other consumers (marts and
   domain models). Should they also move to `int_students__student_enrollments`,
   with the union retired (disabled)? Goal 2 suggests yes. The cost is about 16
   more re-pointed models in this PR, against a much heavier model.
2. Program enrollments: no domain model owns program enrollments today.
   `int_powerschool__spenrollments` has 8 readers:
   `int_students__student_enrollments`,
   `int_students__attendance_interventions`,
   `int_extracts__student_enrollments(_subjects)`,
   `int_powerschool__bucket_programs`, `rpt_tableau__home_instruction`, and 2
   outbound DeansList feeds, `rpt_deanslist__hs_transcript_programs` and
   `rpt_deanslist__designations`. The bucket conversion moves together with the
   subtraction in `dim_student_bucket_status`.
3. The Google Sheets feeds read by people, not systems: keep today's values or
   switch to literal dates?

## Left to the builder

- The order of the sweep, and how to batch commits.
- Test placement within the rules in `.claude/rules/dbt-yaml.md`.
- Wording of descriptions, within `.claude/rules/comments.md`.

## Revision 2026-12-04: program end dates stay as entered

The design assumed PowerSchool program (`spenrollments`) exit dates follow the
day-after convention, like school stints and sections. Prod data shows no single
convention. Home Instruction and Americorps exit dates fall mostly on Fridays,
the student's last day. MTSS dates fall on Mondays and Student Athlete dates
mostly on Sundays, the day after. DeansList Home Instruction end dates match the
PowerSchool date on 194 of 226 rows, so a blanket subtraction would end Home
Instruction 1 day early.

Program end dates therefore leave this change's scope.
`int_students__program_enrollments` still exists and every kipptaf reader of
`int_powerschool__spenrollments` reads it, except the source model
`int_powerschool__bucket_programs`. It passes `exit_date` through unconverted
and unrenamed, described as entered. No consumer's logic or values change. Ops
standardizing how program exit dates are entered is tracked separately.

## Revision 2026-12-07: outbound feeds send the literal date

Charlie dropped every day-after add-back that _Outbound feeds_ listed. No
vendor's documentation was checked for a day-after convention, and DeansList
already took Miami's literal dates. Illuminate (`09 Leave Date`,
`12 Leave Date`, `11 Program End Date`), DeansList `student_misc`
(`school_exitdate`), and the disabled `rpt_gsheets__njsmart_transfer_unverified`
now send `last_enrolled_date`. Each date moves 1 day earlier for NJ rows. The
Clever feed keeps a section while `last_enrolled_date >= today`, so a section
leaves the feed the day after its last day.
