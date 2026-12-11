# DIBELS progress monitoring in the assessment marts

Issue: #6625. Hub: #6461 (Literacy Dashboard in Cube). Builds on #6531 (PM
intermediate), #6711 (goals dimension) and #6730 (goal keys on expectations).

## Why

Cube reads marts only, and no mart holds DIBELS progress monitoring (PM) data.
The scores fact holds Benchmark scores, and the expectation bridges and goals
dimension hold Benchmark rows. The Literacy Dashboard's PM tiles cannot move to
Cube until PM rounds, expectations, goals and scores are in the marts.

The data model owner decided on 2026-12-07 that no PM fact or goals model gets
built. PM data goes into the marts that already exist. The decisions recorded on
#6625 (2026-12-09, 2026-12-10, 2026-12-11) are the base of this spec.

PM is the first family whose goals and expectations are set below the test, per
measure standard. The data model owner decided on 2026-12-11 that the
expectation bridge takes that level as part of its grain for every family,
rather than PM working around it. Illuminate standard goals, if T&L sets them,
then fit the same grain.

## Goals, non-goals, anti-goals

- Goals:
  - PM rounds are administrations in `dim_assessment_administrations`, with the
    round label and window dates. Every DIBELS administration has a `test_type`
    of `Benchmark` or `Progress Monitoring`.
  - The enrollment-scoped expectation bridge holds expectations at the test
    level or below it. PM rows list who was expected to sit each measure
    standard in each round, with a flag per method (Internal, Aimline), and
    carry the PM goal key.
  - PM group goals are rows in `dim_assessment_goals`.
  - The scores fact holds PM probe rows, measure-code verdict rows and round
    rows.
- Non-goals:
  - Cube members and views for the PM tiles. Cristina builds them on these marts
    (#6461). This spec ships only the Cube changes that keep existing members
    working after the keys, joins and labels below change.
  - Standard-level expectations or goals for any family other than PM.
  - Trajectory categories. The workbook dropped Trajectory on 2026-09-28.
  - Changing any met, status or category rule. Those are T&L's, and the
    intermediate already holds them.
  - Moving PM rows to the resolver's section rule follow-up (see _For Claude_ on
    #6625).
- Anti-goals (a failure even if it builds):
  - A DDI, state or DIBELS Benchmark count or goal measure in Cube returns a
    different number than today on a slice that includes `overall` rows, for the
    current or prior year.
  - A PM probe lands twice because both methods scored it.
  - A switched-off sheet row (`assessment_include` not blank) reaches a mart.

## What the data says (prod, 2026-12-11)

- `int_assessments__dibels_pm_expected` holds AY2024 to AY2026. AY2024 has
  Internal rows only, for Newark and Camden, and none is scored. The cause is
  the sheet, not the SQL: every AY2024 PM row on the Expected Assessments sheet
  has `assessment_include = false`, so neither method's gate keeps a probe, and
  the participation roster holds no AY2024 PM rows. The expected rows still
  appear because their source, `int_google_sheets__dibels_pm_expectations`, does
  not carry `assessment_include`.
- A PM round's window is the same for every grade in a region (AY2025 and
  AY2026, all 4 regions). So 1 administration per region and round holds 1
  window.
- AY2025 Miami has fewer Internal rows than Aimline rows. Not a defect: in K, 4
  and 5 the Aimline sheet lists 3 measure standards per round and the Internal
  sheet 2.
- Of the goal sheets feeding `dim_assessment_goals`, only the PM goals sheet
  sets a goal below the test (per measure standard). The others are set per test
  code, subject and grade, module type, or Benchmark window.
- `dim_assessment_administrations` holds 1 DIBELS administration per region and
  Benchmark window, all with a null `test_type`. `dim_assessment_goals` holds
  DIBELS Benchmark rows only, with the students-needed counts.
- The scores fact holds DIBELS Benchmark Composite rows as `overall` and 8
  measure standards as `group`.
- The DDI goal measures in Cube (`_max_grade_goal_differentiated` and its
  siblings) filter on `is_mastery` and internal assessments, not on
  `response_type`. So standard-level DDI score rows reach the test's goal today.

## Design

### Expectation grain: the level the expectation is set at

`bridge_assessment_expectations_enrollment_scoped` moves to 1 row per student,
section, administration and `response_type_code`:

- `response_type_code` null: the expectation covers the whole test. Every
  existing row, for every family.
- `response_type_code` set: the expectation covers 1 part of the test. PM
  measure standards today.

`assessment_expectation_key` gains `response_type_code` as an input, so every
bridge key rehashes. The student-scoped bridge is unchanged: it has no PM rows.

**A score row reaches the expectation at its own level** (data model owner,
2026-12-11). Cube's join from scores to expectations adds `response_type_code`,
matching null to null. An `overall` row reaches the test-level expectation; a PM
probe reaches its measure standard's expectation. A score row whose level has no
expectation row reaches nothing: a DDI `standard` row no longer reaches the
test's goal, because a goal set for the test is not a goal for 1 standard.
Slices that include `overall` rows return the same goal as today; a slice
filtered to `standard` rows only shows no goal.

### Administrations

PM administrations come from `int_assessments__dibels_pm_expected`, filtered to
live sheet rows: 1 per region, academic year and round, with
`assessment_type = 'dibels'`, `module_code = 'Composite'`,
`test_type = 'Progress Monitoring'`, `administration_period` = the round label
(for example `BOY->MOY R2`), and the round's window dates.

Existing DIBELS Benchmark administrations get `test_type = 'Benchmark'`.
`test_type` is an input to `assessment_key` and `assessment_administration_key`,
so every DIBELS Benchmark key is rehashed (see _Breaking changes_).

`dim_assessments` gains 1 PM assessment (`Composite`,
`test_type = 'Progress Monitoring'`).

### Expectations

`int_assessments__expected_tests_union` carries `response_type_code` (null on
every existing branch) and gains a `dibels_pm` branch over
`int_assessments__dibels_pm_expected`:

- 1 row per student, round and measure standard (`response_type_code` = the
  measure standard), with `is_internal_expected` and `is_aimline_expected`
  flags. A measure standard both methods expect is 1 row with both flags true.
- 1 row per student and round (`response_type_code` null), with the same 2
  flags, true when the method expected any measure standard that round. Cube
  counts round participation from these rows, and round score rows reach them.
- Sections come from `int_assessments__resolved_section_enrollments`, as every
  family does today.
- Only live sheet rows: `assessment_include` and `pm_goal_include` blank. The
  flag reaches the expected rows through
  `int_google_sheets__dibels_pm_expectations`, which gains both columns
  (_Decisions_, item 1). This is a filter on the sheet's switch, not on a year:
  today it leaves out all of AY2024, and AY2024 comes in on the next build if
  T&L switches it on.

The enrollment-scoped bridge gains `response_type_code` and the 2 method flags.
The flags are null on other families' rows.

### Goals

`dim_assessment_goals` gains PM goal rows from
`stg_google_sheets__dibels_pm_goals` (live rows only), at school grain with
region values repeated, as #6711 does: 1 row per school, academic year, grade,
round and measure standard.

- A measure axis: `response_type_code`, the measure standard. Null on every
  other family's rows.
- The goal values, as columns (_Decisions_, item 3): `starting_score_goal`
  (Starting Words), `round_growth_goal`, `cumulative_growth_goal` (Cumulative
  Growth Words, the bar a probe is held to), `benchmark_goal` and
  `benchmark_goal_padded`.
- `assessment_administration_key` points at the round administration.
- `assessment_goal_key` gains `response_type_code` as an input. That rehashes
  every goal key (see _Breaking changes_).

On the bridge, a measure-standard expectation row carries the PM goal key for
its own round's goal when the Internal method expects it (_Decisions_, item 2).
The Aimline method has no group goal: each student's aimline is a per-student
target on the score row. Round expectation rows carry no goal key.

### Scores

`int_assessments__benchmark_scores` gains a PM branch, or a sibling model feeds
the fact (left to the builder). Every PM score row sits on the round
administration. 3 response types, the same for Benchmark and PM:

| `response_type` | PM row                                    | Benchmark row                   |
| --------------- | ----------------------------------------- | ------------------------------- |
| `overall`       | 1 per student and round                   | Composite (unchanged)           |
| `group`         | 1 per student, round and measure code     | not built (_Decisions_, item 4) |
| `standard`      | 1 per probe: student, round, measure std. | each measure standard           |

Benchmark measure standards move from `group` to `standard`, as decided on
#6625. `response_type_code` holds the measure code on `group` rows and the
measure standard on `standard` rows. A probe lands once, whatever the number of
methods that scored it. Columns:

- `is_mastery`: the Internal verdict. On `standard` rows, the score is at or
  above the round's cumulative growth goal. On `group` rows, every measure
  standard of the code met it. On `overall` rows, the round met its criteria.
  Null where the Internal method does not cover the student.
- `is_aimline_met` (new): the Aimline verdict at the same 3 grains. Null where
  the Aimline method does not cover the student or no aimline was published.
- `aimline_score_goal` (new, `standard` rows): the student's aimline value on
  the test date. A per-student target, so it stays on the score row.
- `is_padded_benchmark_met` (new, `standard` rows): Internal, the score meets
  the padded benchmark standard.
- `is_next_benchmark_met` (new, `standard` rows): Aimline, the score meets the
  next benchmark's standard.
- `aimline_round_category` (new, `overall` rows): T&L's round category.
- `is_two_rounds_below_aimline` (new, `overall` rows): below the aimline this
  round and the previous round the student was expected to sit.

The values come from `int_assessments__dibels_pm_expected` unchanged. T&L owns
the rules behind them.

## Breaking changes

Each ships with its Cube update in the same PR (`marts/CLAUDE.md`, _Spec
authoring context_):

- Every `assessment_expectation_key` on the enrollment-scoped bridge rehashes
  (`response_type_code` added), and Cube's join from scores to expectations
  gains `response_type_code`. Standard-level score rows of every family stop
  reaching the test's expectation and goal.
- DIBELS Benchmark `assessment_key` and `assessment_administration_key` rehash
  (`test_type` added). Consumers: the scores fact, both bridges, the goals
  dimension and every Cube join on them.
- Every `assessment_goal_key` rehashes (`response_type_code` added). Consumers:
  the goals dimension, the enrollment-scoped bridge, the goals cubes.
- DIBELS Benchmark measure standards move from `response_type = 'group'` to
  `'standard'`. Any Cube member filtering DIBELS on `group` changes in the same
  PR (#6567's members).

## Delivery: 3 PRs

1. **Expectation grain and Benchmark relabel.** `response_type_code` on the
   union and the enrollment-scoped bridge (null everywhere), the Cube join
   change, `test_type` on DIBELS administrations and assessments, and Benchmark
   measure standards moved to `standard`. No PM rows. Breaking, with its Cube
   update. Proves the anti-goals before PM rows land.
2. **PM administrations, expectations and goals.** PM round administrations and
   the PM assessment, the `dibels_pm` union branch and bridge flags, the PM goal
   rows and the goal key widening. Breaking for goal keys, with its Cube update.
3. **PM scores.** The 3 PM response types and the new score columns.

Each says `Refs #6625`. This branch is linked to #6625, so the PR that merges
from it closes the issue: open PRs 1 and 2 from their own branches, and PR 3
from this one.

## Decisions

Decided by the data model owner, 2026-12-11.

1. **How `assessment_include` reaches the expected rows.** Added to
   `int_google_sheets__dibels_pm_expectations`, with `pm_goal_include`, so each
   consumer filters on it as every other DIBELS consumer does. Not chosen: a
   join to the Expected Assessments sheet's flag in the union branch.
2. **Which goal a PM expectation carries.** Its own round's goal. A Benchmark
   window carries the goal its next window is measured against; a PM round's
   goal is set for that round.
3. **Goal value column names.** Score-based names, as listed under _Goals_. The
   sheet's names (Starting Words, Cumulative Growth Words) are reading-specific
   (R1).
4. **Benchmark `group` rows.** None. PM gets measure-code rows because a verdict
   exists at that grain. Benchmark has no measure-code verdict to store.

## Open questions

- **AY2024 (Anthony, for T&L).** Every AY2024 PM row on the Expected Assessments
  sheet is switched off, so AY2024 PM stays out of the marts, as it is untested
  on today's dashboard. Does T&L want it on? If so, T&L clears the flag, and the
  participation roster needs AY2024 PM rows (a code change).

## Verification

- dbt: uniqueness tests on each changed model; `unique` on each mart's key; FK
  population of the new administration and goal keys (`marts/CLAUDE.md`, _Verify
  FK population_).
- PR 1: every DDI, state and DIBELS Benchmark Cube count and goal measure
  returns the same numbers before and after on slices that include `overall`
  rows, for the current and prior year. List every member whose `standard`-only
  slice loses its goal, and check no dashboard sheet reads one.
- PR 2: PM expectation rows per region, year, round and method match
  `int_assessments__dibels_pm_expected`'s live rows; no AY2024 row while the
  sheet keeps it off.
- PR 3: each probe lands once. Per region, grade and round, Cube's PM tested,
  met and expected counts match the dashboard's distinct students
  (`rpt_tableau__dibels_dashboard`), with every difference named.
- Each PR updates `docs/models/dibels-dashboard-data-model.md` and the
  `dibels-dashboard` skill.

## Left to the builder

- A PM branch in `int_assessments__benchmark_scores` or a sibling model.
- Column names on intermediates, within the rubric.
- Whether any changed model needs `materialized: table` after measuring.

## Data rules

Nothing in a commit, PR or issue names a student. Counts under 10 read `<10`.

## Revision 2026-12-11: PM rows in the scores view

Decided by the data model owner while planning PR 3.

- The first anti-goal now reads: a DDI, state or DIBELS Benchmark count or goal
  measure in Cube returns a different number than today on a slice that includes
  `overall` rows and, for DIBELS, is grouped or filtered by `test_type` or
  window, for the current or prior year.
- Why: `test_type`, the PM assessment row and the round labels already tell PM
  rows from Benchmark rows. A DIBELS query that names none of them combines
  both, as any query that leaves out a dimension does. Hiding PM rows from the
  scores view would get in the way of the PM tiles (#6461).
- PR 3 adds `test_type` to the scores rollup and tells callers in the view's
  `ai_context` to filter or group DIBELS by it.
- `is_two_rounds_below_aimline` sits on `standard` rows, not `overall` rows. Its
  source is set per measure standard, and a round-level value would need a new
  T&L rule.
- PM score rows are a branch in `int_assessments__benchmark_scores` with
  `score_source = 'dibels_pm'`.
