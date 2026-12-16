# Merge the wide enrollment model into the stint model

Refs #6398 (parent #6827).

## Why

`int_students__student_enrollments` is a 150-column model built for the pre-Cube
reports: it joins about 15 models (Salesforce, logins, lunch balance, NJ special
education dates, advisor contact) onto every enrollment stint. Marts sit on top
of it, and marts also reach `int_extracts__student_enrollments` through domain
intermediates (rule A12). Two costs follow:

- Mart meaning follows dashboard logic and the extract's build schedule.
- As a view, every reference to the wide model costs about 114 leaf-table reads
  to plan, so `fct_student_subject_status_annual` and the two attendance facts
  cannot become views (#6827).

No mart should be built on a denormalized intermediate designed for the rigid
report layer. After this work, the marts read narrow domain models at their
natural grain, and the wide roster exists only for `rpt_` models.

## Goals

- One model owns the stint grain: `int_students__enrollment_stints`, about 50
  columns, no report joins.
- `int_students__student_enrollments` is deleted.
- `int_extracts__student_enrollments` keeps its exact output (columns and rows)
  and takes over the wide joins.
- Every column a mart needs comes from the model that owns it. A column that is
  only a join key (plumbing) stays in the intermediate layer, in the model that
  uses it.
- All 6 A12 rows leave `src/dbt/kipptaf/standard-baseline.tsv`, and
  `uv run scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf` reports
  none.
- `rpt_tableau__attendance_comm_log` reads marts instead of
  `int_topline__attendance_contacts`.
- `rpt_gsheets__school_metrics_extract` and its 2 topline inputs are retired.

## Non-goals

- No change to reported counts. `is_504` and `is_tutoring` keep today's logic.
  The 2 open questions from the #6398 comment (504 source, tutoring as of today
  versus the stint's dates) stay open for the domain owners.
- Converting the 3 marts to views is #6827's work, not this PR's.
- No sweep of style issues in untouched lines.

## Anti-goals

- A narrow stint model that quietly regains report joins.
- Any change in the output of `int_extracts__student_enrollments`; 105 `rpt_`
  models read it.
- A mart column whose value differs from prod without the owner having chosen
  that change.

## Constraints

- Rules A1 to A12 and S1 to S20 apply to every line added or changed.
- `dim_student_enrollments`, `dim_courses` and `dim_college_enrollments` are
  read by Cube. Renames and removals ship with the Cube change in this PR.
- The stint model's contract and tests carry over from the wide model for the
  columns that move: the uniqueness grain
  (`student_number, academic_year, schoolid, entrydate` plus whatever the
  current test lists) and the column-level `not_null` tests.
- The wide model's `equal_rowcount` guard against the stint join is gone once
  the 2 models are 1. Keep a row-count guard between the stint model and
  `int_extracts__student_enrollments` instead.

## Approaches considered

1. **Each reader joins the model that owns the column (chosen).** The stint
   model stays narrow; readers that need a wide column join its owner directly.
   More edits, but it is what #6827 needs.
2. **Keep identifier columns (email, Salesforce, Illuminate) on the stint
   model.** Fewer edits, but it puts about 6 joins back on the model #6827 needs
   to be cheap.
3. **Rename in place.** Slim `int_students__student_enrollments` and keep its
   name. Rejected: 2 models would still share the stint grain (A4).

## Design

### 1. The stint model

`int_students__enrollment_stints` absorbs everything the wide model computes
from the 2 enrollment sources: the PowerSchool union, the Focus branch
(`focus_year_grain`, `focus_students`, `focus_conformed`, `focus_windowed`,
`focus_final`), the stint flags (`is_enrolled_oct01_stint` and its siblings),
`rn_school_level`, the windowed year flags (`is_enrolled_oct01` and siblings),
the enrolled window and `has_enrolled_day`.

It also gains `resident_district` logic as `districtcoderesident_stint`: the
re-enrollment copy (`stg_powerschool__s_nj_ren_x`) when the stint has one, else
the student record (`stg_powerschool__s_nj_stu_x`). That is a true stint
attribute.

The PowerSchool address (`street`, `city`, `state`, `zip`) comes from
`int_students__students` today. Address is a student attribute, so it moves to
the extract, not the stint model.

Columns that stay on the stint model are those every reader in the current
inventory uses, plus the keys: `enroll_status`, `rn_year`, `rn_all`,
`rn_undergrad`, `rn_school`, `rn_school_level`, `school_abbreviation`,
`school_name`, `school_level`, `cohort`, `cohort_primary`, `cohort_secondary`,
`year_in_school`, `year_in_network`, `entry_schoolid`, `entry_grade_level`,
`is_retained_year`, `is_retained_ever`, `boy_status`, `is_out_of_district`,
`is_self_contained`, `reporting_schoolid`, `reporting_school_name`,
`has_enrolled_day`, `yearid`, `fteid`, `track`, `exitcode`, `entrycode`,
`is_enrolled_y1`, `is_enrolled_recent`, `is_enrolled_fdos`, the date-flag
columns, the advisory columns from the Focus branch and PowerSchool, and the PS
ids (`studentid`, `students_dcid`, `reenrollments_dcid`). The builder confirms
the final list by compiling each reader, not by name matching.

Student attributes (names, date of birth, gender, ethnicity, state ids) do not
stay. They belong on the student spine, `int_students__students`, which already
carries `state_studentnumber` and `florida_education_identifier`.

### 2. The extract

`int_extracts__student_enrollments` reads the stint model and performs every
join the wide model's final select does today:
`stg_powerschool__u_studentsuserfields`, `stg_powerschool__s_nj_stu_x`,
`stg_powerschool__s_nj_ren_x`, `stg_people__student_logins`,
`int_people__staff_roster`, `int_edplan__njsmart_powerschool_union`,
`stg_titan__person_data`, `int_fldoe__fte_pivot`, `stg_kippadb__contact`,
`stg_kippadb__user`, `stg_illuminate__public__students`,
`int_students__program_enrollments`, `int_students__course_enrollments`, and
`int_students__students` for student attributes and address. Every derived
column (lunch status, homeless code, the Salesforce GPA band, `lep_status`,
`spedlep`, `is_504`, `is_tutoring`, and so on) moves with its expression
unchanged.

The extract's final select lists its columns explicitly, in today's order and
with today's types: several `rpt_` models and
`base_powerschool__student_enrollments` select `*` from it, so order and type
are part of the contract.

Verification, after a dev build: the column names, order and types match prod's
in `INFORMATION_SCHEMA.COLUMNS`, and the rows match prod's in both directions
with `EXCEPT DISTINCT` over every column.

### 3. Plumbing moves to its reader

| Column                                  | Reader                                                                                                                                                        | New source                                                              |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `student_email`                         | `fct_survey_submissions`                                                                                                                                      | `stg_people__student_logins.google_email`, joined in the fact           |
| `fleid`, `state_studentnumber`          | `fct_student_subject_status_annual`, `int_assessments__fast_previous_year`, `int_tableau__miami_fte_surveys_unpivot`, `test_incorrect_student_number_pearson` | `int_students__students`                                                |
| `is_fldoe_fte_2`, `is_fldoe_fte_all`    | `int_assessments__fast_previous_year`                                                                                                                         | `int_fldoe__fte_pivot`, joined there                                    |
| `is_graduation_iep_exempt_ela`, `_math` | `fct_student_subject_status_annual`                                                                                                                           | `stg_powerschool__s_nj_stu_x`, joined there, current year only as today |

`is_graduation_iep_exempt` has no reader in Cube or the `rpt_` layer. Flag that
in the PR; removing it is the domain owner's call.

### 4. Real mart attributes

- **`is_504`, `is_tutoring`:** neither has dates today, so they do not fit the
  span union without inventing ranges, which would risk changing values.
  Builder's call: compute both per stint in 1 small students-domain model (stint
  grain, joined by `dim_student_enrollments`), with logic unchanged: 504 reads
  `PID_504_TF` (re-enrollment copy, else student record) for NJ and
  `int_focus__students.is_504` for Miami; tutoring is true when today falls
  inside the student's latest Tutoring program window for the year. Turning them
  into real spans is the open domain-owner question from #6398 and comes later.
  Each stint's value matches prod.
- **`is_sipps`:** moves to its natural grain. `dim_courses` gains `is_sipps`
  (true for course `SEM01099G1`, with a comment naming the literal).
  `dim_student_enrollments` drops the column. In Cube,
  `student_section_enrollments` gets a measure counting undropped sections whose
  course `is_sipps`, and `student_school_enrollments.is_sipps` becomes a
  `sub_query` dimension (count > 0) with the same member name, so the 2
  assessment views keep working. Prod check: the per-section answer matches
  today's flag on all 133,811 stints (280 true). Cost: about 45 slot-seconds
  more on queries that use the member; the builder confirms from compiled SQL
  that Cube adds the subquery only when the member is in the query, and runs
  `tests/cube/test_cube_dry_run.py` on the rebuilt marts.
- **`resident_district`:** read from the stint model.

### 5. College enrollments

`dim_college_enrollments` reads only `student_number` from
`int_kippadb__roster`, through `contact_id`. Replace that join with
`stg_kippadb__contact` (`id` to `school_specific_id`). The builder checks that
the roster does not filter contacts in a way the dim relies on. Builder's call:
the dim keeps today's rows and keys exactly. If the plain contact join differs,
reproduce the roster's population rule (for example, require a matching stint in
`int_students__enrollment_stints`) until the before-and-after comparison shows 0
differences in rows and `student_key`. This removes both
`dim_college_enrollments` baseline rows.

### 6. Repoints

- Domain intermediates and marts that need only stint columns read
  `int_students__enrollment_stints`.
- `int_students__enrollment_daily` reads the stint model instead of the extract,
  clearing the attendance facts' baseline rows.
- `bridge_survey_expectations` and `fct_survey_submissions` read the stint
  model, plus logins for the email.
- `int_kippadb__roster` reads the extract (it is a dashboard roster; its A1 edge
  stays tracked under #5807).
- The 4 `rpt_` models (`rpt_gsheets__award_ceremony_gpa`,
  `rpt_gsheets__gpa_flags_report`, `rpt_gsheets__kippfwd_miami_roster`,
  `rpt_littlesis__enrollments`) read a mart where one covers the columns, else
  the extract.
- `base_powerschool__student_enrollments` (the `select *` shim for #3999) reads
  the extract.
- The disabled `int_topline__school_community_diagnostic` reads the extract.
- Analyses and tests that ref the wide model are repointed or deleted with it.

### 7. Attendance comm log on marts

Rebuild `rpt_tableau__attendance_comm_log` on
`fct_student_attendance_enrollment_daily` (absent, unsuspended, in-membership
days), `fct_family_communications` (completed attendance calls), the enrollment
and student dims, and `dim_student_section_enrollments` (`is_current_homeroom`)
for `team`. Keep its output columns. 2 columns need a note:

- `enroll_status` is a student attribute, not a stint attribute: Focus picks the
  latest stint's value for every stint (#5598), and PowerSchool carries the
  student record's value. It comes from `dim_students.enrollment_status`. No
  column is added to `dim_student_enrollments`.
- `absences_unexcused_year` is not limited to unexcused codes despite its name:
  today it is `sum(abs(attendancevalue - 1))` over the year
  (`int_powerschool__ada_term`), the total absence weight. Rebuild it as the
  same total from `fct_student_attendance_enrollment_daily`. The output column
  keeps its name so the workbook does not break; no owner decision is needed.

Validate against the current output for the current year and list every
difference. Then delete `int_topline__attendance_contacts`.

### 8. School metrics retirement

`rpt_gsheets__school_metrics_extract` had no reads in 60 days apart from dbt
rebuilds, 3 Dagster agent reads and 2 one-off staff queries. Retirement is
approved: delete it, its exposure, `int_topline__ada_running_weekly` and
`int_topline__gpa_term_weekly`.

Disabled models whose only inputs this PR deletes are deleted with them
(builder's call; disabled topline models are not expected back):
`int_topline__attendance_contacts_weekly` with
`int_topline__attendance_contacts`, and `int_topline__student_metrics` and
`int_topline__dashboard_aggregations` with the 2 weekly topline models, after
checking nothing enabled reads them.

## Decided

- Approach 1: readers join owners; stint model stays narrow.
- `is_sipps` on `dim_courses`, Cube subquery for the student flag.
- `is_504` and `is_tutoring` logic unchanged.
- Comm log repoint and school metrics retirement ship in this PR. Neither waits
  on an owner: the comm log keeps today's values, and the retirement is
  approved.
- `enroll_status` is a student attribute; the comm log reads it from
  `dim_students`.

## Left to the builder

- The final stint column list, from compiled readers.
- Whether the 4 `rpt_` models read a mart or the extract.
- Test placement for the moved columns, following the mart and intermediate test
  rules.
- PR order of commits; the work can ship as 1 PR with several commits.

## Revision 2026-12-16

`enroll_status` and the other student attributes (names, date of birth, gender,
ethnicity, state ids, address, and the Focus status inputs) do not go on the
stint model. They describe the student, not the stint: Focus copies the latest
stint's status onto every stint, and PowerSchool carries the student record's
value. Readers on a mart path join `int_students__students` for them; the
extract keeps today's values. This replaces `enroll_status` in the §1 column
list.
