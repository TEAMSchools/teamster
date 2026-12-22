# DIBELS Dashboard Data Model

## What it is

DIBELS 8 is a K-8 literacy assessment from the University of Oregon, given
through Amplify mCLASS. KTAF gives it three times a year to every student
(Benchmark) and in shorter rounds between those administrations to students who
scored below grade level (progress monitoring, PM). This family of models turns
Amplify's files and a handful of hand-maintained Google Sheets into the Tableau
Literacy Dashboard, the goal sheets academics set targets from, and the NJDOE
universal screener extract. School and regional leaders use the dashboard to see
who tested, who is on track, and who needs intervention.

Charlie Bini, the data model owner, owns the DIBELS intermediates and how they
are modeled. Anthony Walters owns the DIBELS business rules. Teaching and
Learning (T&L), through Marya Tambawala, decides the definitions and labels. For
the procedures behind anything on this page, see the `dibels-dashboard` skill in
`.claude/skills/dibels-dashboard/`.

## How it fits together

```mermaid
flowchart LR
    subgraph SRC ["Sources"]
        amp_bm["Amplify BM files\n(SFTP, archived API, SY24 DDS)"]
        amp_pm["Amplify PM files\n(SFTP, archived API)"]
        amp_aim["Amplify aimline file\n(SFTP)"]
        gs_exp["Expected Assessments\nV1 and by-levels"]
        gs_terms["reporting__terms"]
        gs_long["goals_long\n(UO benchmark goals)"]
        gs_found["Foundation goals"]
        gs_bmg["BM Goals (frozen)"]
        gs_pmg["PM goals (frozen)"]
        ill["Illuminate\nSight Words Quiz"]
    end

    bss["int_assessments__dibels_benchmark_student_summary"]
    all["int_assessments__dibels_all_assessments"]
    gate_i["internal gate\nint_google_sheets__dibels_expected_assessments"]
    gate_a["aimline gate\nint_google_sheets__dibels__expected_assessments_by_levels"]
    pmexp["int_google_sheets__dibels_pm_expectations"]
    roster["int_students__dibels_participation_roster"]
    pmx["int_assessments__dibels_pm_expected"]

    rpt["rpt_tableau__dibels_dashboard"]
    sw["rpt_tableau__sight_words_dashboard"]
    pmset["rpt_gsheets__dibels_pm_goal_setting"]
    bmcalc["rpt_gsheets__dibels_bm_goals_calculations"]
    njdoe["rpt_gsheets__njdoe_universal_screener_data"]
    tab(["Literacy Dashboard"])

    amp_bm --> bss
    gs_exp --> gate_i
    gs_exp --> gate_a
    gs_terms --> gate_i
    gs_terms --> gate_a
    gs_long --> gate_a
    gs_long --> pmexp
    gs_terms --> pmexp
    gate_i --> bss
    gate_i --> pmexp
    bss --> all
    amp_pm --> all
    amp_aim --> all
    gate_i --> all
    all --> roster
    bss --> roster
    gate_i --> roster
    gate_a --> roster
    all --> pmset
    pmexp --> pmset
    pmset -. "paste" .-> gs_pmg
    gs_pmg --> pmx
    all --> pmx
    bss --> pmx
    pmexp --> pmx
    gate_i --> pmx
    gate_a --> pmx
    roster --> pmx
    gs_found --> bmcalc
    all --> bmcalc
    bmcalc -. "paste" .-> gs_bmg
    amp_bm --> njdoe

    bss --> rpt
    all --> rpt
    gate_i --> rpt
    gate_a --> rpt
    pmexp --> rpt
    gs_pmg --> rpt
    gs_bmg --> rpt
    roster --> rpt
    pmx --> rpt
    ill --> sw
    gs_terms --> sw
    rpt --> tab
    sw --> tab
    gs_pmg --> tab
```

Dotted arrows are people copying rows from a calculation into a sheet. Those
pastes are deliberate: they freeze a goal once it is set.

Most models in the family are views. The tables are the Google Sheets staging
models and the three Amplify mCLASS intermediates
(`int_amplify__mclass__benchmark_student_summary` and its `_unpivot`, and
`int_amplify__mclass__pm_student_summary`, which carries the aimline file's
columns on each probe). A view is only as fresh as the tables under it, so a new
paste into a sheet reaches the dashboard only after its staging table rebuilds.

The diagram leaves out three shared models: the enrollment spine
(`int_extracts__student_enrollments_subjects`), which drives the dashboard's
three branches; the enrollment model the spine is built from
(`int_students__enrollment_stints`), which the participation roster and
`int_assessments__benchmark_expected_tests` read directly; and the school
calendar (`int_students__calendar_day`), which
`int_google_sheets__dibels_pm_expectations` counts school days from together
with `reporting__terms`. Dagster refreshes the Literacy Dashboard extract each
morning.

## Terms

### Assessments and seasons

- Benchmark (BM): the three administrations every student sits, BOY, MOY and EOY
  (beginning, middle and end of year).
- Progress monitoring (PM): short probes between benchmarks, in two PM seasons,
  `BOY->MOY` and `MOY->EOY`. EOY opens no PM season.
- Composite: the overall benchmark score and level (At/Above, Below or Well
  Below Benchmark). PM has no composite.
- Measure name code and measure standard: a measure name code is the skill
  (`NWF`, `ORF`, `PSF`, `WRF`, `Maze`); a measure standard is one score under
  it. `NWF` has two standards (Letter Sounds and Decoding) and `ORF` has two
  (Reading Fluency and Reading Accuracy). The rest have one.
- Academic year: labelled by the fall, so SY26-27 is `academic_year = 2026`.
  Academics label documents by the spring, so their "SY27" document describes
  `academic_year = 2026`.

### The two PM methods

Academics run both methods across K-8. They are not a primary and a fallback,
and results from both sit side by side in the dashboard.

- Internal method: our own goal. Each cohort (a region, grade, measure and
  season) gets one target line from its average benchmark score up to the grade
  level standard plus a pad, spread across the season by school days.
- Aimline method: Amplify's goal. Each student gets their own aimline from their
  own starting score, and Amplify publishes whether each probe is at or above
  it.
- `model_type`: which method a row belongs to, `BM`, `Internal` or `Aimline`.
  Every PM student appears once per method, so any PM count must filter
  `model_type`. `assessment_type = 'PM'` covers both methods. That holds for the
  roster, the expected model and the dashboard.
  `int_assessments__dibels_all_assessments` PM rows are 1 per probe and carry
  `model_type = 'PM'`: apply a method's gate there instead of filtering
  `model_type`.
- Probe-eligible: a student whose composite on the benchmark that opens the
  season was Below or Well Below Benchmark. Only probe-eligible students are
  held to PM goals.
- Cohort (`measure_standard_level`): on the aimline method, Below Benchmark and
  Well Below Benchmark students are separate cohorts, and each round can test a
  different set of measures for each. Benchmark has no cohorts, because
  Benchmark is what assigns students to them.

### Expectations and rounds

- Expected Assessments: the Google Sheet that says which measures each region
  and grade is expected to sit in each administration and round. It has two
  ranges: V1, which feeds Benchmark and the internal method, and by-levels,
  which feeds the aimline method and adds the cohort column.
- Gate: the intermediate model over each range. Every downstream model joins a
  gate to decide what a student owed.
- `assessment_include`: blank means live. Any value switches the row off, for
  example a round cancelled mid-year. Consumers filter
  `assessment_include is null`.
- `pm_goal_include`: blank means the measure is tested that round. `false` marks
  a scaffold row: a round where the measure was not tested but which still holds
  school days, so the internal method's target line stays continuous across the
  season.
- `pm_goal_criteria`: `AND` means a student must meet every measure the round
  tested. Blank means the older OR rule, where meeting any one complete measure
  was enough. The column never holds the string `OR`. From SY26-27 every row is
  `AND`.
- `LIT` and `PLIT`: codes on the `type = 'LIT'` rows of `reporting__terms`. A
  Benchmark window is named `BOY`, `MOY` or `EOY` with code `LIT1`, `LIT2` or
  `LIT3`. A PM round is named by its season with code `LITn` for round n, so the
  name is what tells a Benchmark window from a PM round with the same code.
  `PLITn` covers the school days between round n-1 and round n. The internal
  method counts school days in both, so every grade band on the internal method
  needs `PLIT` rows.
- Round number: one continuous sequence per region and year across both PM
  seasons (for example 1-4 then 5-8). Regions run different numbers of rounds on
  different dates, so round 4 can be in different seasons in different regions.
- `expected_round_label`: the season plus the round (`BOY->MOY: R4`). Use it,
  not the bare number, when comparing regions.
- `expected_round_selection`: reads `Current` on the latest round whose window
  has opened for that region and grade, and the round label everywhere else, so
  one filter follows each region to where it actually is. A PM round stays
  `Current` until the next round opens. A benchmark window is `Current` only
  while it is open, so after BOY closes, `Current` shows the PM round alone and
  a school that has not tested in that round reads 0%. A region with no opened
  round yet (Miami before its first PM round) has no `Current` rows at all.
- The `expected_*` columns: dimensions taken from the gate, filled on every row
  whether or not the student tested. The score-side columns (`period`,
  `measure_standard`, `assessment_grade` and so on) are null when nothing was
  sat.

### Testing states

- Fully Tested: the student sat every measure the round expected. A Benchmark
  round also counts as complete when the student has a composite score, even
  with a measure missing.
- Round Incomplete: the student sat some but not all of the round's expected
  measures.
- Not Tested: the student sat nothing in the round, or, at measure grain, did
  not sit that measure.
- `round_test_status` carries the round states; `measure_test_status` carries
  Tested or Not Tested per measure.
- `participation_group`: `Combo` marks the blend academics asked to see, every
  Benchmark row, the internal method for K-2, and the aimline method for grades
  3-8. Filter to `Combo` for one network participation rate without counting a
  student under both methods. The K-2 and 3-8 split is fixed in SQL.

### Goals and verdicts

- `benchmark_goal`: the University of Oregon's grade-level standard for a
  measure, grade and season. It is the same for every student and is taken from
  the `goals_long` sheet. A PM round is measured against the next benchmark's
  standard, so a `BOY->MOY` round uses the MOY standard.
- `benchmark_goal_padded`: `benchmark_goal` plus 3 words, academics' planning
  pad for the internal method. The internal method's at-grade-level verdict uses
  the padded figure; the aimline method uses the unpadded one.
- `starting_words`: a cohort's average benchmark score on a measure, the start
  of the internal target line.
- `cumulative_growth_words`: the internal target a score is compared against in
  each round. It climbs across the season and lands on `benchmark_goal_padded`
  in the season's last round.
- `aimline_value_by_date`: the point on the student's aimline on the day of the
  probe. Amplify judges the probe against this value. It climbs across the
  season.
- `aimline_season_student_goal`: Amplify's per-student target for the end of the
  season. It is not the grade-level standard and not what the verdict is judged
  against.
- `goal` (dashboard column): the moving target for either method,
  `cumulative_growth_words` on Internal rows and `aimline_value_by_date` on
  Aimline rows.
- `aimline_status`: Amplify's own verdict, `At or Above` or `Below`. It stops at
  the aimline criteria model; the dashboard shows the same verdict in academics'
  words.
- Meeting Aimline: Amplify says the student is at or above their aimline as of
  this round, that is, on pace. It does not mean they have reached their
  end-of-season goal.
- No Aimline Data: the student sat the probe but Amplify published no aimline
  verdict.
- Aimline categories: `Meeting Aimline, Meeting Benchmark`,
  `Meeting Aimline, Not Yet at Benchmark`, `Below Aimline`,
  `No Aimline Data, Meeting Benchmark`, `No Aimline Data, Not Yet at Benchmark`,
  plus `Not Tested` on the dashboard. Every measure a student sat carries its
  category, whether or not they have finished the round. The round column,
  `aimline_round_category`, adds `Round Incomplete` for a round the student has
  not finished. At or above benchmark wins outright, so a student at benchmark
  but below their aimline still reads `Meeting Aimline, Meeting Benchmark`.
- Trajectory: a comparison item (`aimline_trajectory_category` and two round and
  code columns) that academics' rules made identical to Aimline and Benchmark.
  It is being dropped.
- Grains: each verdict exists at measure standard, measure name code and round.
  Coarser grains are stricter, because a code needs every standard under it met
  and a round every code.
- Aimline history (`measure_standard_round_verdicts`): the season on one row,
  one character per round, `A` at or above (or Met on Internal), `B` below (or
  Not Met), `?` no aimline data, `.` not tested. For example `B-B-A`.
- Foundation goals: the percentage of students academics want At/Above (and the
  most they want Well Below) by MOY and EOY, per region, grade and population.
- BM goals: the counts of students each school and region must move to meet the
  foundation goals, frozen in the BM Goals sheet.
- Pads: `+3` words on the internal PM target; `+5` students on the expected
  At/Above count at BOY only; `x1.5` on the BM goal gap every season.
- `matching_season`: points the other way depending on the model. On
  `int_assessments__dibels_benchmark_student_summary` it is the PM season a
  benchmark opens (BOY gives `BOY->MOY`). On a PM row of
  `int_assessments__dibels_all_assessments` it is the benchmark season the round
  aims at (`BOY->MOY` gives `MOY`).

## Where the data comes from

| Source                                          | Owner                                         | Reaches                                                                                                                                                               |
| ----------------------------------------------- | --------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Amplify mCLASS BM file, SFTP (Newark account)   | Amplify; landed by Dagster                    | `int_amplify__mclass__benchmark_student_summary` → `int_assessments__dibels_benchmark_student_summary` → `int_assessments__dibels_all_assessments` → every view below |
| Amplify mCLASS BM and PM, archived API tables   | Data Team (frozen history)                    | Same chains as the SFTP files for earlier years. Archived PM probes carry no aimline and fall in no round window, so they reach no PM reader                          |
| Amplify DDS, SY24 grades 7-8 benchmark          | Data Team (frozen history)                    | `int_assessments__dibels_benchmark_student_summary` only                                                                                                              |
| Amplify mCLASS PM file, SFTP                    | Amplify; landed by Dagster                    | `int_amplify__mclass__pm_student_summary` → `int_assessments__dibels_all_assessments` (1 row per probe) → each method's gate                                          |
| Amplify aimline file, SFTP                      | Amplify; landed by Dagster                    | Joined onto each probe in `int_amplify__mclass__pm_student_summary` → the aimline method                                                                              |
| Expected Assessments V1 and by-levels           | Data Team enters; T&L decides the content     | The two gates → all three dashboard branches, the roster, goal setting                                                                                                |
| `reporting__terms`                              | Data Team enters; T&L sets PM dates           | Both gates (round windows) and `int_google_sheets__dibels_pm_expectations` (school days); the sight words term names                                                  |
| `goals_long`                                    | Data Team (copy of UO's published goals)      | `benchmark_goal` on both methods                                                                                                                                      |
| Foundation goals                                | T&L provides; Data Team enters                | `rpt_gsheets__dibels_bm_goals_calculations` only                                                                                                                      |
| BM Goals (frozen)                               | Data Team pastes                              | Dashboard BM branch goal columns                                                                                                                                      |
| PM goals (frozen)                               | Data Team pastes; T&L edits values            | The Internal rows of `int_assessments__dibels_pm_expected` and the dashboard Internal branch; the workbook also reads it directly                                     |
| Illuminate Sight Words Quiz repositories        | Schools enter in Illuminate                   | `rpt_tableau__sight_words_dashboard` only                                                                                                                             |
| Enrollment, school calendar, location crosswalk | SIS (PowerSchool, Focus for Miami); Ops sheet | See _Supporting models_                                                                                                                                               |

Amplify exports one network account, and its files land in the Newark district's
bucket (the SFTP models also union Paterson's copy). Region comes from matching
the file's school name to `int_people__location_crosswalk`, not from which
bucket a file landed in. A school the crosswalk does not know reads as a null
region rather than as missing rows; Ops fixes it by adding the school to the
locations sheet.

Amplify sometimes files results for 2 children under 1 student ID, or files 2
benchmark sittings for 1 ID on the same day. The mCLASS intermediates
(`int_amplify__mclass__benchmark_student_summary`,
`int_amplify__mclass__pm_student_summary`) drop every row in such a collision,
since neither row can be trusted. The drop changes reported counts, so it is a
business rule: Anthony Walters confirms it with T&L or replaces it. The student
shows as Not Tested until Amplify or the school moves the result to the right
student in mCLASS. A collision in the aimline file is dropped earlier, in its
kipptaf staging model (`stg_amplify__mclass__sftp__pm_student_summary_aimline`):
the probe stays, and its aimline status comes from the base PM file alone. That
model keys a probe on region, student, school year, PM period, measure, assessed
grade and probe number, so the same id in 2 regions is not a collision. The
mCLASS staging warn tests list the collisions to fix. A row that arrives through
both the network file and Paterson's archive file is not dropped. It fails the
intermediates' uniqueness tests instead, because that double is ours to fix, not
Amplify's.

The aimline file is read only from Newark's copy. Amplify exports one network
account into Newark's bucket, so that file already carries Camden, Miami and
Paterson schools; Paterson has no aimline file of its own. The aimline model
also reads `aimline_status` and `aimline_value_by_date` from the base PM file
and takes whichever file carries them, because Amplify has moved those columns
between files before.

## Dashboard: Literacy Dashboard

The Tableau workbook is the `literacy_dashboard` exposure in
`src/dbt/kipptaf/models/exposures/tableau.yml`. It reads two extracts,
`rpt_tableau__dibels_dashboard` and `rpt_tableau__sight_words_dashboard`, and
`stg_google_sheets__dibels_pm_goals` directly.

### `rpt_tableau__dibels_dashboard`

- What it shows: for every enrolled student, each DIBELS measure they were
  expected to sit in each Benchmark administration and PM round, the score if
  they sat it, whether they tested, and their verdicts against each goal.
- Grain: one row per student, expected measure standard, administration or
  round, and method (`model_type`). Rows are not guaranteed unique: a few PM
  keys repeat as identical rows. See _Duplicate dashboard rows_ under _Known
  issues_.
- Reads: the enrollment spine (`int_extracts__student_enrollments_subjects`,
  Reading only, enrolled statuses 0, 2 and 3, not self-contained, not out of
  district), then one `UNION ALL` branch for Benchmark and one for PM, below.
  Each branch left joins `int_students__course_enrollments` for the ELA teacher,
  course and section, for both PowerSchool and Focus (Miami). Both take the
  section `int_assessments__resolved_section_enrollments` resolves: per window
  for Benchmark, the same section the assessment marts use, so a student reads
  under the same teacher on the dashboard and in Cube (Charlie's call as data
  model owner, 2026-12-03); and per PM round for PM, anchored on the round's
  latest probe date, else its last day (Charlie's call, 2026-12-07). That
  section can be a later ELA section or, as a last resort, homeroom; `scheduled`
  still means the student has a primary ELA section. A Benchmark row whose
  resolved section has no school enrollment is dropped, score included, as Cube
  drops it; a row with no resolved section stays, and the PM branch does not
  apply the rule. `course_name` is the course-subject crosswalk sheet's standard
  label, and the Florida course codes live on that sheet, not in SQL. Miami's
  schedule comes from Focus from AY2026 and from the frozen PowerSchool archive
  before that. Do not swap the crosswalk join for a course-title search: ACCESS
  course titles shorten Language Arts to `LA`, so `LIKE '%LANG%'` misses them.
- Worth knowing:
  - Filter every PM view on `model_type`. Both PM methods emit a row for the
    same student.
  - Slice and filter on the `expected_*` columns, `region`, `school`,
    `grade_level_int` and the testing states. A score-side column (`period`,
    `measure_name_code`, `assessment_grade`) is null for untested students, so
    using it silently drops them and raises every rate.
  - Bind views to the `*_status` and `*_category` strings, not the numeric
    `met_*` flags. The flags are null for different reasons on each method; the
    strings name every state and are never null on a PM row.
  - The `*_status` and `*_category` columns form a grid: three grains (measure
    standard, measure name code, round) by four lenses (the method's own goal,
    benchmark, aimline and benchmark, trajectory). The last two lenses exist on
    Aimline rows only. Move the view's dimension with the grain, or a
    round-grain value repeats across measures and looks like a difference.
  - State the grain on every rate. "% not meeting aimline" at measure standard,
    at measure name code and at round are different numbers, and `ORF` at code
    grain runs well below `ORF` at standard grain because its two standards
    often disagree.
  - Report percent tested per measure standard per round, not pooled across the
    year. Reading Accuracy is only tested in `BOY->MOY` and Maze only in a few
    rounds, so a pooled or code-grain rate mixes different denominators.
  - Round-grain columns hold one value per student and round, forced by a window
    over the round and checked by the warn test
    `rpt_tableau__dibels_dashboard__round_columns_single_valued`.
  - The spine filter is `is_self_contained is not true`, not
    `not is_self_contained`. Focus records no self-contained placement, so the
    flag is null for every Miami student, and `not` would drop all of them.
    Consequence: NJ self-contained students are excluded, Miami's are not.
  - Round numbers are not unique across regions: Miami runs a different number
    of rounds per season, so filter on `expected_round_label`, not the bare
    round number.
  - On the Aimline dashboards the BAN tiles follow the Granularity selector, not
    the Comparison Item. Through the workbook's `BAN Category` calc they read
    `aimline_category`, `measure_name_code_aimline_benchmark_status` or
    `aimline_round_category`. The bars and the Category Status Over Time line
    follow the Comparison Item. The default is `Aimline and Benchmark`, which
    reads the same columns as the BANs. Under `Aimline` the bars read
    `measure_standard_goal_status`, which does not apply the benchmark-wins
    rule, so they show a higher below-aimline rate than the BAN on the same
    page.
  - The ⏳ Round Incomplete tile counts students who sat the measure in view and
    have not finished the round: `round_test_status = 'Round Incomplete'` and
    `measure_test_status = 'Tested'`. At Measure Standard and Measure those
    students also count in the tile for their verdict, so the tiles can add to
    more than 100%, by design. That stays true after the round's window closes,
    for every student who never finished it. At Round the tiles do not overlap,
    because an unfinished round reads `Round Incomplete` in
    `aimline_round_category`.
  - The Category Status Over Time line shows every round of one season, chosen
    by its own Trend Window control, not by the Admin Window filter.
  - The workbook filters `enroll_status = 0`, the student's status today, so a
    completed year shows only students who are still enrolled; see _Known
    issues_.
  - The dashboard's own rows read enrollment from the spine, a table rebuilt
    nightly. The participation roster and the Benchmark intermediate read
    enrollment live. A stint that is added, closed or re-dated after the spine's
    rebuild and before the dashboard's morning refresh can, until the next
    night, leave that student's rows without a round status or PM verdicts. If
    the stint is new or its start date changed, the student's Benchmark rows are
    missing, because the dashboard joins them to the spine on entry date.

#### BM branch

- What it shows: each Benchmark measure a student was expected to sit, their
  score and level, whether they completed the administration, and the school and
  region benchmark goal counts.
- Grain: student, expected measure standard, administration (BOY, MOY, EOY).
- Reads: `int_assessments__benchmark_expected_tests` for the expected measure,
  score and completion (see _Benchmark rows come from one intermediate_); the
  enrollment spine for student attributes; `stg_google_sheets__dibels_bm_goals`
  by school, grade and season (left join, so goal columns are null until the BM
  Goals paste lands); the resolved section for the teacher (left join).
- Worth knowing: PM columns are null here. The goal columns come only from the
  frozen BM Goals sheet; nothing on the dashboard reads the foundation goals
  sheet, which is why the BM goals process has two pastes. The direct read of
  the goals `stg_` model is a legacy edge, tracked in
  `src/dbt/kipptaf/standard-baseline.tsv`; a new goal read goes through
  `dim_assessment_goals`.

#### Internal branch

- What it shows: each measure a probe-eligible student was expected to sit in
  each internal PM round, the score, the round's target (`goal`), and the
  verdicts from the Internal rows of `int_assessments__dibels_pm_expected`.
- Grain: student, expected measure standard, PM season, round.
- Reads: `int_google_sheets__dibels_pm_expectations` (tested rounds only);
  `stg_google_sheets__dibels_pm_goals` (inner join, so a region and season with
  no pasted goals has no Internal rows); the student's composite row in
  `int_assessments__dibels_all_assessments` with
  `overall_probe_eligible = 'Yes'` (inner join); then left joins to the probes
  the internal gate keeps, the roster's Internal rows and the round results (the
  expected model's `pm_results` step).
- Worth knowing: `goal` is `cumulative_growth_words`. `benchmark_goal_gap` is
  the score minus the unpadded standard, so its sign follows
  `met_admin_benchmark_goal_unpadded`, not the padded `met_admin_benchmark_goal`
  the Internal verdicts use. `met_admin_benchmark_goal_unpadded` is not bound to
  any view on purpose. A cancelled round still appears here; see _Known issues_.

#### Aimline branch

- What it shows: each measure an eligible student's cohort was expected to sit
  in each aimline PM round, the score, the aimline target, and the verdicts and
  categories from the Aimline rows of `int_assessments__dibels_pm_expected`.
- Grain: student, expected measure standard, PM season, round.
- Reads: `int_assessments__dibels_benchmark_student_summary` (one row per
  measure, filtered to `rn_pm_eligibility = 1` for one row per student per
  benchmark administration) for eligibility and cohort;
  `int_google_sheets__dibels__expected_assessments_by_levels` matched on the
  student's own cohort (inner join); then left joins to the probes the aimline
  gate keeps, the roster's Aimline rows and the round results (the expected
  model's `pm_results` step).
- Worth knowing: `goal` is `aimline_value_by_date`. The season goal and its gap
  (`aimline_season_student_goal`, `aimline_season_student_goal_gap`) stay in the
  extract but academics asked that they not be shown anywhere; the roster view
  shows `benchmark_goal` and `benchmark_goal_gap` instead.
  `aimline_cohort_level` names the student's cohort. `aimline_round_category`
  takes Not Tested and Round Incomplete from the roster, so a student who
  skipped a measure still gets a round state on that row.
  `aimline_trajectory_category` is computed in this branch and is being dropped
  with Trajectory.

### `rpt_tableau__sight_words_dashboard`

- What it shows: Sight Words Quiz results from Illuminate, each sight word on
  each quiz, for the students in the quiz's grade.
- Grain: one row per quiz, sight word and student. Students in the quiz's grade
  get a row whether or not they took it (`value` is null if not). A second set
  of rows, `is_replacement = true`, carries students who took a quiz written for
  a different grade than their own.
- Reads: `int_illuminate__repositories` (scope `Sight Words Quiz`) with its
  fields, grade levels and `int_illuminate__repository_data`;
  `stg_google_sheets__reporting__terms` (network `RT` terms) for the term name;
  `int_extracts__student_enrollments_subjects` (Reading, one row per student per
  year).
- Worth knowing: it is not DIBELS data; it shares the workbook. Paterson is
  excluded. It has no year filter in SQL.
- New quizzes: each quiz Teaching & Learning creates in Illuminate is a new
  repository, and the data team adds each one by hand in the places listed in
  `src/dbt/kipptaf/models/illuminate/CLAUDE.md`. A quiz nobody added still
  appears, because its words and grade load for every repository, but every
  student shows as untested and the DeansList sight words extract leaves it out.
  The warn test
  `stg_illuminate__dna_repositories__repositories__sight_words_have_scores`
  flags a current-year quiz with no scores a week after its date administered.
- Rollover: ask the Managing Director of Teaching & Learning (Sabine Vilsaint)
  whether the dashboard is still used, then move its academic year to the
  current year in the workbook.

## Process: PM goal setting

Sets the internal method's per-round targets for one PM season, and freezes
them. `rpt_gsheets__dibels_pm_goal_setting` (the
`google_sheets__dibels_pm_goals` exposure in `google-sheets.yml`) computes them;
`stg_google_sheets__dibels_pm_goals` holds the frozen copy.

### What triggers it

A region's BOY Benchmark window closes (for the `BOY->MOY` season) or its MOY
window closes (for `MOY->EOY`). The window dates are in `reporting__terms`.
Regions close on different days, so each region is set separately. The season's
PM rows must already be in Expected Assessments V1 and `reporting__terms`, or
the view returns nothing.

### Inputs

- Benchmark scores for the current academic year from
  `int_assessments__dibels_all_assessments`: Benchmark rows only, measures only
  (not the composite), probe-eligible students only.
- `int_google_sheets__dibels_pm_expectations`: each round's measures, school
  days (`pm_round_days`, counted from `LIT` and `PLIT` windows on the
  SIS-neutral school calendar), the season's total days (`pm_days`), and
  `benchmark_goal` from `goals_long`.

### Steps

1. Check the date against `reporting__terms`. Include only regions whose window
   has closed, and tell the requester which regions are left and when each
   closes.
2. Query the view in BigQuery, filtered to the current year, the season the
   finished benchmark opens, and the ready regions. It is a view, so nothing
   needs running first.
3. Confirm the result has one row per region, season, grade, measure and round.
4. Paste the rows into the PM goals sheet, appending. Never regenerate a region
   and season already there.
5. After the staging table rebuilds, run the paste checks in the skill's
   `references/diagnosing.md`: rows equal distinct rows, each season's last
   round equals `benchmark_goal_padded`, earlier rounds equal the running sum,
   and `benchmark_goal` matches `goals_long`.

The calculation, per region, grade, measure and round:

- `starting_words` = the average benchmark score of probe-eligible students.
- `required_growth_words` = `benchmark_goal_padded` minus `starting_words`.
- `round_growth_words_goal` = the round's share of the growth, in proportion to
  its school days out of the season's; the season's first round also adds
  `starting_words`, so every running total is a level a raw score can be held
  against.
- `cumulative_growth_words` = the running total, with the season's last round
  set to `benchmark_goal_padded` exactly.

A worked example, grade 1 Decoding in one region: the cohort averaged 3 words at
BOY, the padded standard is 17, so 14 words are owed across 70 school days.
Round 1 (28 days) gets about 6 words of growth plus the starting 3, so a target
of 9; rounds 2 and 3 add 4 and 1; round 4 lands on 17. Decoding was not tested
in rounds 1 and 2 (`pm_goal_include = false`), but those rows still carry their
days, which is why round 3, the first round it was tested, already sits at 14.

### Outputs

`stg_google_sheets__dibels_pm_goals`, read by the Internal branch of
`int_assessments__dibels_pm_expected` (which compares each score to
`cumulative_growth_words`), by the dashboard's Internal branch, and by the
workbook directly. The dashboard and workbook reads are legacy edges, tracked in
`src/dbt/kipptaf/standard-baseline.tsv`; a new goal read goes through
`dim_assessment_goals`.

### Who runs it and when

The Data Team, twice a year per region, the day after that region's BOY and MOY
windows close. Once pasted, a season's goals are never recalculated, even if a
round is later cancelled. If a goal value has to change, academics edit it on
the sheet. The procedure, including the query to hand over, is in the skill's
`references/goal-setting.md`.

## Process: BM goals

Turns academics' foundation goals into the counts of students each school and
region must move, and freezes them for the dashboard. The loop passes through a
person twice.

```text
Foundation goals sheet            <- first paste, once a year
  -> stg_google_sheets__dibels_foundation_goals
    -> rpt_gsheets__dibels_bm_goals_calculations
      -> BM Goals sheet           <- second paste, per region, BOY and MOY
        -> stg_google_sheets__dibels_bm_goals
          -> rpt_tableau__dibels_dashboard (BM branch)
```

`rpt_gsheets__dibels_bm_goals_calculations` is the
`google_sheets__dibels_bm_goals` exposure in `google-sheets.yml`.

### What triggers it

T&L shares the year's foundation goals (the first paste). Then each region's BOY
and MOY Benchmark windows closing (the second paste, per region).

### Inputs

- Foundation goals: T&L's goal sheet gives each goal as a range. The At/Above
  goal takes the low end and the Well Below goal the high end. A generator
  script in the skill turns T&L's sheet into rows.
- Composite scores for the current year from
  `int_assessments__dibels_all_assessments`, BOY and MOY only.
- `int_extracts__student_enrollments` for school, IEP status and MLL status.

### Steps

1. Generate foundation goal rows from T&L's sheet with the skill's script,
   resolve every warning, and paste them into the foundation goals sheet.
2. Rebuild and check the staging table by year, region and population.
3. For each region whose window has closed, query
   `rpt_gsheets__dibels_bm_goals_calculations` (current year only) and check
   which regions the BM Goals sheet already holds for the year.
4. Paste only the missing regions into the BM Goals sheet. A region already
   there stays frozen.
5. Check the dashboard by year: a year with Benchmark rows and no `admin_goal`
   is a missing second paste.

The calculation, per school and per region, grade and season, for All students,
students with IEPs and MLL students:

- Counts of students At/Above and Below or Well Below, from the composite.
- Expected At/Above = `ceiling(students x foundation goal)`, plus 5 at BOY.
- Gap = (expected minus actual At/Above) x 1.5. A negative gap means the school
  already meets the goal.
- A BOY row is measured against the MOY goal and an MOY row against EOY. Grades
  6-8 have EOY goals only, so the model reuses the EOY goal at BOY for them.

### Outputs

`stg_google_sheets__dibels_bm_goals`, joined into the dashboard's BM branch as
`admin_goal`, `admin_goal_grade_range`, `admin_goal_season` and the
`n_admin_season_*` counts.

### Who runs it and when

The Data Team: foundation goals once a year when T&L sends them, BM Goals per
region after its BOY and MOY windows close. The headcounts come from live data,
so regenerating a region later silently replaces figures already reported
against. Replace a whole year only when the calculation itself was wrong. Miami
has foundation goals from AY2026 and follows the same process; its earlier BM
goals rows were entered by hand. The procedure is in the skill's
`references/goal-setting.md`.

## Process: NJDOE universal screener extract

`rpt_gsheets__njdoe_universal_screener_data` reshapes the current year's NJ K-3
benchmark results into the layout NJDOE's universal screener collection asks
for, with each region's district and school codes. It belongs to this family
until the Data Team has a data-sharing agreement with NJDOE that lets the state
pull directly from Amplify. It has its own reference page,
[NJDOE universal screener](njdoe-universal-screener-data-model.md).

## Supporting models

### Family models

| Model                                                                                                         | Role                                                                                  |
| ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| `stg_amplify__mclass__{api,sftp}__benchmark_student_summary`                                                  | Amplify BM files, one union per feed                                                  |
| `stg_amplify__mclass__{api,sftp}__pm_student_summary`, `..._sftp__pm_student_summary_aimline`                 | Amplify PM and aimline files                                                          |
| `int_amplify__mclass__benchmark_student_summary`, `..._unpivot`                                               | BM wide and one row per measure, with region from the crosswalk                       |
| `int_assessments__dibels_benchmark_student_summary`                                                           | Benchmark scores through the internal gate, composites, eligibility, cohort           |
| `int_amplify__mclass__pm_student_summary`                                                                     | PM probes with the aimline file's columns, region and Miami's id mapping              |
| `int_assessments__dibels_all_assessments`                                                                     | The one place to read DIBELS scores: Benchmark rows, and 1 row per PM probe           |
| `stg_google_sheets__dibels_expected_assessments`, `stg_google_sheets__dibels__expected_assessments_by_levels` | The two Expected Assessments ranges                                                   |
| `int_google_sheets__dibels_expected_assessments`, `int_google_sheets__dibels__expected_assessments_by_levels` | The two gates, with round windows from `reporting__terms`                             |
| `int_google_sheets__dibels_pm_expectations`                                                                   | Internal PM rounds with school days and `benchmark_goal`                              |
| `stg_google_sheets__dibels_goals_long`, `_foundation_goals`, `_bm_goals`, `_pm_goals`                         | The goal sheets                                                                       |
| `int_students__dibels_participation_roster`                                                                   | Did each student sit what they owed, per round and method                             |
| `int_assessments__dibels_pm_expected`                                                                         | Every PM measure expected under each method, sat or not, with the verdicts and labels |
| `int_assessments__benchmark_expected_tests`                                                                   | Every Benchmark measure a student was expected to sit, tested or not                  |
| `int_assessments__benchmark_goals`                                                                            | Foundation goals by administration, with grades 6-8's EOY goal at MOY                 |
| `int_assessments__resolved_section_enrollments`                                                               | The one section each score and expectation is reported under; the dashboard's teacher |
| `int_assessments__goals`                                                                                      | Every goal sheet at its own grain; the BM Goals sheet's school and region counts      |
| `bridge_assessment_expectations_{enrollment,student}_scoped`, `dim_assessment_goals`                          | The marts; see _The DIBELS marts_                                                     |

`int_assessments__dibels_all_assessments` carries scored rows only. An expected
round with no score does not become a row there; the roster and the dashboard,
which drive off the gates, supply Not Tested.

Its PM rows belong to no method. Each is 1 published probe, with the round its
device date falls in (null outside every round window), both methods'
eligibility columns, and `rn_highest`, which ranks a student's probes of a
measure in a round: highest score, then the later day, then the higher probe
number. Every reader applies a method gate before it counts:

- Internal: `is_internal_gate_probe` (`rn_highest = 1` and
  `overall_probe_eligible = 'Yes'`), and the measure on the internal Expected
  Assessments rows for that region, grade, season and round.
- Aimline: `rn_highest = 1`, and the measure on the by-levels rows for that
  region, grade, season, round and the probe's
  `overall_aimline_composite_level`.

The roster and `int_assessments__dibels_pm_expected` each apply these gates in a
CTE of their own. A PM count without a gate counts every probe, including the
ones no method kept.

### Benchmark rows come from one intermediate

The dashboard's Benchmark rows read `int_assessments__benchmark_expected_tests`.
It holds the enrollment filter, the gate join, the stint pick, the score and the
roster join. The dashboard adds student attributes from the enrollment spine,
the BM Goals sheet's columns, and the resolved section's teacher. The
expectation bridges and `fct_assessment_scores_enrollment_scoped` read the same
model, not an `rpt_`. It is a table, built nightly after Amplify's daily file
loads and ahead of the dashboard's refresh, on the same tick as the PM
intermediate below.

A student holds one Benchmark sitting per window. When mCLASS holds sittings at
two grades in one window, `int_assessments__dibels_benchmark_student_summary`
keeps the one at the student's SIS grade (their latest enrollment stint in the
year), and otherwise the later one. A warn test on
`int_amplify__mclass__benchmark_student_summary` lists the pair for deletion in
mCLASS. A student who sat only at a grade other than the enrolled grade keeps
that score. mCLASS's own enrollment grade can be wrong, so no rule reads it: the
SIS grade is the source of truth, and PM probes count at the grade of the
Benchmark sitting kept.

This rule is academics' (December 2026, approved under #6508, built in #6606),
not ours: do not "correct" it. The SIS-grade sitting wins even when it holds
fewer scores than the other sitting. The student then reads Not Tested on the
measures only the other sitting covered, and drops out of progress monitoring
for that season if the SIS-grade sitting has no composite. The fix for such a
student is in mCLASS.

Because the pick needs the SIS grade,
`int_assessments__dibels_benchmark_student_summary`,
`int_assessments__dibels_all_assessments` and
`int_assessments__dibels_pm_expected` are domain models in
`models/assessments/intermediate/` (dataset `kipptaf_assessments`).

### PM rows come from one intermediate

The dashboard's PM rows, both methods, read
`int_assessments__dibels_pm_expected`. It holds one row per student, academic
year, PM season, round, expected measure standard and method (`model_type`),
whether or not the measure was sat. It is a table, built nightly after Amplify's
daily file loads and ahead of the dashboard's refresh. A file that loads after
the build reaches the dashboard a day late.

It holds the enrollment filter, each method's expectations and gate, the stint
pick, the score, the verdicts, the round columns and the roster join. The
methods differ only in who and what is expected:

- Internal: the PM expectations sheet by region and grade. A row also needs a
  goal on the frozen PM Goals sheet and a probe-eligible Benchmark composite. An
  expected measure with no goal row is not in the model, as on the dashboard
  before.
- Aimline: the by-levels sheet, for students whose composite for the season was
  Below or Well Below Benchmark, at their cohort level.

A column only one method has is null on the other method's rows. The dashboard
adds student attributes from the enrollment spine and the teacher of the section
the resolver picks for the student and round. The scores fact reads the same
model through `int_assessments__benchmark_scores`, without reading an `rpt_`.

It reads enrollment from `int_students__enrollment_stints`, as the roster and
the Benchmark intermediate do. The stint is picked from every enrollment stint,
and the dashboard then joins the picked stint to the spine's Reading row. A
picked stint with no Reading row on the spine drops from the dashboard; it does
not move to another stint. The round columns are worked out before that join.
The Benchmark rows work the same way. The dashboard model holds no stint pick of
its own.

In both intermediates, a stint overlaps a window through `last_enrolled_date`,
the last day the student was enrolled. A student whose last enrolled day is the
day before a window opens is not expected to test in it.

### Shared upstreams

- `int_extracts__student_enrollments_subjects`: the enrollment spine for the
  dashboard and sight words, a table rebuilt nightly; also carries each
  student's DIBELS composites and eligibility.
- `int_students__enrollment_stints`: enrollment for the participation roster and
  `int_assessments__benchmark_expected_tests`, read live. The spine is built
  from it, through an hourly enrollment table, so they differ only by what
  changed since the hourly build that fed the spine's last rebuild. Neither may
  read the spine: the DIBELS marts will read them, directly or through the
  criteria models, and a mart may not reach an `int_extracts__` model.
- `stg_google_sheets__reporting__terms`: Benchmark and PM round windows, and
  sight words term names.
- `int_students__calendar_day`: in-session days, from PowerSchool for NJ and
  Focus for Miami, for the internal method's day counts.
- `int_people__location_crosswalk`: maps Amplify school names to school and
  region.
- `int_students__school_directory`: which schools count toward a region's day
  counts (K-8, not recruiting-only rows).

### Also read by

- `int_assessments__dibels_all_assessments` is also read by
  `dim_assessment_administrations`, `dim_assessments`,
  `fct_assessment_scores_enrollment_scoped`, `rpt_tableau__mtss_rti`,
  `rpt_gsheets__mtss_rti`, `rpt_gsheets__kippmiami_payout_roster`,
  `rpt_gsheets__assessment_roster`,
  `int_extracts__student_enrollments_subjects`,
  `int_reporting__promotional_status`, `rpt_deanslist__reading_levels`, and
  `int_assessments__score_anchors`. Most are safe from the one-row-per-method
  change only because they filter Benchmark or the composite; when touching one,
  state its `model_type` scope. `int_assessments__benchmark_scores` reads PM
  probes too, with the gate under _PM scores in the marts_.
- `int_assessments__dibels_benchmark_student_summary` is also read by
  `int_extracts__student_enrollments_subjects`.
- `int_amplify__mclass__benchmark_student_summary` is also read by
  `rpt_gsheets__njdoe_universal_screener_data`.

## The DIBELS marts

Three marts carry the Benchmark and progress monitoring (PM) expectations and
goals for Cube. They read the same intermediates as the dashboard, so a student
expected on the dashboard is expected in the marts. PM rows are described under
_PM rounds in the marts_ below.

| Mart                                               | One row per                                                                     | What it gives                                                                                                                 |
| -------------------------------------------------- | ------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `bridge_assessment_expectations_enrollment_scoped` | Student, Benchmark window and test level, for a student with a resolved section | The section enrollment the window is reported under                                                                           |
| `bridge_assessment_expectations_student_scoped`    | Student and Benchmark window, for a student with no resolved section            | The student                                                                                                                   |
| `dim_assessment_goals`                             | Benchmark window, school and grade (DIBELS rows)                                | Students needed At or Above Benchmark, school and region, for All Students, IEP and MLL, and the counts the goal was set from |
| `dim_assessment_goals`                             | PM round, measure, school and grade (DIBELS PM rows)                            | The internal method's word goals for the round                                                                                |

DIBELS rows on the bridges are the ones whose administration's assessment has
`type = 'dibels'` in `dim_assessments`. Benchmark rows are the DIBELS rows whose
administration has `test_type = 'Benchmark'`; the rest are PM rows. A window
lands on one bridge or the other, never both. The section is the one
`int_assessments__resolved_section_enrollments` picks, the same section the
scores fact and the dashboard's teacher use.

DIBELS Benchmark administrations and the DIBELS assessment carry `test_type`
`Benchmark`, so PM rounds can sit beside them. On the scores fact the Composite
is the `overall` row and each measure (ORF, NWF and the rest) is a `standard`
row, with the measure in `response_type_code`. Before 2026-12-11 the measures
were `group` rows.

The enrollment-scoped bridge also carries `response_type_code`, the level of the
test a row covers. Null means the whole test, and every Benchmark row is null. A
score row reaches the expectation at its own level, so a Composite reaches its
window's expectation and goal, and a measure row reaches neither. Counting from
the expectation side still reads every score of the window (see below).

A region goal is the sheet's own value. It is not the sum of the region's school
goals, so a region total never comes from adding school rows. A school row
carries `location_key`; a region row carries `region_key`. A goal the sheet
leaves blank has no row; the sheet holds no IEP or MLL goals yet. A school the
locations sheet does not list has no row, and its region count is left out of
the region goal, until the goals sheet names the school by its abbreviation.

A DIBELS Benchmark goal row sits on the window the goal is set at (the BM Goals
sheet's `period`), and the goal is met at the next window (its
`benchmark_goal_season`): set at BOY, met at MOY; set at MOY, met at EOY; never
set at EOY. Beside the students needed, the row carries the counts the goal was
set from, frozen when T&L set it, for the workbook's Mobility sheets:
`school_students_count` (students in the grade),
`school_students_at_above_count`, and the sheet's own gap,
`school_students_at_above_gap` and `region_students_at_above_gap`. A region's
students and At or Above counts are the sum of its school rows on every sheet
group, so no column holds them; sum the school columns. The frozen counts are
not today's counts from the scores fact: students move and scores arrive late,
so the two differ on many school rows. Below or Well Below is the students count
less the At or Above count on every sheet row, so no column holds it either. The
gap is T&L's entry: it is 1.5 times the students needed less the At or Above
count on most rows, but not all, and the region's gap is not the sum of its
schools' gaps, so both are kept as entered.

### Counting Tested, Round Incomplete and Not Tested from the marts

1. Take the DIBELS Benchmark rows of both bridges (administration `test_type`
   `Benchmark`). Each is one student owing one Benchmark window. Without the
   `test_type` filter the count takes in PM rows too.
2. For an enrollment-scoped row, take the student's score rows from
   `fct_assessment_scores_enrollment_scoped` on `assessment_administration_key`
   and `student_section_enrollment_key`. A bridge row with a null
   `response_type_code` takes every score row of the window; one with a code
   takes only score rows with that code.
3. Fully Tested: an `overall` (Composite) score. Round Incomplete: some score
   rows but no Composite. Not Tested: no score rows.

Every Benchmark window expects a Composite, and mCLASS gives one whenever a
student sits every expected measure. So "has a Composite" and "sat every
expected measure" pick out the same students, and the count needs no list of
expected measures. A full round with no Composite would read Round Incomplete.

A sitting with no Composite comes from Amplify with no date. The scores fact
keeps it on the window's last day, so a count from the marts finds these Round
Incomplete students; see _A Benchmark sitting with no Composite has no date_
under _Known issues_.

A student-scoped row has no score in any scores fact today; see _Sectionless
DIBELS scores are in no scores fact_ under _Known issues_.

### Level growth between Benchmark windows

The composite growth sheets compare a student's level in 2 windows. Each DIBELS
Benchmark score row in `fct_assessment_scores_enrollment_scoped` carries 2
changes, counted in level steps (Well Below 1, Below 2, At 3, Above 4):

| Column                                         | On a MOY row | On an EOY row |
| ---------------------------------------------- | ------------ | ------------- |
| `proficiency_level_change_since_first_period`  | MOY - BOY    | EOY - BOY     |
| `proficiency_level_change_since_second_period` | null         | EOY - MOY     |

BOY to MOY reads the first column on the MOY row. MOY to EOY reads the second
column on the EOY row. BOY to EOY reads the first column on the EOY row. Both
columns are null on BOY rows, and null when the window they compare against has
no sitting. The data model owner decided this on 2026-12-10, so that Cube shows
a student with a missing window as Missing Assessment, as the workbook does. The
window comes from the expectation bridges, not from a score row. Both changes
are set on sub-measure rows too. A student who changed region between windows
still gets a change, shown under the school of the later sitting.

The 2 windows can be sat at different grades when a student is re-placed
mid-year. The change still counts level steps, each against its own grade's cut
points.

In Cube, `student_assessment_scores_view` carries both columns, plus a growth
group over each: `proficiency_level_growth_since_first_period` and
`proficiency_level_growth_since_second_period`. The groups are the workbook's:
2+ Level Growth (2 or more), 1 Level Growth, No Change, and 1+ Negative Growth
(below 0). A null change has no group, and
`pct_students_by_growth_since_first_period` and `_since_second_period` give each
group's share of the students with a change only.

The workbook's growth sheets count a different set of students, and Cube has 3
dimensions that copy it: `dibels_composite_growth_boy_to_moy`,
`dibels_composite_growth_boy_to_eoy` and `dibels_composite_growth_moy_to_eoy`.
The workbook counts every student with a rostered composite in any window of the
year, at the school of each composite row. It averages the student's level in
each window across the year, and a student with no composite in either window of
the pair reads Missing Assessment. Anything not 2+, 1 or 0 levels reads 1+
Negative Growth, as in the workbook. The DIBELS owner approved this on
2026-12-21: Missing Assessment counts, and the total is every such student. Cube
computes the group once per student and year (a `sub_query` on
`student_subjects_annual`), so it is the same on every row of that student's
year. Count with `count_students_with_dibels_composite`, grouped by 1 growth
dimension, with `academic_year` filtered and `administration_period` left open.
A group's share is its count over the sum of the groups. There is no share
measure: a multi-stage share over the `sub_query` read the fact so many times
that BigQuery refused to plan it.

The workbook counts a window's composite only for a student on that window's
expected-test roster: enrolled during the window, and not an NJ self-contained
student. The scores fact keeps every sitting that resolves to a section, so Cube
marks the roster with `is_expected` on `student_assessment_scores_view`: true
when the score answers a row of
`bridge_assessment_expectations_enrollment_scoped` at its own level. Every
DIBELS Benchmark expectation is whole-test, so only the `overall` (Composite)
row can read true; pair the filter with `response_type` `overall`. Filtered to
true, composite counts and `pct_students_by_dibels_level` match the workbook.
Other dashboards count every score, so no existing measure applies it.
`count_students_with_dibels_composite` and the growth dimensions apply it
themselves.

`dibels_benchmark_expectation` reads a level as the workbook's Composite
Expectations: Exceeded (Above), Met (At) or Not Met (Below and Well Below). A
composite level in one window is `proficiency_level` on the `overall` row,
grouped by `administration_period`. `pct_students_by_dibels_level` gives each
level's share of the students with a Benchmark level in a slice; the workbook's
LP - Board Report also counts rostered students with no score (level NA) in its
total. `first_period_proficiency_level` and `second_period_proficiency_level`
carry the student's BOY or MOY level onto every later row of the year, for the
workbook's PM Student filter. Cube derives them from `proficiency_level` and the
change columns, so no mart holds them.

Amplify also rates each measure's growth itself, on percentile movement rather
than level steps: Well Below Average through Well Above Average, Tested Out, or
Discontinued. The scores fact carries Amplify's 2 ratings as they come, on
DIBELS Benchmark rows only. `vendor_growth_rating_since_prior_period` is
Amplify's semester growth (BOY to MOY on a MOY row, MOY to EOY on an EOY row),
and `vendor_growth_rating_since_first_period` is its year growth (BOY to EOY,
EOY rows only). The workbook's LP - Report Card Audit shows "Not applicable" for
Q1, the semester rating for Q2 and Q3, and the year rating for Q4.

### PM rounds in the marts

Each region's PM round is a row in `dim_assessment_administrations` with
`test_type` `Progress Monitoring`. Its `administration_period` is the season and
round number, as `BOY->MOY: R2`. Its window runs from the earliest expected
start to the latest expected end across the round's grades and measures. The
DIBELS assessment has a matching `Progress Monitoring` row in `dim_assessments`.
`is_current_administration` flags each region's current DIBELS window with the
dashboard's Current rule: a PM round from its start until the next round starts,
a Benchmark window only while it is open. It is checked against today's date
each time it is read, for the current academic year only, and is null for every
other source.

The enrollment-scoped bridge holds 1 row per expected measure
(`response_type_code` is the measure) and 1 round row with a null
`response_type_code`. `is_internal_expected` and `is_progress_goal_expected` say
which method expects the row; the marts call the aimline method the progress
goal method, so their column names hold for any source with a per-student goal
line. A round row is flagged for a method when that method expects any measure
of the round. `progress_goal_cohort_level` names the Benchmark composite level
that put the student in the aimline cohort for the season, on every row of a
student the aimline method covers that round. A PM round with no resolved
section is dropped. It does not go to the student-scoped bridge, so that bridge
has no PM rows. The data model owner decided this on 2026-12-11.

PM goals in `dim_assessment_goals` come from
`stg_google_sheets__dibels_pm_goals`. The sheet sets them by region and grade,
so every school with that grade holds the same values. A sheet row with
`pm_goal_include` set gives no goal row, and so does a round the internal method
does not expect, because only the internal method sets PM goals. Only measures
the internal method expects carry a goal key on the bridge. Aimline-only
measures and round rows carry none, because the aimline target is set per
student, not per group. `assessment_goal_key` hashes `response_type_code`, so 2
measures in 1 round have 2 goals. In Cube, `avg_starting_score_goal` and
`avg_cumulative_growth_goal` on `student_assessment_scores_view` read them as
measures; each returns the goal at 1 region, round, grade and measure.

Internal PM rows with `assessment_include` set on the PM expectations sheet are
not expected, on the dashboard or in the marts, as the participation roster and
the aimline method already treated them. Today that leaves out AY2024's internal
rounds.

In Cube, `count_expected`, `count_tested` and `pct_tested` on
`student_assessment_expectations_view` count Benchmark windows only, and
`student_assessment_goals_view` shows Benchmark goals only. PM participation is
`count_pm_expected`, `count_pm_tested` and `pct_pm_tested`. The aimline tiles
are the `count_aimline_` and `pct_aimline_` measures, which count distinct
students over `progress_goal_category`: the round's bucket on a round row, the
measure standard's bucket on a measure row. Filter `response_type_code` to pick
the level. `pct_students_by_aimline_category` gives each category's share of the
method's students at that level, adding to 100%.
`count_aimline_round_incomplete` and `pct_aimline_round_incomplete` follow the
dashboard's Round Incomplete tile at both levels. On a round row they count the
students whose round reads Round Incomplete. On a measure-standard row they
count the students who sat that measure standard in a round that reads Round
Incomplete, as the tile does at Measure Standard. A measure row reaches its
round's `overall` score through a second, private cube over the scores fact,
`student_assessment_overall_scores`, because the expectation's own join reaches
only scores at its level.

The Met Goal sheet's internal verdict is `padded_benchmark_status`: Met or Not
Met from the score's `is_padded_benchmark_met`, which is the dashboard's
`met_admin_benchmark_goal` (the sheet's default Met Benchmark Goal setting), and
No Data for a student the internal method expects with no score or no verdict at
that level. Count it with `count_internal_students`, or read
`pct_students_by_padded_benchmark_status`. The sheet's other settings (overall,
measure and standard goals) have no Cube member.

### PM scores in the marts

PM scores are rows in `fct_assessment_scores_enrollment_scoped`, under the PM
round's administration. They come from a branch of
`int_assessments__benchmark_scores` (`score_source` `dibels_pm`), which reads
both PM chains: the probes from `int_assessments__dibels_all_assessments` and
each method's verdicts from `int_assessments__dibels_pm_expected`. A round has 3
kinds of row:

| `response_type` | One row per                           | `response_type_code` |
| --------------- | ------------------------------------- | -------------------- |
| `standard`      | Probe: measure standard and test date | The measure standard |
| `group`         | Measure code sat in the round         | The measure code     |
| `overall`       | Round sat                             | Null                 |

A probe with no aimline composite level is left out, because neither method
counts it. A student with 2 same-day probes at 2 grades would otherwise get 2
rows for 1 sitting.

`is_mastery` is the internal method's verdict, at every level. It is null where
the internal method does not expect the student, so `pct_proficient` on PM rows
is the internal method's rate. The aimline method's verdicts are their own
columns:

| Column                              | Row        | Meaning                                                         |
| ----------------------------------- | ---------- | --------------------------------------------------------------- |
| `is_progress_goal_met`              | All 3      | The aimline method's verdict at that level                      |
| `progress_goal_score`               | `standard` | The student's aimline value on the test date                    |
| `season_progress_goal_score`        | `standard` | The score the student's aimline reaches at season end           |
| `is_padded_benchmark_met`           | All 3      | Meets the padded benchmark at that level (internal method)      |
| `is_next_benchmark_met`             | All 3      | Meets the next benchmark at that level (aimline method)         |
| `is_two_rounds_below_progress_goal` | `standard` | Below the aimline this round and in the previous expected round |
| `progress_goal_category`            | All 3      | T&L's aimline and benchmark bucket at that level                |
| `is_round_complete`                 | `overall`  | The student sat every measure the round expected                |

The fact names the aimline method's columns `progress_goal_*`, because the fact
holds every source and the name has to fit any per-student goal line. The data
model owner renamed them on 2026-12-14; they were `is_aimline_met`,
`aimline_score_goal`, `aimline_season_score_goal`,
`is_two_rounds_below_aimline`, and `aimline_round_category` beside
`aimline_benchmark_category`. The intermediates and the Tableau extract keep the
`aimline_*` names.

The benchmark verdicts on `group` and `overall` rows, and both category labels,
are T&L's statuses from `int_assessments__dibels_pm_expected`, copied rather
than re-derived: `measure_name_code_benchmark_status` and
`round_benchmark_status` for the verdicts, `aimline_category`,
`measure_name_code_aimline_benchmark_status` and `aimline_round_category` for
the labels at the standard, group and round levels. A status with no verdict,
such as a round the student has not finished under the aimline method, is a null
verdict.

`is_two_rounds_below_progress_goal` sits on `standard` rows because it is judged
per measure standard. The data model owner decided this on 2026-12-11.

The section comes from `int_assessments__resolved_section_enrollments`, as for
the expectations, so a PM score lands only where the round was expected. A probe
neither method expects is not in the fact; it stays in the intermediates and on
the dashboard.

Benchmark and PM rows share the DIBELS assessment, so a DIBELS rate in Cube
mixes the two unless the query filters or groups by `test_type`. The scores
view's guidance says so, and the proficiency rollup carries `test_type`. No view
filter keeps PM rows out; the data model owner decided this on 2026-12-11.

On `student_assessment_expectations_view`, a PM round row reads Tested when the
student sat every measure the round expected (`is_round_complete`), and Round
Incomplete when they sat some. A PM measure row reads Tested when the student
has a score for that measure, and is never Round Incomplete. This matches the
dashboard's Fully Tested.

A round's verdict reads the AND or OR criteria on each measure's sheet row. When
the rows of one round disagree, the round gets no verdict under that method,
rather than one that depends on which measure's row is read. A warn test on each
sheet lists those rounds for T&L to correct: on the PM Goals sheet (internal)
and the expected assessments by levels sheet (aimline). AY2025 had a few; AY2026
has none.

### Progress monitoring goes into the same marts

Progress monitoring (PM) gets no fact of its own
([#6625](https://github.com/TEAMSchools/teamster/issues/6625)). PM probes and
round results are rows in `fct_assessment_scores_enrollment_scoped`, PM rounds
are rows in `dim_assessment_administrations`, and the expectation bridges list
who owed each round. A goal set for a group, such as an internal PM cut score
for a grade, is a row in `dim_assessment_goals` at the grain the goal is set at.
A target set for 1 student, such as the aimline value on the test date, is a
column on that student's score row. No PM goal fact is built.

## Inputs

All of these are Google Sheets. For access or a link, ask the data team. Every
staging model over them is a table, so a change shows up after it rebuilds. When
changing existing rows, hand over the whole corrected tab rather than a list of
edits; adding a new year's rows can be an append.

- Foundation goals: one row per year, region, grade, period (MOY or EOY),
  population (All, IEP, MLL) and goal type (At/Above or Well Below), with the
  range T&L gave and the single goal taken from it. Newark, Camden and Paterson
  only. Grades 6-8 carry EOY only.
- BM Goals: the frozen output of `rpt_gsheets__dibels_bm_goals_calculations`,
  one row per year, region, school, grade and period, with columns for All, IEP
  and MLL. Earlier years were hand-filled, so treat them as a record, not a
  specification.
- Expected Assessments V1: 16 columns, one row per year, region, grade,
  administration or round, and measure. Carries Benchmark rows and the internal
  method's PM rows, including scaffold rows.
- Expected Assessments by-levels: 18 columns, PM rows only, one per cohort, with
  `assessment_type` and `measure_standard_level` written on the sheet. No
  Benchmark rows, ever.
- `reporting__terms`: shared with other domains. DIBELS reads `type = 'LIT'`
  rows: Benchmark windows and PM rounds (`LIT` codes) and pre-round day windows
  (`PLIT`), per region and grade band. Sight words reads the network `RT` rows.
- PM goals: the frozen output of `rpt_gsheets__dibels_pm_goal_setting`, one row
  per year, region, season, grade, measure and round. Academics may edit goal
  values here.
- `goals_long`: the University of Oregon's DIBELS 8 benchmark goals by measure,
  grade and season. It carries no year and has not changed since 2020. A missing
  goal means UO sets none for that measure at that grade.

## Decisions

### How the model is built

- Both PM methods run in parallel across K-8, at academics' request. Neither is
  a fallback, and neither chain may be folded into the other.
- The two methods' chains share no gate. An earlier design put both ranges
  behind one gate with a flag, and every consumer that forgot the flag counted
  twice. Splitting at the source removed the hazard.
- Benchmark lives on the internal chain only. It has no cohorts, and emitting it
  from both ranges doubled every Benchmark row.
- `int_assessments__dibels_all_assessments` carries scored rows only. Not Tested
  is the roster's and the dashboard's job, because they already drive off the
  gates.
- PM rows in `int_assessments__dibels_all_assessments` belong to no method: 1
  row per published probe, both methods' eligibility side by side, and each
  reader applies its method's gate. Both methods judge the same probes, so one
  row set with 2 gates replaced one row per method, which every consumer had to
  filter on `model_type` or count twice. The data model owner's call, December
  2026 (#6611). The cost is that the gate is repeated in each reader; a reader
  that skips it counts probes no method kept.
- `int_assessments__dibels_pm_expected` holds both methods' round results in its
  `pm_results` step. The round results that used to be a separate model now live
  in the expected model. The step's 2 branches copy the met and status logic
  unchanged from the 2 per-method models it replaced; that logic is academics',
  not ours.
- The dashboard drives off the expectation gate so untested students keep their
  row. That is the data model owner's design, so a view that binds a score-side
  dimension is a mistake to correct.
- `assessment_include` and `pm_goal_include` are filtered by consumers, never in
  the gates. Filtering in the gate would change the season's first and last
  round.
- A PM round is measured against the next benchmark's standard. The join that
  looks one season off is the point.
- A student who changes grade mid-year keeps both grades: `assessment_grade` is
  where they sat the probe, `assessment_grade_int` where they sat the benchmark.
  Neither is wrong.
- Retired models are disabled, not deleted.

### Goals and padding

- The internal PM target is derived from the cohort; nobody chooses the numbers.
  T&L decides which rounds exist, their dates, the measures and the cohort that
  tests them; the data team computes every number.
- Goals are frozen by pasting, per region and season, because a cohort-derived
  goal moves as scores arrive. Frozen goals are never recalculated.
- The internal at-grade-level verdict uses `benchmark_goal_padded` (+3); the
  aimline verdict uses the unpadded standard. Academics chose this and re-review
  kept it on 2026-09-19. The two methods' at-grade-level columns must not be
  compared or unioned.
- BM goals: BOY is double padded (+5 and x1.5); from SY26-27 MOY keeps only the
  x1.5, per T&L. Confirm both pads with T&L before each year's BOY run.
- Grades 6-8 are goal-set at EOY only, by academics. The BM calculation reuses
  that EOY goal at BOY.
- `pm_goal_criteria` is `AND` on every row from SY26-27, per T&L. Blank rows in
  earlier years are the OR rule and still apply to that history.
- A round cancelled after goals are set keeps its frozen goals. Whether a
  cancelled round should still count toward the season's days is an open
  question for academics.

### Labels and reporting

- T&L (Marya Tambawala) decides definitions and labels. The model follows T&L's
  "Definitions Needed" table except in two places, both deliberate:
  `Meeting Aimline, Meeting Benchmark` (the document says "On Track and Meeting
  Aimline"), and splitting Not Tested from Round Incomplete (the document
  defines Not Tested as missing one or more measures). The split lets schools
  find and finish partial rounds, which the percent-tested reporting Alisha
  Fairfax asked for needs.
- Meeting Aimline keeps Amplify's definition: judged against
  `aimline_value_by_date`, not the season goal. Academics reviewed the
  difference and accepted it on 2026-09-24. A student can read Meeting Aimline
  every round and still finish below their season goal. A season-goal reading
  would be a second measure, not a correction.
- At benchmark wins in the aimline categories, per T&L's rule, so the label can
  overstate what it checks.
- Below Aimline outranks No Aimline Data at the round and code grains. Academics
  confirmed on 2026-09-22.
- On the aimline method an unfinished round reads `Round Incomplete` at Round
  granularity, even if a measure the student sat was below, so a round is judged
  only once testing is finished (academics, 2026-09-24). Each measure the
  student sat still shows its verdict at Measure Standard and Measure
  (academics, 2026-11-24). The internal method still settles a round when the
  missing measures could not change the answer.
- The status column names are inconsistent (`<grain>_<lens>_status` on the newer
  five). Aligning all nine was deferred because three are shared with the
  internal tabs.
- `met_admin_benchmark_goal_unpadded` exists on Internal rows and is unused.
  Binding it to a view raises Internal attainment and is T&L's call.

### Academics' answers on labels and the roster, 2026-09-24

Returned in the label crosswalk workbook. Blank answers were read as keep
today's label.

| Item                                    | Decision                                                                                                                                                                                                                                                                                                                    | Status                                                                                                                                                                                                     |
| --------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Aimline and Benchmark labels            | `Meeting Aimline, On-Track` becomes `Meeting Aimline, Meeting Benchmark`; `Meeting Aimline, Off-Track` becomes `Meeting Aimline, Not Yet at Benchmark`; the two `No Aimline Data` labels change the same way; `Below Aimline` and `Round Incomplete` unchanged                                                              | Built at all three grains                                                                                                                                                                                  |
| Trajectory comparison item              | Dropped by the dashboard owner, to be confirmed with academics. Under academics' rules it sorts every student exactly as Aimline and Benchmark does, and without the aimline a round-to-round rule could not judge about half of below-benchmark rows                                                                       | Removal from the workbook pending. `aimline_trajectory_category`, `measure_name_code_trajectory_status` and `round_trajectory_status` stay in the extract until the workbook stops using them, then retire |
| Students below aimline but at benchmark | Leave as is                                                                                                                                                                                                                                                                                                                 | Built. Several hundred students read `Meeting Aimline, Meeting Benchmark`, which is false for them; academics chose that knowingly                                                                         |
| Partial rounds                          | Revised 2026-11-24. At Measure Standard and Measure, score each measure the student sat on every comparison item. Hold the round out as `Round Incomplete` at Round granularity, and keep the ⏳ Round Incomplete tile counting students who have not finished. Applies to every school year, so earlier rounds re-read too | Built on the aimline method. `round_trajectory_status` still scores them and goes with Trajectory. Internal round columns unchanged                                                                        |
| Uncoloured No Aimline Data categories   | `No Aimline Data, Meeting Benchmark` takes the Meeting Aimline, Meeting Benchmark blue (`#1170aa`); `No Aimline Data, Not Yet at Benchmark` takes a lighter orange (`#ffbc79`)                                                                                                                                              | Built in the workbook                                                                                                                                                                                      |
| Aimline comparison item labels          | No change                                                                                                                                                                                                                                                                                                                   | Keep all four, plus `Round Incomplete` at Round granularity                                                                                                                                                |
| What "Meeting Aimline" measures         | Keep Amplify's definition: judged against the aimline value by date (the round target), not the student's season goal                                                                                                                                                                                                       | Decided                                                                                                                                                                                                    |
| Roster                                  | Season Verdicts renamed Aimline History; Benchmark Goal and Benchmark Gap added                                                                                                                                                                                                                                             | Built; `benchmark_goal_gap` supplies Benchmark Gap                                                                                                                                                         |
| Season goal and season gap              | Not shown anywhere on the dashboard, including the roster                                                                                                                                                                                                                                                                   | Decided. The columns stay in the extract, unbound                                                                                                                                                          |

## Known issues, need to fix

Each query returns aggregates only. Datasets are in the `teamster-332318`
project. Some results break down to a school or grade with only a few students;
do not paste raw output anywhere public.

### Sectionless DIBELS scores are in no scores fact

A student expected for a Benchmark window with no section at any tier lands on
`bridge_assessment_expectations_student_scoped`. Their DIBELS score, when they
have one, is in neither scores fact: `fct_assessment_scores_enrollment_scoped`
needs a resolved section, and `fct_assessment_scores_student_scoped` holds no
DIBELS rows. The dashboard counts these students Tested from the score; a count
built on the marts counts them Not Tested.

Most of these used to be students who withdrew or finished the year. PowerSchool
marks every section a student leaves as dropped, including their last sections
at withdrawal and at year end, so those students lost all their sections.
`base_powerschool__course_enrollments` now keeps a dropped section that ends on
the day the student leaves the school or after the calendar ends, unless the
student has another enrollment in the same course that overlaps it. What remains
is students whose sections end mid-year with nothing after them, and Miami,
which this rule does not cover. Fixing those means routing sectionless DIBELS
scores to the student-scoped scores fact.

```sql
select count(*) as n_scored_sectionless,
from kipptaf_marts.bridge_assessment_expectations_student_scoped as e
inner join
    kipptaf_marts.fct_assessment_scores_student_scoped as s
    on e.student_key = s.student_key
    and e.assessment_administration_key = s.assessment_administration_key
inner join
    kipptaf_marts.dim_assessment_administrations as aa
    on e.assessment_administration_key = aa.assessment_administration_key
inner join
    kipptaf_marts.dim_assessments as a
    on aa.assessment_key = a.assessment_key
    and a.`type` = 'dibels'
```

That query returns 0 while the gap is open. The size of the gap comes from the
intermediate, `int_assessments__benchmark_expected_tests`, joined to its scores.

### A Benchmark sitting with no Composite has no date

Amplify sends no date for a Benchmark sitting that has measure scores but no
Composite: `client_date` and `sync_date` are both null. Every undated Benchmark
row in `int_assessments__dibels_all_assessments` is a measure row; none is a
Composite. The dashboard reads these scores as they are: it shows the measure
scores and counts the students Round Incomplete.

The marts date these sittings by the window's last day, the way
`int_assessments__score_anchors` anchors an untested student.
`int_assessments__benchmark_scores` carries `assessment_date`, the test date or,
on an undated DIBELS Benchmark row, the `end_date` of its window from the
Expected Assessments sheet, and `is_reportable_score`, true on a DIBELS
Benchmark row when `assessment_date` is set.
`fct_assessment_scores_enrollment_scoped` keeps a row when `is_reportable_score`
is true and writes its date to `assessment_date_key`, which also picks the
reporting quarter. `test_date_key` stays null on these rows, because no one
recorded a test date. A student outside the expectation scaffold
(self-contained, out of district, not enrolled) with an undated sitting anchors
on the same date. Before 2026-12-21 the fact kept DIBELS rows only when
`test_date is not null`, so it dropped the whole sitting, and a count built on
the marts (and Cube) read these students Not Tested and Round Incomplete as 0.

The date changes no sitting pick: `rn_sitting` in
`int_assessments__dibels_benchmark_student_summary` still keeps the SIS-grade
sitting first, and an undated sitting reaches the marts only when it is the kept
one.

```sql
select academic_year, `period`, count(distinct student_number) as n_students,
from kipptaf_assessments.int_assessments__dibels_all_assessments
where
    assessment_type = 'Benchmark'
    and client_date is null
    and sync_date is null
group by academic_year, `period`
```

The query counts every undated sitting, with or without a resolved section. Only
those with a section reach the enrollment-scoped fact; the rest are also in
_Sectionless DIBELS scores are in no scores fact_ above. In the fact they are
the DIBELS Benchmark rows with a null `test_date_key`.

### The `%SC%` section exclusion over-matches on Miami's PowerSchool archive

The ELA join drops sections whose number contains `SC`, a rule inherited from NJ
self-contained sections. A Miami section in the frozen PowerSchool archive whose
name contains those letters for another reason (a homeroom named after a college
such as USC) reads unscheduled too, which is why Miami AY2024 shows a lower
`scheduled` rate than other years.

### Cancelled PM rounds still count in internal goal setting

A cancelled round keeps its school days in internal goal setting, and still
bounds the season's first and last round. Fixing it changes whether a cancelled
round bounds the season, which is academics' decision. Since 2026-12-11 a
cancelled round no longer appears in the dashboard's Internal branch:
`int_google_sheets__dibels_pm_expectations` carries `assessment_include` and
`int_assessments__dibels_pm_expected` filters it, as the aimline method did.

```sql
select academic_year, region, admin_season, count(*) as switched_off_pm_rows,
from `teamster-332318`.kipptaf_google_sheets.int_google_sheets__dibels_expected_assessments
where assessment_type = 'PM' and assessment_include is not null
group by academic_year, region, admin_season
```

### Duplicate dashboard rows

No key repeats today, and the model's uniqueness test fails the build if one
does. The PM branches used to repeat a few keys as identical rows. The cause was
one PM score held under two grades, because a student could hold two Benchmark
sittings in one window. `int_assessments__dibels_benchmark_student_summary` now
keeps one sitting per window, so each PM score appears once. This query should
return no rows:

```sql
with
    keyed as (
        select
            model_type,
            academic_year,
            student_number,
            expected_test,
            expected_round_number,
            expected_measure_standard,
            count(*) as n,
        from `teamster-332318`.kipptaf_tableau.rpt_tableau__dibels_dashboard
        group by
            model_type,
            academic_year,
            student_number,
            expected_test,
            expected_round_number,
            expected_measure_standard
    )

select model_type, count(*) as duplicated_keys,
from keyed
where n > 1
group by model_type
```

### Duplicate sight words rows

A few thousand quiz, student and sight word keys repeat in
`rpt_tableau__sight_words_dashboard`, even with the replacement flag and grade
in the key. The uniqueness test warns on it. Start from the replacement branch,
which joins on `grade_level != co.grade_level`, and the enrollment join.

```sql
with
    keyed as (
        select repository_id, student_number, sight_word, count(*) as n,
        from `teamster-332318`.kipptaf_tableau.rpt_tableau__sight_words_dashboard
        group by repository_id, student_number, sight_word
    )

select count(*) as duplicated_keys,
from keyed
where n > 1
```

### The archived API staging models have no uniqueness test

`stg_amplify__mclass__api__benchmark_student_summary` and
`stg_amplify__mclass__api__pm_student_summary` are frozen history, and their
only candidate key (`surrogate_key`) is dropped in the SQL. A test needs a
natural key agreed first.

### Internal `pm_round_status` varies within a round

In the Internal rows of `int_assessments__dibels_pm_expected` a few dozen AY2025
student-rounds carry both `Met` and `Not Met`. The dashboard hides it by taking
one value per round. The cause is not yet found; start from the
`met_pm_round_criteria` window partitions, which omit region and grade.

The query reads sat rows only (`measure_standard is not null`) and groups by the
expected model's grain names, `expected_test` and `expected_round_number`.

```sql
with
    per_round as (
        select
            academic_year,
            student_number,
            expected_test,
            expected_round_number,
            count(distinct pm_round_status) as n,
        from
            `teamster-332318`.kipptaf_assessments.int_assessments__dibels_pm_expected
        where model_type = 'Internal' and measure_standard is not null
        group by
            academic_year, student_number, expected_test, expected_round_number
    )

select academic_year, count(*) as split_rounds,
from per_round
where n > 1
group by academic_year
```

### The roster undercounts a round sat at another grade

The roster joins scores on the benchmark grade, so a student whose probes were
sat at a different grade reads 0 actual measures for that round. Rare, and no
reported verdict moves.

```sql
select academic_year, model_type, count(*) as mismatched_rows,
from `teamster-332318`.kipptaf_assessments.int_assessments__dibels_all_assessments
where
    assessment_type = 'PM'
    and safe_cast(assessment_grade as int64) != assessment_grade_int
group by academic_year, model_type
```

### The roster's actual count is arbitrary when a round's scores disagree

Benchmark rows only. `int_assessments__dibels_all_assessments` repeats
`actual_row_count` on every scored Benchmark row of an administration. The
roster keeps one row per round with a pick ordered by enrollment exit date only.
When an administration's rows carry two different values, which value survives
can change from one read to the next, and `round_test_status` can change with
it. PM rows carry no count: the roster counts each method's gated probes itself,
1 value per student and round. The query below lists the administrations
affected, and returns no rows when none is.

```sql
with
    per_round as (
        select
            academic_year,
            region,
            student_number,
            assessment_grade_int,
            model_type,
            `period`,
            round_number,
            count(distinct coalesce(actual_row_count, -1)) as n_counts,
        from `teamster-332318`.kipptaf_assessments.int_assessments__dibels_all_assessments
        group by
            academic_year,
            region,
            student_number,
            assessment_grade_int,
            model_type,
            `period`,
            round_number
    )

select academic_year, model_type, count(*) as rounds_with_two_counts,
from per_round
where n_counts > 1
group by academic_year, model_type
```

### Aimline goals missing for whole school-grade cells

Amplify published no aimline goal for nearly every student in a couple of
school-grade cells in AY2025, though the students sat the probes. It looks like
an mCLASS setup condition. Nobody has asked Amplify yet.

```sql
select
    region,
    school,
    grade_level_int,
    countif(measure_standard_score is not null) as scored,
    countif(
        goal is null and measure_standard_score is not null
    ) as scored_no_goal,
from `teamster-332318`.kipptaf_tableau.rpt_tableau__dibels_dashboard
where model_type = 'Aimline' and academic_year = 2025
group by region, school, grade_level_int
```

### A measure assigned outside its grade range has no standard

UO sets no `benchmark_goal` where a measure is not given at a grade (Word
Reading above grade 3, Reading Accuracy in kindergarten). A row like that on
Expected Assessments makes the at-grade-level verdict unevaluable. The aimline
model returns null for it; raise it with academics as an assignment error.

```sql
select academic_year, region, count(*) as rows_without_standard,
from `teamster-332318`.kipptaf_google_sheets.int_google_sheets__dibels__expected_assessments_by_levels
where
    benchmark_goal is null
    and assessment_include is null
    and pm_goal_include is null
group by academic_year, region
```

### IEP and MLL foundation goals are missing or placeholders

AY2026 foundation goals cover the All population only, so the IEP and MLL
columns of the BM goals calculation are null this year. The AY2025 MLL values
were entered as a stopgap, not from T&L. Ask T&L for both populations' goals
before anyone reports on them.

```sql
select academic_year, population, count(*) as goal_rows,
from `teamster-332318`.kipptaf_google_sheets.stg_google_sheets__dibels_foundation_goals
group by academic_year, population
```

### A completed year shows only students who are still enrolled

`enroll_status` is the student's status today, copied onto every year's row, in
every region. For Miami that holds since
[#5607](https://github.com/TEAMSchools/teamster/pull/5607); before it, Focus
drop codes put almost every Miami student at 2 on past years. The workbook
filters `enroll_status = 0`, so a completed year keeps only students still
enrolled today and drops everyone who has left since, in NJ and Miami alike. The
current year is unaffected. Filtering past years on `is_enrolled_recent` instead
is the follow-up #5607 names.

```sql
select region, enroll_status, count(distinct student_number) as students,
from `teamster-332318`.kipptaf_tableau.rpt_tableau__dibels_dashboard
where academic_year = 2025 and model_type = 'Aimline'
group by region, enroll_status
```

### Camden's last AY2025 round has no grade 3-8 scores

Camden's `MOY->EOY` R8 (27 April to 1 May 2026) is expected for grades 3-8, but
no student in those grades has a score on any measure, while K-2 tested. It
reads as a round that was not given and was not switched off with
`assessment_include`, the same shape as _Cancelled PM rounds_ above. Confirm
with academics before switching it off; until then the last point of the
`MOY->EOY` trend line reads Not Tested for every Camden grade 3-8 student.

```sql
select
    grade_level_int,
    count(distinct student_number) as expected,
    count(
        distinct if(aimline_category != 'Not Tested', student_number, null)
    ) as tested,
from `teamster-332318`.kipptaf_tableau.rpt_tableau__dibels_dashboard
where
    academic_year = 2025
    and model_type = 'Aimline'
    and region = 'Camden'
    and expected_test = 'MOY->EOY'
    and expected_round_number = '8'
group by grade_level_int
```

### Outside the warehouse: the workbook

Tracked in the skill's `references/aimline-method.md`. Every PM view in the
Literacy Dashboard must filter `model_type`, and the `PM - Met Goal Selector`
calc should return the `*_status` strings, with its No Data alias moved from
null to `Not Tested`. Until it does, the Region Overview - PM tab counts a
student who met one ORF standard and missed the other in both segments at the
Measure grouping, so its bars add to more than 100%. Academics decided on
2026-11-24 that meeting ORF at the Measure grouping means meeting both
standards, which is what the measure-grain status columns already compute. The
Trajectory item left the workbook on 2026-09-28; its three columns are still in
the extract. The workbook's datasource is embedded, so these checks need Tableau
Desktop.

## Yearly upkeep

The procedures, scripts and checks are in the `dibels-dashboard` skill:
`references/rollover.md` for the calendar and expectations,
`references/goal-setting.md` for goals, and `references/sheets-and-sources.md`
for editing the sheets safely.

1. After July 1, confirm `current_academic_year` has rolled. The goal-setting
   views, the BM goals calculation and the NJDOE extract read the current year
   only.
2. `reporting__terms`, Benchmark: add each region's `LIT1`, `LIT2` and `LIT3`
   windows. No T&L sign-off needed.
3. Get T&L's PM rounds document for the year. Check its dates against
   `reporting__terms`, since its title names the spring year.
4. `reporting__terms`, PM: add each region's round (`LIT`) and pre-round
   (`PLIT`) rows for every grade band on the internal method, which is K-8.
   Check each region's grade bands against current enrollment; they change.
5. Expected Assessments V1: roll the Benchmark rows forward with `month_round`
   set from each region's `reporting__terms` start date, and add the PM rows
   with scaffold rows, `pm_goal_criteria = 'AND'`.
6. Expected Assessments by-levels: add the PM rows per cohort from the same
   rounds document. No Benchmark rows.
7. Rebuild the staging tables and confirm row counts per region.
8. Confirm the BM pads (+5 at BOY, x1.5) with T&L, then paste the year's
   foundation goals, including real MLL values.
9. After each region's BOY window: set PM goals for `BOY->MOY` and paste BM
   goals for that region. Repeat after MOY for `MOY->EOY`, and republish the
   workbook with the Aimline dashboards' Trend Window on `MOY->EOY`.
10. Mid-year cancellations: switch rows off with `assessment_include` (whole
    round) or `pm_goal_include` (one measure), and keep `pm_goal_include`
    matching between Expected Assessments and the PM goals sheet.
11. Sight words: ask the Managing Director of Teaching & Learning (Sabine
    Vilsaint) whether the dashboard is still used, then move its academic year
    to the current year in the workbook. The year's quizzes are new Illuminate
    repositories; add each one as it appears (see
    `rpt_tableau__sight_words_dashboard` above).
12. NJDOE screener: see its own page,
    [NJDOE universal screener](njdoe-universal-screener-data-model.md).

## Pending work

- Bright Spots tracker: on hold, not in prod
  ([#4952](https://github.com/TEAMSchools/teamster/issues/4952),
  [PR #4964](https://github.com/TEAMSchools/teamster/pull/4964)).
- Camden benchmark completion tracking: pending
  ([#4896](https://github.com/TEAMSchools/teamster/issues/4896),
  [PR #4902](https://github.com/TEAMSchools/teamster/pull/4902)).

## Owner

Charlie Bini (data model owner) owns the intermediates and the modeling. Anthony
Walters owns the DIBELS business rules. T&L (Marya Tambawala) decides
definitions and labels.
