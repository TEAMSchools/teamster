# KIPP Miami FAST dashboard: lean rebuild (Option B)

Date: 2026-12-12. Tracking issue: #6570 (the branch is not linked, so #6570
stays open until the workbook ships). Mockup: the "Lean rebuild options (Dec
12)" page of the
[KIPP Miami FAST Dashboard Mock-ups](https://claude.ai/artifact/Ho94QZ25xmuHDrVsRus6De),
board "Option B (chosen)".

## Why

The KIPP Miami FAST & i-Ready Analysis workbook has shown no current-year data
since Miami moved to Focus. Its dbt models and exposure were disabled on
2026-10-13. FAST PM2 scores for 2026-27 are now in prod, and Miami school
leaders and teachers need a view of them.

The old workbook is too large to revive as it was: 7 dashboards, 55 sheets, 3
data sources, and content for i-Ready, STAR, QAF and K-2. This rebuild keeps
what leaders and teachers use: charts of FAST results, the students under each
chart, a class roster, and a flexible way to group students.

## Goals

- A workbook with 2 dashboards, **Overview** and **My students**, on 1 data
  source: `rpt_tableau__miami_fast`.
- Every chart and big number filters a roster to the students it counts.
- Teachers can group their students by level, sublevel, learning-gain status,
  bubble status, bucket, or reporting category, and click a group to list it.
- The data refreshes every day through the existing exposure schedule.

## Non-goals

- i-Ready, STAR, QAF, and anything for K-2. The 2 K-2 models stay disabled.
- Standard-level mastery. Reporting categories are the finest grain shown.
- Prior school years. Last year appears only as each student's prior PM3 score.
- NJ regions.

## Anti-goals

- Rebuilding the old sprawl: separate Region, School and Teacher dashboards with
  the same chart copied onto each.
- A second data source.
- Small-cell suppression. This is an internal staff dashboard, and the user
  asked for every value to show, including groups under 10 students.

## Constraints

- Timeline: the dbt PR this weekend, then the workbook.
- 1 data source, read through a Tableau extract that Dagster refreshes daily at
  2 AM (`kipp_miami_fast_iready_analysis` exposure).
- Rule A2: `fct_assessment_scores_enrollment_scoped` has FAST scale score and
  level, but no sublevels, points to the next level, prior PM3, learning-gain
  flag, lowest 25% flag, or reporting categories. The rpt_ keeps reading domain
  and source `int_` models, and the PR links a new mart-gap issue (the user
  approved filing it).
- The workbook is built by editing the existing workbook's XML, following the
  `tableau-workbook-xml` skill: review copies go to a non-production project
  with a `ZZ-REVIEW` name, and production is published only after the user names
  production as the target and confirms.
- The workbook shows real student names to staff who can open it. The mockup
  uses made-up students only. Nothing from a real render goes into git, GitHub,
  or the artifact.

## Approaches considered

**Layout.** We mocked 3 layouts: A, one page for everyone; B, an Overview tab
for leaders plus a My students tab for teachers; C, a roster-first page. The
user picked B, with School/Grade and Bucket added to Group by and big numbers
added to My students. B gives leaders and teachers each a page built for them at
a cost of about 12 sheets.

**Data shape.** (1) Keep the model long by reporting category, as the old model
was, and count students with `rn_test_fast = 1`. (2) Pivot reporting categories
into columns. (3) Split categories into a second data source. We chose (1). Math
reporting categories differ by grade, so pivoted columns would change meaning by
grade. The user ruled out (3).

**Workbook build.** (1) Edit the existing workbook's XML. (2) The user builds it
in Tableau Desktop from this spec. (3) Generate a new workbook with the
`tableau-build` skill. The user picked (1). The `tableau-build` plugin is not
installed, so (3) was not available. (1) can reuse the existing data source
connection, the Group By and Student Grouping parameters, and the 2 filter
actions to the roster. It is also the riskiest part of the project (see
_Risks_).

## Data model: `rpt_tableau__miami_fast`

### Grain and rows

One row per student × subject × PM window × reporting category, for Miami
students in grade 3 and up enrolled in the current academic year. Each student
and subject gets PM1, PM2 and PM3 rows whether or not they tested. Tested rows
have one row per reporting category. Untested rows have 1 row with a null
category. `rn_test_fast = 1` marks one row per student, subject, and window;
every student count in the workbook filters on it.

Uniqueness test (`severity: error`): `student_number`, `academic_year`,
`discipline`, `administration_window`, `reporting_category`.

Filters: `region = 'Miami'`, `is_enrolled_y1`, `rn_year = 1`,
`academic_year = current_academic_year`, `grade_level >= 3`. The old model also
kept last year. That is dropped: last year is in the prior PM3 columns. (My
call: the user can ask for 2 years back.)

### Joins

- Driver: `int_extracts__student_enrollments_subjects` as `co`, cross joined to
  PM1, PM2, PM3.
- Teacher, as agreed:

  ```sql
  left join {{ ref("int_students__course_enrollments") }} as ce
      on co.student_number = ce.students_student_number
      and co.academic_year = ce.cc_academic_year
      and co._dbt_source_project = ce._dbt_source_project
      and co.schoolid = ce.cc_schoolid
      and co.discipline = ce.core_subject
      and ce.rn_core_subject_year = 1
  ```

  In prod for 2026, every tested row finds a teacher (1,896 of 1,896 at PM1,
  1,746 of 1,746 at PM2).

- Scores: `int_fldoe__all_assessments` on `fleid`, year, `discipline`, window
  (unchanged).
- Prior year: `int_assessments__fast_previous_year` on student, year, subject
  (unchanged). It has 2026 rows now that #6571 has shipped.
- Reporting categories: `int_fldoe__fast_standard_performance_unpivot`, restored
  from `c7be154b40^` with its properties file and its `sources-kippmiami.yml`
  entry. The prod table has 2026 PM1 and PM2 rows.

Removed: the i-Ready lessons CTE, the QAF CTEs, the i-Ready diagnostic join, and
the unused `scale_crosswalk` CTE.

### Columns

Listed by group. Renames are noted. Every column needs a description in the
properties file. Write the descriptions about what each column holds; the outage
history goes in the PR, not the descriptions.

- **Student:** `academic_year`, `student_number`, `fleid`, `lastfirst`,
  `grade_level`, `schoolid`, `school_name`, `school_abbreviation`, `gender`,
  `ethnicity`, `is_retained_year`.
- **Groups:**
  - `is_ese`: true when `spedlep = 'SPED'`.
  - `is_esol`: `lep_status`. It is true for students coded LY in Focus and null
    when Focus has no ESOL code.
  - `bucket`: renamed from `student_tier`, from `nj_student_tier`. Values are
    Bucket 1 to 4. Bucket 4 also holds students with no bucket assigned.
- **Subject and teacher:** `discipline`, `fsa_subject`, `course_number`,
  `course_name`, `section_number`, `teacher_name`, `teachernumber`.
- **Window:**
  - `administration_window`.
  - `is_latest_window`: new. True for the latest window that has any scores this
    year. The workbook uses it as the default window.
- **This window's score:** `assessment_name`, `test_code`, `achievement_level`,
  `fast_level_int`, `scale_score`, `fast_sublevel_name`, `fast_sublevel_number`,
  `is_proficient`, and `fast_scale_points_to_proficiency`. That last column
  holds the points to Level 3. It is filled for every Level 1 and 2 student and
  null at Level 3 and up.
- **Last spring:**
  - `prev_pm3_scale`, `prev_pm3_level_int`, `prev_pm3_sublevel_name`,
    `prev_pm3_sublevel_number`.
  - `is_prev_pm3_proficient`: new. True when the prior PM3 level is 3 or up.
  - `scale_for_growth_prev_pm3`, `fldoe_dynamic_percentile_rank`.
- **Learning gains:**
  - `is_fldoe_growth`: kept as the current SQL defines it.
  - `points_to_learning_gain`: new. It is
    `scale_for_growth_prev_pm3 - scale_score` when the student has a prior PM3
    and has not earned a gain. Otherwise it is null. Do not use
    `fast_scale_points_to_growth`: it measures the distance to the next sublevel
    from this window's score, not from last spring.
  - `is_low_25`: kept, `fldoe_dynamic_percentile_rank < .255`.
- **Reporting category:**
  - `reporting_category`: renamed from `standard_domain`.
  - `category_performance`: renamed from `mastery_indicator`. Drop the duplicate
    `mastery_number`.
- **Row flag:** `rn_test_fast`.

Dropped: every i-Ready and QAF column, `iready_subject`, `territory`, the FTE
flags, `is_present_fte2`/`is_present_fte3`, `gr3_retention_flag`, `lunchstatus`,
`team`, `year_in_network`, `enroll_status`, `iep_status`, `lep_status`,
`scale_score_prev`, `rn_year_fast`, and the remaining growth/proficiency target
columns, which the workbook does not use.

### Exposure and model config

- Remove `enabled: false` from `rpt_tableau__miami_fast` and from the
  `kipp_miami_fast_iready_analysis` exposure. Keep the exposure's name, so its
  Dagster asset and the 2 AM refresh schedule do not change. Drop the 2 K-2
  models from its `depends_on`, and change its label to "KIPP Miami FAST
  Analysis".
- The model stays a view.

## Dashboard design

Both dashboards are 1366 px wide. Fonts and colors follow the KIPP NJ | Miami
design system used in the mockup. Level colors: L1 `#e58f0a`, L2 `#fcd99b`, L3
`#b9caf0`, L4 `#2f5fc4`, L5 `#001e62`. Reporting categories: below `#e58f0a`,
near `#d6dde7`, above `#2f5fc4`. Every student count is a distinct count where
`rn_test_fast = 1`. Every percent of tested students divides by students with a
score in the selected window.

### Overview

1. **Filters**, in 1 row: School, Grade, Student group (All, ESE, ESOL, Lowest
   25%), Bucket, Subject (ELA or Math, single value), and Window (default: the
   latest window).
2. **3 KPI tiles**, for the selected window. Each shows the earlier window
   beneath it:
   - Proficient: Level 3 and up, out of students tested.
   - Learning gains: `is_fldoe_growth`, out of tested students with a prior PM3.
   - Lowest 25% gains: the same measure, among `is_low_25` students.
3. **Chart card.**
   - Show parameter (Levels or Learning gains) swaps between 2 sheets.
   - Group by parameter: School, Grade, School/Grade, Bucket, ESE, ESOL.
   - Levels: a 100% stacked bar per group, with Level 1 to 5 direct-labeled.
   - Learning gains: 2 bars per group, all students and lowest 25%.
   - Clicking a bar or segment filters the roster below.
4. **Roster:** Student, School, Grade, Teacher, ESE, ESOL, Lowest 25%, Bucket,
   Spring 2026 (prior PM3 level), PM1, PM2, Learning gain, Points to gain.

### My students

1. **Filters:** School, Teacher, Section, Bucket, Subject, Window.
2. **4 big numbers**, titled "This class at <window>". Each shows its earlier
   window and compares the class to its school and grade (School/Grade).
   Clicking one filters the class roster:
   - Proficient. The footer shows how many were proficient last spring.
   - Learning gains. The footer shows how many more are within 6 points of a
     gain.
   - Lowest 25%: learning gains. The footer shows how many still need a gain.
   - Bubble students: Level 2 and 10 points or fewer from Level 3. A line shows
     the percent proficient if they all reach Level 3, and how many of them are
     lowest 25%.
3. **Group builder.**
   - Student Grouping parameter: Level, Sublevel, Learning gain, Bubble, Bucket,
     Category.
   - Learning gain groups: Needs support; Close (within 6 points); Gain earned;
     No prior score.
   - Bubble groups: Level 3 and up; Bubble; More than 10 points.
   - Category groups: below the standard in each reporting category, plus "Not
     below in any". A student can sit in more than 1 category group.
   - Each group lists its students. Clicking a group header filters the class
     roster.
4. **Class roster:** Student, Section, ESE, ESOL, Lowest 25%, Bucket, Spring
   2026, PM1, PM2, Learning gain, Points to gain, To Level 3, plus 1 performance
   chip per reporting category.

### Workbook surgery

- Keep the `rpt_tableau__miami_fast` data source and update its column list to
  the model's.
- Reuse existing parts where they already do the job:
  - the Group By parameter (`[Parameter 1]`);
  - the Student Grouping parameter (`[Parameter 2]`);
  - the "Grouper > Roster" and "FAST bars > Roster" filter actions;
  - the Teacher FAST bars, grouping, KPI, and roster sheets, as starting points.
- Delete everything else: the Region, School, Teacher, K-2, Export and Landing
  Page dashboards, their sheets, every i-Ready, STAR and QAF calculation and
  parameter, and the 2 K-2 data sources.
- Every calculation that reads a dropped column is deleted or rewritten.
  `check_twb.py` runs against the untouched base after every edit.

## Risks

- **Hand-built XML for a build this size.** Desktop can refuse a file that
  Server accepted. Mitigation: the skill's loop on every edit (assert, edit,
  check, render), small commits of the workbook state, and the user opening the
  `.twbx` in Desktop before production.
- **Extract against a new column list.** The packaged extract has the old
  columns. The review copy needs an extract refresh against the new prod model
  before any render shows data, so the workbook build starts after the dbt PR
  merges. First probe: publish 1 sheet on the new column list, refresh, and
  render. Do this before building the rest.
- **Clicks and hovers cannot be rendered.** Filter actions, the parameter swaps,
  and the clear-on-switch behavior need a person to click through them.

## Open questions for Miami

None of these blocks the build. Each one changes a definition, not the layout.

1. Learning gain: confirm the current `is_fldoe_growth` rule matches FLDOE's.
2. Lowest 25%: confirm `fldoe_dynamic_percentile_rank < .255` is the group they
   use.
3. ESOL: LY only, or LY plus LF (exited and still monitored)?
4. Grade 8 math: only 43 tested at PM2. Do the rest take Algebra 1?
5. Bucket 4 includes students with no bucket. Show them as their own group?
6. Miami Tech grade 9 has no FAST scores at PM1 or PM2. Expected?
7. "Close" means within 6 points of a gain. Is 6 the right line?

## Done when

- The model builds in prod with 2026 rows and passes its uniqueness test.
- The model reproduces the mockup's numbers. For example, Royalty grade 5 ELA at
  PM2 has 133 tested, 53 proficient, 115 with a prior PM3, 50 with a gain, 22
  lowest 25% with a prior PM3, and 9 of them with a gain.
- The PR links the mart-gap issue and says `Refs #6570`.
- A review copy renders both dashboards for ELA and Math at PM2, with no `####`,
  blank labels, or overlapping zones.
- A person has clicked through every filter action and parameter on the review
  copy.
- Production is published only after the user's 2 confirmations.

## Revision, 2026-12-12: after approval

The user approved the spec above. These notes settle what a pre-plan review
found, plus the user's FTE direction. Where they differ from the body, they win.

- **FTE flags stay, on their current source.** Keep `is_enrolled_fte2`,
  `is_enrolled_fte3`, and `is_enrolled_fte`, read from
  `is_fldoe_fte_2`/`_3`/`_all` as the old model does. This replaces "the FTE
  flags" in _Dropped_. `is_present_fte2`/`is_present_fte3` (always null) stay
  dropped. Both dashboards keep the workbook's FTE filter on `is_enrolled_fte`,
  set to All: the county FTE file has no 2026-27 rows, so the old setting
  (`true`) would hide every student. A new FTE source is tracked in the TEAMster
  Asana task "Miami FTE survey fields are blank for 2026-27"; the column change
  waits on it.
- **Mart gap issue:** #6769.
- **`points_to_learning_gain` follows `is_fldoe_growth`.** It is the points this
  window's score needs to earn a gain, and null when the student is untested,
  has no prior PM3, or already has a gain:
  - Prior PM3 at Level 1 or 2 (sublevels 1 to 5):
    `scale_for_growth_prev_pm3 - scale_score`.
  - Prior PM3 at Level 3 or 4 (sublevels 6 and 7): to the higher of the prior
    PM3 score plus 1 and this grade's floor for the prior level.
  - Prior PM3 at Level 5 (sublevel 8): to this grade's Level 5 floor.
- **FAST scores only.** Algebra 1 and other end-of-course scores land as Math
  PM3 upstream; the score join keeps FAST only, so no student gets 2 Math PM3
  rows.
- **The exposure stays disabled until the production publish.** The dbt PR
  enables the model only. Re-enabling the exposure (with the `depends_on` and
  label changes in _Exposure and model config_) ships in a small PR at cutover,
  so Dagster never refreshes the old workbook against the new column list. The
  production publish overwrites the existing workbook under its current name, so
  its ID, URL, permissions and subscriptions stay.
- **Section:** read `cc_section_number`. `sections_section_number` is null on
  Focus rows.
- **`is_latest_window`** is computed per subject.
- **Layer-check baseline:** re-enabling the model brings back its source `int_`
  reads. Restore the baseline rows removed in 944597cf89 if #5812 is still open.
- **Row-level security:** none in this build, as the body says. A teacher can
  pick any teacher in the filter.
