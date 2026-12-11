# Goal keys on the assessment expectations

Issue: #6730. Blocks #6625 (DIBELS progress monitoring). Hub: #6461.

## Why

Every score held to a goal should come with an expectation that the student
takes the test. So the goal key belongs on the expectation, not on the score.

Today Cube reaches goals 2 ways:

- DDI (internal) and state test score rows carry `assessment_goal_key` on
  `fct_assessment_scores_enrollment_scoped`.
- DIBELS Benchmark score rows carry no key. Cube reaches DIBELS goals through
  extra joins from the goals cube to administrations and locations (#6711).

The data model owner decided on 2026-12-10 to keep 1 way: a goal key on each
expectation row, for every assessment family. #6625 then adds PM expectation
rows that carry their key from the start.

## Goals, non-goals, anti-goals

- Goals:
  - Each expectation row on both bridges carries 1 `assessment_goal_key`, or
    null when no goal row covers it.
  - The bridges list every state test expectation, not only tests with goals.
  - The scores fact carries no goal key. Cube reaches every goal through the
    expectation.
  - Every score that matches a goal today has an expectation row, except state
    scores sat outside the state rules (see _Rulings for PR 2 and PR 3_).
- Non-goals:
  - DIBELS progress monitoring (#6625).
  - Changing any goal value, goal grain or goal rule. `dim_assessment_goals` is
    unchanged.
  - Moving `rpt_tableau__academic_goals_rollup`, which builds its own roster of
    expected state testers, onto the new model. That is a follow-up.
  - Retiring the unused `stg_google_sheets__state_test_expected_assessments`
    sheet.
- Anti-goals (a failure even if it builds), carried from #6711:
  - Any DDI Suite, State Testing Analysis Tool or DIBELS goal measure returns a
    different number than today, for the current or prior year.
  - A score that matches a goal today loses it (amended for state scores sat
    outside the state rules; see _Rulings for PR 2 and PR 3_).

## Approaches considered

| Approach                                                                                         | Verdict                                                                                                                                                    |
| ------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Goal key on the expectation row; scores reach it through the expectation                         | **Chosen.** 1 way to reach a goal. A goal is reachable before anyone tests, and from expected-student tiles.                                               |
| Keep the key on score rows; DIBELS matches on administration and location (today)                | Rejected. 2 ways of matching.                                                                                                                              |
| Key on score rows only, for every family                                                         | Rejected. A goal is unreachable until someone tests, expected-student tiles cannot reach it, and round-level rows (#6625) cannot carry a key.              |
| Expectation key on the score row, so Cube joins scores to expectations on 1 key                  | Rejected. It puts a key back on the score row, the second way of matching this design removes. Scores and expectations already share 2 keys.               |
| State expectations from a hand-kept sheet (`stg_google_sheets__state_test_expected_assessments`) | Rejected. The sheet stops at AY2024 and has no Paterson rows. The test code and SIS data already say who owes each test.                                   |
| State expectations from the state's own roster (registered non-testers in the Pearson files)     | Rejected. Only NJSLA files carry non-testers; FAST does not. A student the school never registered stays invisible.                                        |
| Each bridge combines the family models itself (today)                                            | Rejected. With state and PM added, 4 sources would be combined twice, and the goal match copied into both bridges.                                         |
| Bridge keeps 1 row per test part, with 1 row per administration flagged for the score join       | Rejected. The join would depend on a flag, and parts of 1 test can disagree on module type and so on goal. Chosen instead: 1 row per test (see _Bridges_). |

## Design

### Models

```text
int_assessments__scaffold                 (DDI, unchanged)
int_assessments__benchmark_expected_tests (DIBELS Benchmark, unchanged)
int_assessments__state_expected_tests     (new)
        |
        v
int_assessments__expected_tests_union     (new: conforms columns, attaches goal key)
        |
        +--> bridge_assessment_expectations_enrollment_scoped
        +--> bridge_assessment_expectations_student_scoped
```

#6625 adds `int_assessments__dibels_pm_expected` as a fourth input.

### State expectations: `int_assessments__state_expected_tests`

A domain `int_` at 1 row per student, state administration and test code. Who
owes a test comes from SIS data and the test code:

- **The code gives the grade.** Codes ending in a grade (ELA03-ELA09,
  MAT03-MAT08, SCI05, SCI08, SCI11) are owed by students enrolled in that grade.
- **Course tests.** ALG01, ALG02 and GEO01 (NJ), and the Florida EOCs ALG01 and
  SOC08 (civics), are owed by students enrolled in the matching course.
- **MAT08.** Owed only by grade 8 students not enrolled in Algebra I; those owe
  ALG01.
- **NJGPA (ELAGP, MATGP).** Owed in grade 11, and in grade 12 by students who
  have not passed (see _Open questions_).
- **ELA09.** Owed in grade 9 only.

A student owes every window of a test their rule covers: FAST PM1, PM2 and PM3
alike (call). NJGPA windows wait on Anthony (see _Open questions_).

The tests that exist for a region and year come from the state administrations
in `dim_assessment_administrations`' upstream. A state administration exists
only once its scores load, so state expectations appear with the scores.

Each rule gets a one-line SQL comment naming it (S20).

### The union: `int_assessments__expected_tests_union`

A reshape `int_` (A3, `_union`) over the family models. It:

- conforms the shared columns: student, region, academic year, administration
  key inputs, section enrollment, school, grade;
- attaches `assessment_goal_key` from `int_assessments__goals`, using the same
  match inputs the scores fact uses today:
  - internal: school, year, grade, subject, module type (a module with no type
    takes the goal row with no module type);
  - state: school, year, test code;
  - DIBELS Benchmark: school, grade and the goal row's administration key. Each
    DIBELS goal row already points at the window it is measured against (#6711),
    so the expectation for that window carries it (call);
- stays a view unless a build is measured too slow. The DDI scaffold is over 1
  million rows.

School and grade come from `int_assessments__resolved_section_enrollments`, the
values the scores fact matches on today, so no goal match moves (call).

### Bridges

Both bridges read only the union. Each keeps its own section rule.

**Grain: 1 row per test, not per test part** (data model owner, 2026-12-10).
Today a multipart test (for example a CRA plus its essay) has 1 bridge row per
part, while scores attach to the whole administration. In prod, 345,236 of
2,700,119 student-section-administration pairs have 2 or more rows, so a score
would reach several expectations and every goal measure would double-count. The
bridges move to 1 row per student, section and administration, the grain of
`dim_assessment_administrations`. The parts stay listed in
`bridge_assessment_administration_members`. `assessment_expectation_key` is
rehashed on the administration, not the part; expected-test counts for multipart
tests change, and the expectations cube ships with it.

Each bridge gains `assessment_goal_key` (FK to `dim_assessment_goals`, null
where no goal row covers the expectation).

Moving the family union out of the bridges is more than an additive upstream
edit (`marts/CLAUDE.md`, _Spec authoring context_). The reason: the goal key is
matched in 1 place instead of in each family's branch of each bridge.

### Scores fact

`fct_assessment_scores_enrollment_scoped` drops `assessment_goal_key` and its
`goals` CTE and joins.

### Cube

- A new join from `student_assessment_scores` to the expectations cube, on
  `student_section_enrollment_key` and `assessment_administration_key`
  (many-to-one, true once the bridge is 1 row per test). The goals cube joins
  from expectations on `assessment_goal_key`.
- The DDI goal measures (`*_goal_differentiated`, the `_max_*` helpers,
  `*_goal_distance`, `*_goal_status`, #6417's highest-goal rule) keep their SQL
  shape and read the goal through the expectation.
- `student_assessment_goal_counts` and `student_assessment_goals_view` stay as
  they are, joins and access policy included. They list goals by school and
  administration from the goals dimension's own columns; that is reading the
  dimension, not matching a score to a goal (call).
- The expectations cube keeps its existing one-to-many join to scores (its
  subquery dimensions read it). The new join points the other way. Each view
  routes through 1 path, so neither forms a diamond; the build confirms Cube
  accepts both (call).

## Delivery: 3 PRs

1. **State expectations and the 1-row-per-test grain.**
   `int_assessments__state_expected_tests`, the union model, and both bridges
   reading the union at 1 row per test. No goal key yet. Breaking for the
   expectations cube (rehashed key, changed counts for multipart tests), which
   ships in the same PR.
2. **Scores with no expectation.** 510 scored DDI student-administrations with a
   goal key had no bridge row (prod, 2026-12-10; 390 by the next rebuild). PR 1
   closes the internal gap: expectations are now the score anchors, sectioned by
   the resolver the scores fact uses. DIBELS has 0, since its scores carry no
   goal key. State has 19 (see _Rulings for PR 2 and PR 3_). PR 2 makes the one
   code fix the rulings need and records the rest.
3. **Move the key.** The goal key lands on the union and both bridges, leaves
   the scores fact, and Cube is rewired, in 1 PR. Breaking: every Cube reader
   ships in it.

Each PR says `Refs #6730`; the last says `Closes #6730`.

## Rulings for PR 2 and PR 3 (pending state testing owner approval)

- Scores never create expectations. An expectation says who owed a test before
  anyone sat it.
- Course rules match a section on its dates alone. A section counts when its
  dates cover the window's first day, even if it was dropped later. A dropped
  section keeps its real dates, so the date range already answers whether the
  student was in the course that day.
- The state rules stay as built: grade-coded tests by grade; NJGPA Spring by
  grade 11 and Fall by grade 12 with no earlier proficient score in that
  subject; "passed" is the proficient flag; SOC08 by grade 7 in Social Studies;
  MAT08 by grade 8 not in Algebra I; ALG01, ALG02, GEO01 by course; a student is
  expected when enrolled on the window's first test date.
- This amends the anti-goal "a score that matches a goal today loses it". State
  scores sat outside these rules lose their goal key in PR 3. Today that is 19
  scored rows, all NJ (Camden, Newark), AY2023-AY2024. The anti-goal on current
  and prior-year goal numbers still holds.

  | Group                                                                          |  Rows |
  | ------------------------------------------------------------------------------ | ----: |
  | NJGPA sat outside the window rule (Spring grade 10 or 12, Fall grade 11 or 12) |    10 |
  | Grade-coded test sat off grade                                                 | `<10` |
  | Enrolled after the window's first test date                                    | `<10` |
  | No school enrollment on the window or test date                                | `<10` |

  The last group is Newark PowerSchool entry dates, tracked in Asana
  (https://app.asana.com/1/913513768672/project/1205971774138578/task/1221398250476740).
  Fixing the dates restores the goal.

- Proposals for the state testing owner. They do not block PR 3, because they
  change only not-tested counts:
  - GEO01 and ALG02: Newark GEO01 scores ran 130-229 a year through AY2018 and
    5-30 since AY2021; NJ ALG02 has 0 scores since AY2018. Stop expecting them
    by course after AY2018 unless NJ still requires them.
  - Late enrollers: expect a student enrolled on any day between the window's
    first and last test date, not only the first.
- Approval: the state testing owner (Anthony Walters) approves these rulings
  before PR 2 and PR 3 merge.

## Revision 2026-12-11: rules from published state guidance

Charlie changed 3 rulings above to follow published guidance, pending the state
testing owner's confirmation. Sources: the NJ 2026 Test Coordination Manual
(sections 1.3.2, 1.3.3, 2.5.5, 3.2.2) and the NJDOE Fall 2025 and Fall 2026
NJGPA notices.

- Enrollment: a student owes a test when enrolled on any day from the window's
  first to its last test date, not only the first. The stint on the student's
  first enrolled day in the window (`anchor_date`) supplies the grade, the
  courses and the section the resolver finds.
- End-of-course math (ALG01, GEO01, ALG02): a student owes at most 1 a window,
  in that order. A passed test is not retaken. A high school student does not
  retake a test first sat in middle school. In high school, GEO01 and ALG02 are
  owed only by students with no earlier high school math test. MAT07 and MAT08
  are not owed by a student in any of the 3 courses. Two-year courses cannot be
  told apart in the course data, so their first year still owes the test.
- NJGPA Fall: owed by grade 12 students who never sat that subject. A student
  who sat and missed the cut score may retake but does not owe it. About 90% of
  Fall sitters in AY2023 to AY2025 are retakers, so their scores lose the goal
  key in PR 3. Charlie chose this over keeping retakers expected.

The rules apply to every year, so GEO01 and ALG02 sittings from AY2016 to AY2018
(PARCC, when every course took its test) mostly have no expectation. Those years
are outside the scores fact's scope.

## Open questions (Anthony Walters, state testing)

1. **NJGPA retakes.** A 12th grader is expected only if they have not passed.
   Does "passed" mean passed NJGPA, or met the graduation requirement any way
   (SAT, ACT, Accuplacer, portfolio; `int_students__graduation_path_codes`)?
2. **NJGPA windows.** Fall, spring, or both, and for which grades.
3. **ELA09.** Grade 9 only (proposed). Confirm.
4. **The state mapping as a whole.** Review the rules above in PR 1.

## Verification

- dbt: uniqueness tests on the new models; `unique` on each bridge's key; FK
  population of `assessment_goal_key` on the bridges (`marts/CLAUDE.md`, _Verify
  FK population_).
- Every scored row that carries a goal key on `main` has an expectation row
  carrying the same goal key after PR 3, except the state rows the rulings name.
  Run before PR 3 merges; any other miss blocks it.
- Before and after PR 3, for the current and prior academic year, the same
  numbers from every DDI Suite goal, distance and status measure, the State
  Testing Analysis Tool goal members (#6577), and the DIBELS goal measures.
- PR 1: the expectations view's counts before and after, for the current and
  prior year. Every difference traces to a multipart test or a new state row.
- No replacement score carries a goal key today (prod, 2026-12-10), so leaving
  replacements off the bridges loses no goal. Recheck before PR 3.
- State expectations against state scores, per region, year and test code:
  scored students with no expectation, and expectations with no score. Name each
  difference for Anthony.

## Left to the builder

- Column names on the new models, within the rubric.
- How the union conforms each family's administration key inputs, provided the
  bridges' `assessment_administration_key` values match today's for existing
  rows.
- Which state source holds each test's administration list.
- Whether the new models need `materialized: table` after measuring.

## Data rules

Nothing in a commit, PR or issue names a student. Counts under 10 read `<10`.
