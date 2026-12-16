# KIPP Miami FAST Dashboard Data Model

## What is it?

The KIPP Miami FAST dashboard shows this year's Florida FAST progress-monitoring
results for Miami students in grade 3 and up, with last year's results for
comparison. School leaders and teachers use it to see who is proficient, who has
earned a learning gain since last spring, and which students sit just short of
either.

The Tableau workbook has 2 dashboards:

- **Overview**, for leaders: proficiency and learning-gain rates by school,
  grade, bucket or student group, with a roster under each chart.
- **My students**, for teachers: one class at a time, with big numbers, a group
  builder (level, sublevel, learning gain, bubble, bucket, reporting category)
  and a class roster.

Both read 1 model, `rpt_tableau__miami_fast`, through a Tableau extract. The
workbook is the `kipp_miami_fast_iready_analysis` exposure. The model is a view.

The design is in
`docs/superpowers/specs/2026-12-12-miami-fast-lean-rebuild-design.md`.

## Data model overview

```text
int_extracts__student_enrollments_subjects ───┐  roster: who, where, which subjects
int_students__course_enrollments ─────────────┤  teacher, course, section
int_fldoe__all_assessments ───────────────────┼─▶ rpt_tableau__miami_fast
int_assessments__fast_previous_year ──────────┤  last spring's PM3 and gain thresholds
int_fldoe__fast_standard_performance_unpivot ─┘  reporting categories
```

| model                                          | gives the dashboard                                                                                                     |
| ---------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `int_extracts__student_enrollments_subjects`   | The roster: 1 row per student and subject, with school, grade, ESE, ESOL, bucket and the FTE flags. Drives every row.   |
| `int_students__course_enrollments`             | The student's ELA or Math teacher, course and section that year (`rn_core_subject_year = 1`).                           |
| `int_fldoe__all_assessments`                   | The year's FAST scores per window: scale score, level, sublevel, proficiency, points to Level 3.                        |
| `int_assessments__fast_previous_year`          | Last spring's PM3 score, level and sublevel, the scale needed for a gain, the lowest-25% rank, and the sublevel floor.  |
| `int_fldoe__fast_standard_performance_unpivot` | 1 row per student, window and reporting category, with below, near or above the standard. A passthrough over kippmiami. |

Sublevels, the Level 3 floor, and the scale needed for a gain all come from the
i-Ready crosswalk Google Sheet (`stg_google_sheets__iready__crosswalk`).

## Terms

| term               | meaning                                                                                                                                                                                                 |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| FAST               | Florida Assessment of Student Thinking, the state's ELA and Math progress-monitoring test.                                                                                                              |
| PM1, PM2, PM3      | The 3 FAST windows: fall, winter, spring. PM3 is the state's end-of-year score.                                                                                                                         |
| Level              | FAST achievement level, 1 to 5. Level 3 and up is proficient.                                                                                                                                           |
| Sublevel           | A finer cut from the crosswalk sheet, 1 to 8. Sublevels 1 to 5 sit in Levels 1 and 2; 6, 7 and 8 are Levels 3, 4 and 5.                                                                                 |
| Prior PM3          | The student's PM3 score from last spring, in the same subject.                                                                                                                                          |
| Learning gain      | FLDOE's growth measure from last spring's PM3 to this window's score. See _Learning gains_.                                                                                                             |
| Lowest 25%         | `is_low_25`: last spring's percentile rank under .255.                                                                                                                                                  |
| Bucket             | `bucket`, Bucket 1 to 4, from the network's bucket assignments. Bucket 4 also holds students with no bucket.                                                                                            |
| ESE / ESOL         | `is_ese` is true for students coded SPED in Focus. `is_esol` is true for students coded LY, and null with no ESOL code.                                                                                 |
| New to KIPP        | `is_new_to_kipp`: the row's year is the student's first year at KIPP Miami (`year_in_network = 1`). Years count from Miami's own records, so a student who came from another KTAF region counts as new. |
| Current year       | `is_current_academic_year`: true on this year's rows, false on last year's.                                                                                                                             |
| Reporting category | A FAST reporting category: a group of standards FLDOE reports on. Math categories differ by grade.                                                                                                      |
| `rn_test_fast`     | 1 on one row per student, subject and window. Every student count in the workbook filters on it.                                                                                                        |

## Grain and population

One row per student, academic year, subject, window and reporting category.

- The population is Miami students in grade 3 and up (FAST starts at grade 3),
  on their enrollment for the year (`rn_year = 1`).
- Two years are kept: the current academic year (`current_academic_year`) and
  the one before it. Last year's rows let the workbook set a group, such as a
  grade or school, beside the same group last year. That compares groups, not
  the same students.
- Each student gets PM1, PM2 and PM3 rows in each subject whether or not they
  tested. A tested window has 1 row per reporting category. An untested window
  has 1 row with a null category.
- The uniqueness test covers `student_number`, `academic_year`, `discipline`,
  `administration_window` and `reporting_category`, at `error`.

Because a tested student repeats once per category, a count of rows is not a
count of students. Count distinct students where `rn_test_fast = 1`, and divide
percents by students with a score in the selected window. A count of this year
alone also filters on `is_current_academic_year`; without it, a student enrolled
both years counts twice.

## FAST scores only

The score join keeps `assessment_name = 'FAST'`. End-of-course scores, such as
Algebra 1, also arrive upstream as Math PM3. Without the filter a student who
took both would get 2 Math PM3 rows, and the uniqueness test would fail.

## The default window: `is_latest_window`

`is_latest_window` is true on the latest window that has any FAST score in the
year, worked out separately for each year and for ELA and Math. Before any score
loads it is true on PM1, so the workbook's default window always shows the
roster. Last year's rows mark PM3, so a default window must be read from this
year's rows only.

It moves on its own as soon as any Miami student has a score in a later window.
The first PM3 score flips the default to PM3 for every grade, including grades
whose PM3 scores have not loaded yet. Until they load, those grades show as
untested in the default view.

## Learning gains

`is_fldoe_growth` compares this window's score with the student's prior PM3. A
student with a prior PM3 earns a gain when any of these holds:

- This window's sublevel is higher than last spring's.
- This window's sublevel is 8 (Level 5).
- Last spring was Level 3 or 4 (sublevel 6 or 7), the sublevel is the same, and
  the scale score is higher.

Otherwise the student has no gain, and the flag is false. It is null when the
student has no prior PM3.

An untested student with a prior PM3 also gets false. A gain rate must count
only tested students, or it counts untested students as "no gain".

## Points to a learning gain

`points_to_learning_gain` is how many more scale points this window's score
needs to earn a gain. It is null when the student is untested, has no prior PM3,
or already has a gain. The target depends on last spring's level:

| prior PM3                       | target score                                                                            |
| ------------------------------- | --------------------------------------------------------------------------------------- |
| Level 1 or 2 (sublevels 1 to 5) | `scale_for_growth_prev_pm3`, the floor of the next sublevel up                          |
| Level 3 or 4 (sublevels 6, 7)   | The higher of last spring's score plus 1 and this grade's floor for last spring's level |
| Level 5 (sublevel 8)            | This grade's Level 5 floor                                                              |

The floors come from `prev_pm3_sublevel_scale_low` in
`int_assessments__fast_previous_year`: the lowest scale score of last spring's
sublevel, at the student's current grade.

The old workbook's `fast_scale_points_to_growth` (`points_to_growth` in
`int_fldoe__all_assessments`) is not the same measure, and this model drops it.
It measures the distance to the next sublevel from this window's score, not from
last spring.

## FTE flags

`is_enrolled_fte2`, `is_enrolled_fte3` and `is_enrolled_fte` say whether the
student was on the county FTE survey file for Survey 2, Survey 3, or both. They
come from `int_fldoe__fte_pivot` through `int_extracts__student_enrollments`.

The flags are false for every student until the FTE file has rows for the
current year. The workbook's FTE filter defaults to All for that reason: set to
true before then, it hides every student. A new source for the survey fields is
tracked in the TEAMster Asana task
[Miami FTE survey fields are blank for 2026-27](https://app.asana.com/1/913513768672/project/1205971774138578/task/1221439330239081).
The column change waits on it.

## Refresh

The model is a view. Dagster refreshes the workbook's extract every day at 2 AM
through the `kipp_miami_fast_iready_analysis` exposure (its `cron_schedule`),
once the exposure is enabled.

## Known caveats

- Grade 9 Math has no scale in the crosswalk sheet, so its sublevel floors and
  `points_to_learning_gain` are null. FAST Math ends at grade 8; grade 9 math
  scores are end-of-course tests, which this dashboard leaves out.
- A tested student with no ELA or Math course enrollment has no teacher. They
  count on Overview but not on My students.
- There is no row-level security. Anyone who can open the workbook can pick any
  school or teacher.

## Open questions for Miami

None of these changes the model's shape; each could change a definition.

1. Does the `is_fldoe_growth` rule match FLDOE's?
2. Is `fldoe_dynamic_percentile_rank < .255` the lowest 25% Miami uses?
3. ESOL: LY only, or LY plus LF (exited and still monitored)?
4. Should students with no bucket show as their own group instead of Bucket 4?
5. Is "close to a gain" within 6 points the right line?
6. Should the default window move to PM3 at the first PM3 score, or only once
   every grade's PM3 scores have loaded?
7. Grade 8 Math: most students do not take FAST Math. Should Algebra 1 scores
   count for them?
8. Grade 9 at Miami Tech has no FAST scores this year in either subject, though
   FAST ELA runs through grade 10. Are the scores missing from the file, or
   should these students be left off the dashboard?
