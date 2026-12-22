# Literacy "fix Cube" items: dbt marts (PR 2 of #6817)

Rule for every item: Cube matches what the Literacy Dashboard does. PR 1 (#6949)
shipped the Cube-only items. This PR holds the items that change a mart, so each
one waits on a data model owner decision below.

## Items

| #   | Item                                                                                  | Dashboard sheets                                                                             | Today in Cube                                                                 |
| --- | ------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| 1   | Roster rule on DIBELS Benchmark scores: enrolled in the window, not NJ self-contained | Composite by School, Demographics, Composite Over Time, Cohort Over Time, School Performance | Counts every Benchmark score: 82 more students than the roster for AY2026 BOY |
| 2   | Missing Assessment growth group, counted in the denominator                           | Growth by School, Growth by Teacher                                                          | Growth shares divide by students with both composites only                    |
| 3   | Amplify growth rating per student and measure                                         | LP - Report Card Audit                                                                       | No member                                                                     |
| 4   | Internal-method verdict per expected student: Met, Not Met, No Data                   | Region Overview PM - Met Goal                                                                | `is_padded_benchmark_met` on scored rows only                                 |
| 5   | Mobility goal-setting counts from the goals sheet                                     | Mobility sheets                                                                              | Live counts; waits on Asana approval 1221664260844555 (pending)               |

## Owner decisions

1. Roster flag. The scores fact already joins its expected-test row: a DIBELS
   Benchmark score with no row in
   `bridge_assessment_expectations_enrollment_scoped` is off the roster (82
   students, AY2026 BOY). Proposed: Cube-only, an `is_expected` dimension on
   `student_assessment_scores` from the existing join, so no mart changes.
   Alternative: an `is_expected` column on
   `fct_assessment_scores_enrollment_scoped`.
2. Missing Assessment. The group needs a row for an expected student with no
   start or end composite, which the scores fact cannot hold. Proposed: a growth
   group on `student_assessment_expectations` (the end window's expected row,
   reading the score's `proficiency_level_change_since_first_period` through the
   existing `sub_query` pattern), with Missing Assessment when it is null.
   Cube-only. Alternative: a growth column on the bridge. Needs T&L's answer on
   validation decision litg-11 too: whose roster counts (the end window's
   expected students, or every student enrolled in the year).
3. Amplify growth rating. Proposed: 2 columns on
   `fct_assessment_scores_enrollment_scoped`, from
   `int_assessments__dibels_all_assessments` through
   `int_assessments__benchmark_scores`:
   `vendor_growth_rating_since_prior_period` (Amplify's semester growth) and
   `vendor_growth_rating_since_first_period` (year growth). DIBELS Benchmark
   rows only; null elsewhere (R1: no `amplify_` prefix). Owner picks the names
   and whether 1 column keyed by window is enough.
4. Internal-method verdict. Proposed: a `sub_query` dimension on
   `student_assessment_expectations`, as `progress_goal_category` does for the
   aimline method: Met or Not Met from the score's `is_padded_benchmark_met`, No
   Data when the expected row has no score. Cube-only. Alternative: a verdict
   column on the bridge.
5. Mobility counts: only if the approval is approved. Then the goal-setting
   counts become columns on `dim_assessment_goals` (a fixed list, allowed by
   _Grain_), read by `student_assessment_goals_view`.

Items 1, 2 and 4 can ship Cube-only. If the owner agrees, they move to a Cube PR
and this PR keeps item 3 (and 5 once approved).

## Steps, once decided

1. dbt: add the columns the decisions keep in dbt, build
   `fct_assessment_scores_enrollment_scoped+` in dev, tag new student-level
   columns `contains_pii: true`.
2. Cube: add the members, test on a local Cube over the dev build, run
   `uv run pytest tests/cube/`.
3. Turn on each waiting comparison in the Literacy validation files (PR #6748)
   and run `compare`.
4. Update `docs/models/dibels-dashboard-data-model.md` and the
   `dibels-dashboard` skill with the decisions.

## Revision 2026-12-18: item 6

Benchmark measure scores from a sitting with no composite. Amplify sends no date
for these sittings, and `fct_assessment_scores_enrollment_scoped` keeps DIBELS
rows only where `test_date is not null`, so it drops them (43 students for
AY2026 BOY, each with a resolved section). Proposed: date them by the window's
last day, as `int_assessments__score_anchors` anchors untested students. Changes
a mart, so it stays in this PR.

## Revision 2026-12-21: owner approval and scope

The DIBELS owner approved every item on 2026-12-21. Items 1, 2 and 4 ship
Cube-only in a separate Cube PR. This PR keeps the 3 mart items: 3 (growth
rating), 5 (Mobility counts from the BM Goals sheet, as columns on
`dim_assessment_goals`) and 6 (undated sittings on the window's last day).
