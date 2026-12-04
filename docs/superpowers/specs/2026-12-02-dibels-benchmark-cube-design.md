# DIBELS Benchmark in Cube: design

Issues: [#6475](https://github.com/TEAMSchools/teamster/issues/6475) (the A12
decision, option A),
[#6473](https://github.com/TEAMSchools/teamster/issues/6473) (the spec issue).
Follows [#6508](https://github.com/TEAMSchools/teamster/pull/6508), which put
the Benchmark rows in `int_assessments__benchmark_expected_tests` and the goals
in `int_assessments__benchmark_goals`.

This design replaces the Benchmark parts of
`2026-11-23-dibels-expected-test-facts-design.md`: the Benchmark fact
`fct_dibels_benchmark_expected_tests` and the 2 Benchmark goal dimensions. The
aimline and internal PM parts of that spec are unchanged.

## Why

The Literacy Dashboard is the only place staff see DIBELS Benchmark
participation and goals. Cube holds DIBELS scores for tested students only. It
cannot say who was expected to test and did not, and it has no goals. Cube needs
both so the dashboard's Benchmark tiles can be rebuilt in Cube and checked
against the dashboard.

## Goals

- Cube answers, per Benchmark window: who was expected to test, who tested, who
  did not, who finished only part of the round, and how many students must meet
  the goal.
- No new DIBELS-only mart. DIBELS joins the generic assessment marts that
  already exist: the 2 expectation bridges, the scores fact, and
  `dim_assessment_administrations`.
- The current year matches the dashboard.

## Non-goals

- The aimline and internal PM facts. They stay on their own track (#6531 and the
  branch `anthonygwalters/feat/claude-dibels-aimline-fact`).
- Moving the state-test goals off `dim_assessment_goals` into the new goals
  fact. Filed as [#6563](https://github.com/TEAMSchools/teamster/issues/6563):
  those goals feed the DDI Suite, which has a different owner.
- Students with no ELA section (below).

## Anti-goals

- A DIBELS-only fact that copies scores the scores fact already holds.
- A fact that carries a key to another fact's row.
- A mart that reaches `int_extracts__student_enrollments_subjects` (A12).

## Decided (Charlie, 2026-12-02)

| Decision                     | Choice                                                                                                |
| ---------------------------- | ----------------------------------------------------------------------------------------------------- |
| A12                          | #6475 option A: the roster and the Benchmark intermediate read `int_students__student_enrollments`    |
| Where expectations go        | A DIBELS branch on `bridge_assessment_expectations_enrollment_scoped` and `..._student_scoped`        |
| Section rule                 | The resolver's section, for expected and tested rows alike                                            |
| Tested                       | The reference doc's definition (below)                                                                |
| Bridge grain                 | Administration, as for internal assessments. No measure in the key                                    |
| Expected measures            | A small lookup: 1 row per administration, grade and measure                                           |
| Where scores come from       | `fct_assessment_scores_enrollment_scoped`, which already holds DIBELS Composite and 1 row per measure |
| Resolver gaps                | Fix in the resolver, for all score sources (below)                                                    |
| Students with no ELA section | A data quality flag. Accept it, say so in the Cube descriptions, and investigate why                  |
| Goals                        | A generic goals fact over the frozen BM Goals sheet, `score_source` in the grain                      |
| PR split                     | 3 PRs, below                                                                                          |

## Approaches considered

- **A DIBELS Benchmark fact** over the intermediate (the old spec's plan, and
  the aimline fact's pattern). Rejected: it copies scores the scores fact holds,
  and it is DIBELS-only.
- **Fold untested rows into the scores fact.** Rejected: the fact's grain is 1
  row per score sat. Every score measure in Cube would need a tested guard, and
  the fact would gain about 15 DIBELS-only columns.
- **Extend the expectation bridges (picked).** The bridges already model "who
  was expected to sit what" for internal assessments. Scores stay in the scores
  fact. Untested = expected with no score.

For goals:

- **Widen `dim_assessment_goals`.** Rejected: it rehashes every goal key the
  scores fact uses, and DIBELS goals have a different grain (region, window,
  student group, goal type).
- **Recalculate the goal in Cube from scores.** Rejected: T&L freezes goals by
  pasting them into the BM Goals sheet, because a goal derived from the cohort
  moves as scores arrive. Frozen goals are never recalculated.
- **The goal on each score row.** Rejected: it repeats a school-level number on
  every student row, so it only sums correctly behind a per-group filter, and it
  ties the goal to tested students only.
- **A goals fact at its own grain (picked).** Goals are plan values, scores are
  actuals; Cube compares them through the shared school, grade and
  administration dimensions. This reverses the "goal counts become Cube
  measures" note in commit `89cb4a45d9`: the counts stay frozen in a fact, and
  Cube only sums them.

## What the data showed (prod, 2026-12-02)

Measured by rebuilding the scores fact's `assessment_score_key` hash on the
intermediate's tested rows. The hash matched 97.5% to 99.7% of
`int_assessments__benchmark_scores` DIBELS rows each year, which validates it.

- **Sittings agree.** `int_assessments__benchmark_scores` has 1 DIBELS sitting
  per student, year, window and measure. No tested row misses the fact because
  of a sitting mismatch.
- **Every miss is a resolver drop.** Students tested but absent from the fact:

  | Year | Has an ELA section | No ELA section |
  | ---- | ------------------ | -------------- |
  | 2023 | 147 students       | 29             |
  | 2024 | 321                | 55             |
  | 2025 | <10                | 40             |
  | 2026 | <10                | 0              |

- **Why the resolver drops them:**
  - Tested before the ELA section's start date: almost all of the "has a
    section" column. BOY testing runs before schedules start.
  - A partial round: 81 students in 2024 sat 1 measure, so mCLASS made no
    Composite. `int_assessments__score_anchors` anchors DIBELS on Composite rows
    only, so the window is never placed and the measure scores drop.
  - No ELA section at all: nothing to resolve to.
- **Expected measures are configuration.** Within a year, region, window and
  grade, every student has the same measure set. Grades 7 and 8 take ORF-Accu in
  some years and regions only.

## The build

### PR 1: spine moves (this branch, linked to #6475)

- `int_students__dibels_participation_roster` reads enrollment from
  `int_students__student_enrollments`. The code is commit `5a49eb67c3` on
  `anthonygwalters/refactor/claude-dibels-roster-off-spine`; carry the review
  findings listed on #6475 that apply to option A.
- `int_assessments__benchmark_expected_tests` reads enrollment from
  `int_students__student_enrollments` in its 1 enrollment CTE.
- Proof: a before-and-after comparison of `rpt_tableau__dibels_dashboard` with
  prod, 1 query per side (2 references to the dashboard model do not plan).
  Every differing row has a named cause. #6475 measured the expected effect.
- Merging closes #6475.

### PR 2: resolver fixes (new branch from main after PR 1 merges, `Refs #6473`)

The resolver will read `int_assessments__benchmark_expected_tests`, so before PR
1 lands it would give `fct_assessment_scores_enrollment_scoped` a path to the
extract spine (A12). Start it after PR 1 merges.

In `int_assessments__score_anchors` and
`int_assessments__resolved_section_enrollments`:

- **DIBELS anchors come from the expectation scaffold**, as internal
  assessments' anchors come from `int_assessments__scaffold`. The anchors model
  reads `int_assessments__benchmark_expected_tests`: the test date when the
  student tested (any measure, so a partial round with no Composite still
  anchors), else the window's last day. Every expectation, tested or not, then
  gets its section from the resolver by 1 rule, and the scores fact's DIBELS
  rows resolve on the same key. DIBELS scores for students outside the
  intermediate's scope (self-contained, out of district, not enrolled) keep
  their anchor from `int_assessments__benchmark_scores`; count them in the
  proof.
- **A new last tier: tested before the section.** When no tier matches on the
  test date, take the student's first section in the same subject that starts
  after the test date, in the same academic year and region. All score sources.
- Proof: before-and-after counts of resolved scores per source and year, and of
  scores whose resolved section changed. Report both on the PR.

### PR 3: DIBELS in Cube (new branch from main after PR 1 and PR 2 merge, `Refs #6473`)

- **One section rule.** The bridges take each expectation's section from the
  resolver (PR 2), not from the intermediate's own ELA section pick (first ELA
  section of the year). The intermediate cannot read the resolver back, since
  the resolver reads it; the dashboard's section moves to the resolver's in its
  `rpt_`. Expected and tested rows then share a section by construction, so no
  tested student reads as untested in Cube and no student splits across 2
  teachers. This moves some students to a different teacher on the dashboard
  (students who changed ELA sections mid-year); count them before Anthony
  decides.
- **Bridges.** A DIBELS branch on both expectation bridges, read from
  `int_assessments__benchmark_expected_tests` at 1 row per student and
  administration. Rows with a section go to the enrollment-scoped bridge; rows
  without go to the student-scoped bridge. The administration key is hashed
  through the `assessment_administration_key` macro to match the DIBELS rows of
  `dim_assessment_administrations`. The intermediate's `academic_year` uses the
  same convention as the dimension's: the scores fact's key, rebuilt from it,
  matched 99% or more of DIBELS rows.
- **Expected-measures lookup.** A new mart, 1 row per administration, grade and
  measure, from the expected assessments sheet's domain model. Keys to
  `dim_assessment_administrations`.
- **Goals fact.** A new generic mart over the frozen BM Goals sheet
  (`stg_google_sheets__dibels_bm_goals`, through a domain `int_`), the same
  source the dashboard reads. Proposed grain: `score_source`, academic year,
  school, grade, administration, student group (All Students, IEP, MLL) and goal
  type (At/Above, Well Below). The value is the frozen count of students needed
  to meet the goal. Keys to the school, grade and administration dimensions.
  Region goals are the sum over schools unless the sheet holds region rows that
  differ; check the sheet in the plan. State-test goals move in later under
  #6563, so keep the grain generic.
- **Cube.** Cubes over the 2 bridges, the lookup and the goals fact, joined to
  the existing scores and administrations cubes. Measures: expected, tested, not
  tested, round incomplete, and students needed to meet the goal. Tested follows
  the reference doc: the student sat every measure the round expected, or has a
  Composite score. Round Incomplete: some measures but not all, and no
  Composite. Not Tested: nothing.
- **Proof.** Cube's current-year counts per region, grade and window match the
  dashboard's distinct students. Every difference has a named cause.

## Revision (2026-12-03): the Cube work is its own PR

Cristina Baldor owns the Cube changes, so PR 3 splits in 2. PR 1 (#6564) is
merged. PR 2 is unchanged.

### PR 3: DIBELS marts (data team)

Everything in PR 3 above except the **Cube** and **Proof** bullets: the section
rule, the bridges, the expected-measures lookup and the goals fact. Add each new
mart to `cube.yml`'s `cube_semantic_layer.depends_on`. The marts must carry what
PR 4 needs to count Tested, Round Incomplete and Not Tested from the reference
doc's definitions, so PR 4 adds no dbt model.

Proof: each mart's grain test passes on a dev build, and the bridges' DIBELS
rows per region, grade and window match the dashboard's expected students. Every
difference has a named cause. Report the count of students who move teacher.

### PR 4: DIBELS in Cube (Cristina, [#6567](https://github.com/TEAMSchools/teamster/issues/6567))

The **Cube** and **Proof** bullets of PR 3 above. Start after PR 3 merges. The
view choice under _Left to the builder_ is Cristina's.

## Settled questions

These were open for the DIBELS owner (Anthony Walters). Each is now answered.

1. **The goal's denominator and which goal applies.** The frozen BM Goals sheet,
   as the dashboard uses it. Nothing is recalculated.
2. **The section rule.** Charlie's call, under the data model: the resolver's
   section. Still count the students who move teacher on the dashboard and
   report it on PR 3.
3. **Tested and Round Incomplete.** The reference doc's definition, under PR 3.
4. **Students with no ELA section.** A data quality flag: accept it in Cube and
   investigate why the students have no section.

Heads-up for Anthony: the aimline fact on
`anthonygwalters/feat/claude-dibels-aimline-fact` copies score rows into its own
fact. This design keeps scores only in the scores fact. Worth a look before that
branch merges.

## Left to the builder

- Names of the lookup mart and the goals fact, within the mart rubric.
- The exact tie-break inside the new resolver tier.
- Which Cube views expose the new cubes.

## Constraints

- Redact student IDs on GitHub (`Student A`). Counts under 10 read `<10`.
- Local validation:
  `uv run dbt build --select <models> --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`,
  with the same full selection on every rerun.
- Update `docs/models/dibels-dashboard-data-model.md` and the `dibels-dashboard`
  skill in each PR that changes a DIBELS model.
