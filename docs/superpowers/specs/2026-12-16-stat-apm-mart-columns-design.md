# STAT and APM columns on the assessment marts

Date: 2026-12-16. Refs #6577 (STAT in Cube) and #6693 (APM in Cube). Covers
#6481, #6480, #6668 and #6695; refs #4712 and #6762. Size: a large change, built
as one commit group per section of _Design_.

This widens PR #6598, which is open and not yet merged. It extends
`2026-12-04-stat-state-score-columns-design.md` and reverses two of its choices
(see _Changes to the December 4 design_).

## Intent

Cube cannot yet rebuild two Tableau dashboards from the marts. The State Testing
Analysis Tool (STAT) needs NJDOE's student groups, student growth percentile, a
school-level band that matches the comparison figures, and each student's
current teacher. The i-Ready APM dashboard needs the i-Ready exempt and Magoosh
flags, the i-Ready teacher, and percent progress toward growth targets. This PR
adds what the marts lack, and adds nothing Cube can already reach.

## Changes to the December 4 design

- Multilingual learner. December 4 carried current learners only
  (`is_state_current_multilingual_learner`). Anthony Walters approved NJDOE's
  definition on December 16, 2026 (Asana, "Decide: STAT", S2): current learners
  plus former learners exited within 4 years. The column is replaced, not kept
  beside the new one, because nothing reads the current-only version.
- Test grade range. December 4 added `test_grade_range` (3-8 or HS) to the fact.
  The comparison figures are keyed on ES, MS and HS, which is finer, so the fact
  carries `test_school_level` instead and Cube derives the 3-8 or HS range from
  it.

Neither column has reached production, so neither change breaks a consumer.

## Goals

- NJ state rows carry NJDOE's multilingual learner definition, economic
  disadvantage and gender, all from the state score file.
- NJSLA rows carry student growth percentile.
- State rows carry the ES, MS or HS band of the test taken.
- A warning lists state scores whose test band differs from the school the
  student was enrolled in, without flagging grades a school used to serve.
- Cube can reach each student's current-year teacher for a subject, and their
  current school, from the marts.
- `fct_student_subject_status_annual` carries the i-Ready exempt and Magoosh
  flags per subject.
- Cube can reach each student's i-Ready teacher from the marts.
- i-Ready diagnostic rows carry percent progress to typical and stretch growth,
  and a flag for the latest sitting in each round.

## Non-goals

- `fct_iready_lessons_weekly` (#6696): its own PR.
- Cube joins, measures and views for Advanced Comps (#6762) and APM. This PR
  changes Cube only where a member reads a column it renames or removes, and
  where the Cube sync check requires a member.
- "Matched" at whole percent (S3): it lands in the Cube PR for #6762.
- The i-Ready EOY proficiency flag (dropped on #6695), Met Typical and Met
  Stretch (out of scope on #4712), and the high school growth target question on
  #4712.
- `lep_status`: it keeps meaning current learners. STAT's roster filter and the
  assessment roster sheet read it.
- Florida student groups: the Florida file has none, and they are not filled
  from Focus or PowerSchool.

## Anti-goals

- A hand-kept override list or a new Google Sheet to band KTAF's scores.
- Filling a blank state-file value from PowerSchool.
- A key on the scores fact that points at a "current" row of a dimension.
- A mart that reads an `int_extracts__` model (A12).

## Constraints

- State test reporting uses the state score file's own values so the numbers
  match public NJDOE reporting. PowerSchool supplies only what the file cannot,
  such as which KIPP campus a student attended.
- NJDOE's multilingual learner definition is `nj_ml_status` in `Y`, `F1`, `F2`,
  `F3`, `F4`.
- The band rule was decided December 16, 2026 (Asana, "Decide: STAT", S1): band
  KTAF's scores by the test, not by a sheet or a dbt override list. Grade 3 and
  4 tests are ES, grade 5 to 8 tests are MS, and Algebra I follows the tested
  grade. Grades a school used to serve are expected, not errors.
- The current-teacher rule was decided December 14, 2026: the tested subject's
  course, as of today.
- #6695's December 14 comment settles the APM flags: i-Ready exempt and Magoosh
  only, on `fct_student_subject_status_annual`.
- The data model owner's December 7 review on #4712 settles the growth columns:
  no `fct_assessment_growth`; add percent progress and a latest-sitting flag to
  the i-Ready rows of the scores fact, and the flag marks the latest sitting the
  fact keeps.
- The scores fact is a table that Cube's rollup follows. Its grain and key do
  not change.
- NJ changed vendors on a date: Pearson through December 2025, Cambium from
  Spring 2026. Almost all history is Pearson, so a rule that holds only for
  Cambium rows does not hold for STAT.

## What was checked in the warehouse

- Pearson files carry the former-learner status, under two field names that
  never overlap (`njmlstatus` in later years, `njelstatus` in earlier ones),
  with values `Y` and `F1` to `F4`. NJSLA and science staging keep both; NJGPA
  staging drops them, and `int_pearson__all_assessments` selects neither.
- Cambium's `nj_ml_status`, `economic_disadvantage_status` and
  `student_growth_percentile` already reach `int_cambium__all_assessments`. The
  first two stop at `int_assessments__state_nj_scores`; growth percentile stops
  at `int_assessments__state_scores`. Cambium staging does not project gender.
- `fct_assessment_comparisons.school_level` holds only ES, MS and HS. Its groups
  are Total, Aggregate Ethnicity, Gender and Subgroup, so gender and economic
  disadvantage have a reader in Advanced Comps.
- i-Ready courses exist in Newark and Paterson only, one course per grade 5 to
  8, not one per subject. Magoosh is 2 sections of one study hall course. SIPPS
  is one Camden course, already flagged as `dim_courses.is_sipps`.
- Of 67,618 NJ spring scores since 2018, 714 sit in a school whose level differs
  from the test's band. Most are whole cohorts in a grade the school served that
  year; a few dozen are single students.

## Approaches

### Where the state-file groups are derived

- Chosen: in the vendor package models (`int_pearson__all_assessments`,
  `int_cambium__all_assessments`), where race, IEP and multilingual learner are
  already decoded, once per vendor.
- Rejected: join kipptaf's Pearson staging wrappers back onto the scores in
  `int_assessments__state_nj_scores`. It avoids cross-project staging, but it
  puts a second decode beside the package's and needs a row key the two models
  do not share today.

### Current-year teacher

- Chosen: a flag on `dim_student_section_enrollments`, which Cube joins to the
  student by subject. A teacher belongs to a section enrollment, so the
  attribute stays at its natural grain and the flag marks the row.
- Rejected: the December 7 draft's `current_student_section_enrollment_key` on
  the scores fact. It copies a "current" row pick onto every score, and its
  route to the school is a second path to `dim_locations`.

### School-level band

- Chosen: a stored `test_school_level` on state rows. Algebra I splits by tested
  grade, and the test code sits two joins from the fact, so Cube cannot derive
  the band from one row.
- Rejected: banding by the student's enrolled school. It needs the override list
  S1 ruled out.

## Design

Each section is one commit group. Sections 1 to 7 change kipptaf, or change only
the values of columns the packages already produce. Section 8 adds package
columns and is built last.

### 1. Multilingual learner to NJDOE's definition (#6481)

- `int_cambium__all_assessments`: `aligned_ml_status` is `ML` when
  `nj_ml_status` is `Y` or `F1` to `F4`.
- `int_pearson__all_assessments`: `aligned_ml_status` is `ML` on the same rule,
  reading whichever of the two status fields is filled. Where a file predates
  both fields, it falls back to the file's own current-learner flag. Where the
  file reports nothing, the value is null.
- These are value changes to an existing column, so kipptaf needs no staged
  district copies for them.
- `int_assessments__state_scores` gains `is_multilingual_learner`, true when
  `aligned_ml_status` is `ML`.
- The fact's `is_state_current_multilingual_learner` becomes
  `is_state_multilingual_learner`.

Side effect, intended by #6481: STAT's Tableau comparison model reads
`aligned_ml_status`, so its multilingual learner group grows to NJDOE's
definition. The PR reports the before and after counts.

### 2. Growth percentile and test band (#6480, S1)

- `int_assessments__state_scores` passes `student_growth_percentile` through
  from the NJ model. Pearson and Florida rows are null.
- `int_assessments__state_scores` gains `test_school_level`: ES for grade 3 and
  4 tests, HS where `test_grade_range` is HS, MS otherwise. `test_grade_range`
  stays on this model, with its test.
- The fact gains `student_growth_percentile` and `test_school_level` on state
  rows and drops `test_grade_range`.

### 3. Warning: test band differs from the enrolled school

A singular test in `src/dbt/kipptaf/tests/`, at `warn`, attached to
`int_assessments__state_scores` (a table, so it runs on every rebuild). It joins
each NJ score to the student's primary enrollment that year in
`int_students__enrollment_stints`, on student, year and region, and returns one
row per score where `test_school_level` differs from the school's level.

It skips a school, year and grade with a full cohort, which is how a grade the
school used to serve shows up. The proposed line is 10 or more students enrolled
in that grade at that school that year. The band comes from the test, so a
flagged row changes no number; the test is a worklist for enrollment cleanup.

### 4. Current-year teacher and school (#6668)

- `int_students__course_enrollments` gains a rank, one section per student,
  region, year and academic subject, active before dropped, latest first.
- `dim_student_section_enrollments` gains
  `is_current_subject_section_enrollment`, true at rank 1. It is filled for
  every year, like `is_current_section_enrollment`; Cube filters to the current
  year.
- Teacher: Cube joins the flagged rows to the student and the score's subject,
  then follows the existing `lead_teacher_staff_key`.
- School: no new column. `dim_student_enrollments.is_latest_enrollment` already
  marks one row per student, and its location is the current school. This also
  covers a student with no section in the subject, which the December 7 draft
  left open.

### 5. i-Ready exempt and Magoosh (#6695)

- A new domain model, `int_students__iready_exemptions`, one row per student,
  region, year and subject that has a Magoosh section or a SIPPS course, read
  from `int_students__course_enrollments`. It holds `is_magoosh` and `is_sipps`.
- `fct_student_subject_status_annual` left joins it and gains `is_magoosh` and
  `is_iready_exempt` (Magoosh or SIPPS), false where no row matches.
- `int_extracts__student_enrollments_subjects` reads the new model in place of
  its own Magoosh logic, so the rule has one home (A12). This is the one edit
  upstream of the marts that is not additive; the PR shows row parity for the
  extract.
- The existing rule is carried over unchanged: Magoosh exempts the one subject,
  SIPPS exempts both.

### 6. i-Ready teacher

- `dim_courses` gains `is_iready`, beside `is_sipps`.
- Cube reaches the teacher through the section enrollment that is current for an
  i-Ready course, then `lead_teacher_staff_key`. No new key.
- It is blank where no i-Ready course exists (Camden, Miami, grades K to 4),
  which matches the APM dashboard today.

### 7. Percent progress and latest sitting (#4712)

- `int_assessments__benchmark_scores` gains
  `percent_progress_to_typical_growth`, `percent_progress_to_stretch_growth` and
  `is_latest_in_round` on its i-Ready branch, null on the other branches.
- The scores fact gains the same 3 columns on i-Ready overall rows, null on
  every other row.
- `is_latest_in_round` marks the latest sitting the fact keeps, per student,
  subject and round. The values come from the diagnostic's own per-sitting
  fields, not the `most_recent_*` fields #4712 rules out.

### 8. Economic disadvantage and gender (#6480)

- Pearson: `stg_pearson__njgpa` projects the fields it drops today, and
  `int_pearson__all_assessments` selects economic disadvantage, gender and a
  conformed `nj_ml_status`.
- Cambium: staging projects gender and `int_cambium__all_assessments` carries
  it.
- `int_assessments__state_nj_scores` carries `economic_disadvantage_status`,
  `is_economically_disadvantaged`, `nj_ml_status` and gender. The first two
  names match the parked SGP dashboard branch (PR #6486), so the two merge
  cleanly.
- The fact gains `is_state_economically_disadvantaged` and `state_gender` on NJ
  state rows.
- These are new columns in models kipptaf reads through `source()`, so CI needs
  staged copies from Newark, Camden and Paterson. That is a write to the shared
  staging datasets and needs Anthony's go-ahead at build time. If it stalls,
  this section moves to a follow-up PR and sections 1 to 7 merge without it.

### Across every section

- Every new mart column gets a description and a `contains_pii` tag: true for
  student-level values, false for `dim_courses.is_iready`.
- Every changed model with a unit test gets its fixtures updated; a mocked
  upstream that gains a column in this PR uses `format: sql`.
- Each section is checked by a dev build that selects the changed models, a
  comparison against production for rows that should not move, and the Cube
  tests and dry run.

## Owner decisions

Proposals for the data model owner. The build follows them unless told
otherwise.

1. Replace `is_state_current_multilingual_learner` with
   `is_state_multilingual_learner`, and do not store the `F1` to `F4` status on
   the fact.
2. Store `test_school_level` on the fact and drop `test_grade_range` from it.
3. Add `student_growth_percentile`, `is_state_economically_disadvantaged` and
   `state_gender` to the fact, null outside the rows that have them.
4. A flag on `dim_student_section_enrollments` for the current-year teacher, in
   place of a key on the fact; no new column for the current school.
5. `int_students__iready_exemptions` as a new domain model at student, region,
   year and subject.
6. Product names in mart columns: `is_magoosh`, `is_iready_exempt` and
   `dim_courses.is_iready`. R1 strips source names, but these flags mean nothing
   without them, and `is_sipps` is the precedent.
7. The 3 growth columns on the scores fact, named without the vendor.
8. `nj_ml_status` as the one conformed status across the two vendors.

## For the domain owner

- STAT's roster filter and the assessment roster sheet stay on current learners
  (`lep_status`). Say so if either should move to NJDOE's definition.
- The cohort line for the warning: 10 students.
- SIPPS exempts a student from i-Ready in both subjects. This is the rule today,
  carried over.

## Left to the builder

- Confirm `nj_ml_status` values in Cambium beyond `Y` and `F1` to `F4`, and
  whether raw Pearson NJGPA fills the status, economic and gender fields.
- Confirm Paterson's Pearson models, which do not use the package staging.
- Confirm the cohort line separates whole cohorts from single students before
  setting it.
- Confirm the rank that feeds `is_latest_in_round` picks a sitting the fact
  keeps; #4712 found about 50 student-years a year where i-Ready's own flag does
  not.
- Match `percent_correct`'s scale for the two percent columns and say which in
  the description.
- Measure how many current-year section enrollments lack
  `student_enrollment_key`, since the teacher join runs through it.
- Find which academic subject value the new rank partitions on, so it equals
  `dim_courses.academic_subject`.
- `int_students__course_enrollments` is read widely; expect a large CI
  selection.
- Rewrite the PR body: its row counts, test names and current-learner statements
  are out of date.

## Revision 2026-12-17: Pearson route and the multilingual learner rule

Planning found that the Pearson route in _Approaches_ cannot ship, and Anthony
Walters settled one rule. These replace the matching parts of sections 1 and 8.

- Pearson's score models are frozen: all 3 NJ districts disable them, so an edit
  to the Pearson package never builds. The student-group values are derived in
  `int_assessments__state_nj_scores` instead, which joins kipptaf's Pearson
  staging models to each score on region and `studenttestuuid`. The package
  models are not edited for Pearson. The data model owner reviews this join as
  an owner decision.
- `aligned_ml_status` is recomputed in `int_assessments__state_nj_scores` for
  both vendors, from one conformed `nj_ml_status`.
- A row counts as a multilingual learner when its status is `Y` or `F1` to `F4`,
  or when the file's own current-learner flag is `Y` with a blank status
  (decided December 17, 2026). Every value still comes from the state file.
- Pearson NJGPA files carry no status, economic or gender field. Those rows use
  the file's current-learner flag for multilingual learner, and stay null on
  economic disadvantage and gender.
- Section 8 splits in two. Economic disadvantage for both vendors and Pearson
  gender need only kipptaf. Cambium gender is the one part that needs a package
  edit and staged district copies.

## Revision 2026-12-18: data model owner review

The data model owner's December 18 review changes 2 columns. Where this section
and the text above disagree, this section wins.

- The fact stores 1 status column, `state_multilingual_learner_status`, in place
  of `is_state_multilingual_learner`. Its values are `Current`,
  `Exited within 4 years` and `Not ML`. Cube defines both readings over it: the
  current-learner flag, and NJDOE's group (`Current` plus
  `Exited within 4 years`).
- `int_assessments__state_nj_scores` builds the status as
  `multilingual_learner_status` from the conformed `nj_ml_status`, and
  `aligned_ml_status` now reads it. An exit code (`F1` to `F4`) wins when the
  file also flags the student as a current learner.
- PARCC and Pearson NJGPA files carry no exit codes, so their rows read only
  `Current` or `Not ML`.
- `dim_courses.is_iready` is dropped. It is a fixed mapping from the course
  title on the same row, so the APM Cube members define it. The rule must read
  the title, because Camden and Miami reuse the i-Ready course numbers for other
  courses.
