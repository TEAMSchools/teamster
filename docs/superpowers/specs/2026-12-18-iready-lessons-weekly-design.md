# i-Ready lessons weekly fact: design

Issue: #6696. Status: awaiting Anthony's approval. Size: a small change (1
domain model, 1 fact, their tests), so this is the short design.

## Intent

Cube needs i-Ready lesson results at the grain the APM Dashboard's published
"i-Ready Weekly" sheets use, so those sheets can be rebuilt on the marts. Today
the numbers exist only in `rpt_tableau__iready_apm`, which reads a dashboard
extract a mart may not read (A12).

## Goals

- `fct_iready_lessons_weekly`: 1 row per enrolled K-8 student, subject and
  school week, with lessons passed, lessons completed, percent passed, time on
  task, and whether the student passed at least 1, 2 and 4 lessons.
- The fact reads domain models only, never an `int_extracts__` model.

## Non-goals

- Lesson-level detail. Only the unpublished Roster sheets use it (#6696,
  December 14 comment).
- The Cube cube and view. Cristina builds those on this fact.
- Changing `rpt_tableau__iready_apm` or the dashboard.

## Anti-goals

- A fact that copies the extract's logic to match the dashboard. Matching is a
  validation goal; each difference is listed for the owner instead.
- A second model at the student, subject and week grain left behind.

## Approaches

1. **A new domain model for the enrolled weeks (chosen, Anthony, December 18).**
   `int_assessments__iready_lessons_weekly` crosses enrollment stints with
   school calendar weeks and attaches i-Ready's weekly row. The fact is a thin
   layer over it. No dashboard extract is read and no other mart's rules leak
   in. Cost: 1 new model.
2. Reuse `fct_student_attendance_enrollment_periods` for the enrolled weeks. One
   shared definition of an enrolled week, but a week with no membership day has
   no row there, lessons would inherit attendance's gaps, and one mart would
   build on another.
3. One row per i-Ready weekly row. Smallest build, but an enrolled student with
   no i-Ready row has no row, which departs from the grain settled on #6696.

## Design

### `int_assessments__iready_lessons_weekly` (domain model, build kind)

- Rows: `int_students__enrollment_stints` (grades K to 8, graduate placeholders
  out) joined to `int_students__calendar_week` on school, academic year and
  `_dbt_source_project`, for each week that overlaps the stint. Crossed with the
  2 i-Ready subjects, Math and Reading.
- Weeks stop at the current week. A future week has no row.
- Years start at the first academic year the weekly summary holds rows for.
- A student with 2 stints in 1 week (a mid-week transfer) gets 1 row: the stint
  covering the week's last enrolled day, latest entry date on a tie. This pick
  is the business rule, so it carries the A5 exemption with its reason.
- Left join to `stg_iready__personalized_instruction_summary` where
  `date_range = 'Weekly'`, on student, academic year, subject and
  `week_start_monday = date_range_start`. That source is unique on those keys
  today (0 duplicates in production).

### `fct_iready_lessons_weekly`

| Column                                                             | Meaning                                             |
| ------------------------------------------------------------------ | --------------------------------------------------- |
| `iready_lessons_weekly_key`                                        | Primary key: student, region project, subject, week |
| `student_enrollment_key`                                           | FK to `dim_student_enrollments`                     |
| `week_start_date_key`                                              | The week's Monday; date FK to `dim_dates`           |
| `subject`                                                          | Math or Reading                                     |
| `n_lessons_passed`, `n_lessons_completed`                          | i-Ready's weekly counts                             |
| `percent_lessons_passed`                                           | i-Ready's own weekly percent for the student        |
| `time_on_task_minutes`                                             | i-Ready's weekly minutes                            |
| `is_passed_1_lesson`, `is_passed_2_lessons`, `is_passed_4_lessons` | 0 or 1: lessons passed is at least 1, 2, 4          |

- **Percent passed is stored per student** (option A, Anthony, December 18).
  Cube averages it, which is what the dashboard does. It is null in a week with
  no completed lessons, so those weeks stay out of the average.
- **A week with no i-Ready row is blank, not zero.** Every measure and flag is
  null. This differs from the December 14 comment on #6696, which says zeros.
  The dashboard's own formulas return null for those students, so they are
  outside its denominator today; zero would move the numbers. In production this
  is 232 past student-subject-weeks this year and 6.8% last year.
- A week with an i-Ready row and nothing completed keeps its real zeros, and its
  flags are 0.
- The flags are stored verdicts on the event row, as `is_mastery` is, and are
  `int64` so Cube can sum and average them (R3).
- Default mart materialization (view). Every column is tagged for PII, and the
  fact is added to `cube.yml`'s `depends_on`.

### Retired

`int_topline__iready_lessons_weekly` is disabled, reads a dashboard extract and
sits at this grain. It is deleted with its properties file, after checking what
`int_topline__student_metrics` still says about it.

### Tests and validation

- Unit test on the domain model: a week with an i-Ready row, a week without one,
  a week with nothing completed, a mid-week transfer, a grade 9 student, a
  future week.
- Uniqueness on the fact's key and on the domain model's grain, both `error`.
- Validation: compare the fact with `rpt_tableau__iready_apm` in production for
  both years and list every difference in the PR for the APM owner.

## Owner decisions (for the data model owner, as proposals)

- The fact's grain and name, and its key inputs.
- `student_enrollment_key` as the only student FK, with school, grade and
  student reached through the enrollment.
- The mid-week transfer pick.
- Storing the 3 flags and i-Ready's percent on the row.
- The domain model's name and folder (`assessments/intermediate/`).

## Left to the builder

- Whether `subject` should be named and valued to match
  `fct_student_subject_status_annual.discipline`, so Cube can line the 2 facts
  up. Confirm the values and propose it under Owner decisions.
- Which regions i-Ready covers; a region with no i-Ready data keeps blank rows.
- Why the APM extract shows 0 i-Ready-exempt rows this year. Exemption is not a
  column on this fact; it is on `fct_student_subject_status_annual`.
- Measuring the view; propose a table only if a Cube read is too slow.
