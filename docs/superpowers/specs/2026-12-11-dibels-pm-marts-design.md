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

## Goals, non-goals, anti-goals

- Goals:
  - PM rounds are administrations in `dim_assessment_administrations`, with the
    round label and window dates. Every DIBELS administration has a `test_type`
    of `Benchmark` or `Progress Monitoring`.
  - The enrollment-scoped expectation bridge lists who was expected to sit each
    PM measure standard in each round, with a flag per method (Internal,
    Aimline), and carries the PM goal key.
  - PM group goals are rows in `dim_assessment_goals`.
  - The scores fact holds PM probe rows, measure-code verdict rows and round
    rows.
- Non-goals:
  - Cube members and views for the PM tiles. Cristina builds them on these marts
    (#6461). This spec ships only the Cube changes that keep existing members
    working after the keys and labels below change.
  - Trajectory categories. The workbook dropped Trajectory on 2026-09-28.
  - Changing any met, status or category rule. Those are T&L's, and the
    intermediate already holds them.
  - Moving PM rows to the resolver's section rule follow-up (see _For Claude_ on
    #6625).
- Anti-goals (a failure even if it builds):
  - A DIBELS Benchmark count or goal measure in Cube returns a different number
    than today, for the current or prior year, other than the relabelled
    response type the design names.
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
- `dim_assessment_administrations` holds 1 DIBELS administration per region and
  Benchmark window, all with a null `test_type`. `dim_assessment_goals` holds
  DIBELS Benchmark rows only, with the students-needed counts.
- The scores fact holds DIBELS Benchmark Composite rows as `overall` and 8
  measure standards as `group`.

## Design

### Administrations

PM administrations come from `int_assessments__dibels_pm_expected`, filtered to
live sheet rows. 2 kinds, both `assessment_type = 'dibels'` and
`test_type = 'Progress Monitoring'`:

- A **round administration**: 1 per region, academic year and round.
  `module_code = 'Composite'`, `administration_period` = the round label (for
  example `BOY->MOY R2`), window dates from the round.
- A **measure administration**: 1 per region, academic year, round and measure
  standard. `module_code` = the measure standard.

Both are needed because expectations, goals and probes are set per measure
standard, while round results and measure-code verdicts span several measure
standards. Each score row and each expectation row then points at 1
administration, and the bridges stay at 1 row per student, section and
administration (#6730). See _Decisions to confirm_, item 1.

Existing DIBELS Benchmark administrations get `test_type = 'Benchmark'`.
`test_type` is an input to `assessment_key` and `assessment_administration_key`,
so every DIBELS Benchmark key is rehashed (see _Breaking changes_).

`dim_assessments` gains the PM assessments: 1 for the round (`Composite`) and 1
per measure standard, each with `test_type = 'Progress Monitoring'`.

### Expectations

`int_assessments__expected_tests_union` gains a `dibels_pm` branch over
`int_assessments__dibels_pm_expected`:

- 1 row per student, measure administration, with `is_internal_expected` and
  `is_aimline_expected` flags. A measure standard both methods expect is 1 row
  with both flags true.
- 1 row per student and round administration, with the same 2 flags, true when
  the method expected any measure standard that round. Cube counts round
  participation from these rows.
- Sections come from `int_assessments__resolved_section_enrollments`, as every
  family does today.
- Only live sheet rows: `assessment_include` and `pm_goal_include` blank. The
  flag has to reach the expected rows first (_Decisions to confirm_, item 2).
  This is a filter on the sheet's switch, not on a year: today it leaves out all
  of AY2024, and AY2024 comes in on the next build if T&L switches it on.

`bridge_assessment_expectations_enrollment_scoped` gains the 2 method flags.
They are null on other families' rows. PM rows have no place on the
student-scoped bridge, which holds rows without a section.

### Goals

`dim_assessment_goals` gains PM goal rows from
`stg_google_sheets__dibels_pm_goals` (live rows only), at school grain with
region values repeated, as #6711 does: 1 row per school, academic year, grade,
round and measure standard.

- A measure axis: `response_type_code`, the measure standard. It joins to the
  score rows' column of the same name. Null on every other family's rows.
- The goal values, as columns (names are proposals; see item 4):
  `starting_score_goal` (Starting Words), `round_growth_goal`,
  `cumulative_growth_goal` (Cumulative Growth Words, the bar a probe is held
  to), `benchmark_goal` and `benchmark_goal_padded`.
- `assessment_administration_key` points at the measure administration.
- `assessment_goal_key` gains `response_type_code` as an input. That rehashes
  every goal key (see _Breaking changes_).

On the bridge, a measure expectation row carries the PM goal key for its own
round's goal when the Internal method expects it (_Decisions to confirm_, item
3). The Aimline method has no group goal: each student's aimline is a
per-student target on the score row. Round expectation rows carry no goal key.

### Scores

`int_assessments__benchmark_scores` gains a PM branch, or a sibling model feeds
the fact (left to the builder). 3 response types, the same for Benchmark and PM:

| `response_type` | PM row                                    | Benchmark row          |
| --------------- | ----------------------------------------- | ---------------------- |
| `overall`       | 1 per student and round                   | Composite (unchanged)  |
| `group`         | 1 per student, round and measure code     | not built (see item 5) |
| `standard`      | 1 per probe: student, round, measure std. | each measure standard  |

Benchmark measure standards move from `group` to `standard`, as decided on
#6625. `response_type_code` holds the measure code on `group` rows and the
measure standard on `standard` rows.

PM `standard` rows sit on the measure administration; `group` and `overall` rows
sit on the round administration. A probe lands once, whatever the number of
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

- DIBELS Benchmark `assessment_key` and `assessment_administration_key` rehash
  (`test_type` added). Consumers: the scores fact, both bridges, the goals
  dimension and every Cube join on them.
- Every `assessment_goal_key` rehashes (`response_type_code` added). Consumers:
  the goals dimension, the enrollment-scoped bridge, the goals cubes.
- DIBELS Benchmark measure standards move from `response_type = 'group'` to
  `'standard'`. Any Cube member filtering DIBELS on `group` changes in the same
  PR (#6567's members).

## Delivery: 3 PRs

1. **Benchmark relabel.** `test_type` on DIBELS administrations and assessments,
   and Benchmark measure standards moved to `standard`. No PM rows. Breaking,
   with its Cube update. Proves the Benchmark anti-goal before PM rows land.
2. **PM administrations, expectations and goals.** Both administration kinds,
   the PM assessments, the `dibels_pm` union branch and bridge flags, the PM
   goal rows and the goal key widening. Breaking for goal keys, with its Cube
   update.
3. **PM scores.** The 3 PM response types and the new score columns.

Each says `Refs #6625`. This branch is linked to #6625, so the PR that merges
from it closes the issue: open PRs 1 and 2 from their own branches, and PR 3
from this one.

## Decisions to confirm (data model owner)

1. **Administration grain.** Proposed: round administrations plus measure
   administrations, as above. The alternative, round administrations only, puts
   several measure-standard expectation rows on 1 administration and breaks the
   bridge's 1-row-per-test grain from #6730: a score would reach every measure
   standard's expectation and each goal measure would double-count.
2. **How `assessment_include` reaches the expected rows.** Proposed: add it to
   `int_google_sheets__dibels_pm_expectations`, so each consumer filters on it
   as every other DIBELS consumer does. Alternative: join the expected rows to
   the Expected Assessments sheet's flag in the union branch.
3. **Which goal a PM expectation carries.** Proposed: its own round's goal. A
   Benchmark window carries the goal its next window is measured against; a PM
   round's goal is set for that round.
4. **Goal value column names.** Proposed above; the sheet's names (Starting
   Words, Cumulative Growth Words) are reading-specific, so the mart names say
   score.
5. **Benchmark `group` rows.** Proposed: none. The decision on #6625 adds
   measure-code rows for PM, where a verdict exists at that grain. Benchmark has
   no measure-code verdict to store.

## Open questions

- **AY2024 (Anthony, for T&L).** Every AY2024 PM row on the Expected Assessments
  sheet is switched off, so AY2024 PM stays out of the marts, as it is untested
  on today's dashboard. Does T&L want it on? If so, T&L clears the flag, and the
  participation roster needs AY2024 PM rows (a code change).

## Verification

- dbt: uniqueness tests on each changed model; `unique` on each mart's key; FK
  population of the new administration and goal keys (`marts/CLAUDE.md`, _Verify
  FK population_).
- PR 1: every DIBELS Benchmark Cube measure returns the same numbers before and
  after, for the current and prior year.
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
