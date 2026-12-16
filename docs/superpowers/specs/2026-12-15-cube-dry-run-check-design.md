# Local dry-run check for Cube multi-stage measures

Refs #6726. Context: #6723, #6795, PR #6820.

## Why

Twice now, a change made a Cube multi-stage measure too complex for BigQuery to
plan, and nobody noticed until users hit it. #6723 stayed broken for 9 days. In
#6795 a share failed whenever `count_students` sat beside it. Both breaks came
from changes upstream of the Cube files: a view-wide filter in #6723, and a dbt
view chain in #6795. The existing `cube-model-check` workflow only compiles the
model, so it cannot see a planning failure.

## Goals

- A local pytest check that fails when any multi-stage measure stops planning in
  BigQuery.
- It covers the query shapes that broke before: each share alone, with
  `count_students` beside it, and with `count_students` sliced by a status
  field.
- It can point at a dev schema, so a dbt change can be checked before merge
  against the marts it rebuilt.
- Claude runs it before pushing a Cube model change, or a dbt change that a Cube
  mart depends on.

## Non-goals

- No GitHub Actions run and no daily run. Charlie decided not to give the repo's
  GitHub identity BigQuery access or a perimeter rule. CI does not pick the file
  up, because each workflow names its test files.
- No headroom margin (fail below N copies). The check fails only on a real
  planning error.
- No pre-push hook.

## Anti-goals

- A check that passes because the query compiled to `WHERE (1 = 0)`. A
  default-deny query is trivially plannable, so the test must use a security
  context that reaches real rows.
- A check that skips silently. Missing credentials or a missing Cube compiler
  fail the run with a message saying what to fix.

## Approaches considered

1. GitHub Actions on Cube PRs, plus a daily run. Rejected: it needs BigQuery
   read access to `kipptaf_marts` (student PII) for the repo-wide GitHub
   identity, plus a VPC-SC ingress rule for BigQuery.
2. A daily in-cluster run with an alert. Rejected with option 1: it finds a
   break only after merge.
3. A local test, plus a dataset option for dbt changes. Chosen by Charlie. It
   uses the developer's own Google Cloud login, which already reaches BigQuery
   inside the perimeter.

## Design

- **File:** `tests/cube/test_cube_dry_run.py`. It is not added to any workflow.
- **SQL source:** compile Cube's SQL offline with the Cube schema compiler in
  `src/cube/node_modules` (as `src/cube/compile-meta.js` does for `/meta`),
  through a small node script that takes a query object and prints the BigQuery
  SQL. Cristina's spike on #6726 showed that offline SQL matches Cube Cloud's.
  The script is the builder's call; extending `compile-meta.js` is fine.
- **Security context:** compile with a context that the view's `access_policy`
  admits: the `student` group, and `allowed_student_abbreviations` set to every
  `abbreviation` in `kipptaf_marts.dim_locations`, read at test time. Do not
  hardcode the list. Assert that the compiled SQL does not contain `1 = 0`.
- **Cases:** enumerate every `multi_stage: true` measure with `public: true`
  from the model files; never hardcode the list. For each, take every view that
  includes it, and build these queries:
  1. the measure alone, grouped by the dimensions its helper measures'
     `grain.exclude` lists;
  2. the same, plus `count_students`, when the view exposes it;
  3. the same, plus `count_students` and `is_iep`, when the view exposes both.

  Filters match how the shares are read: `response_type` overall where the view
  has it, and the current academic year. Take the year from
  `dim_dates.is_current_academic_year`, not a literal.

- **Dry run:** `google.cloud.bigquery`, with
  `QueryJobConfig(dry_run=True, use_query_cache=False)` and the developer's ADC.
  Fail on any error, with the measure, the case and BigQuery's message. One
  parametrized test per case, so a failure names its query.
- **Dataset option:** `--cube-marts-dataset <dataset>` (default
  `kipptaf_marts`). With a dev dataset, rewrite `kipptaf_marts.<table>` to
  `<dataset>.<table>` only for tables that exist there, and leave the rest on
  prod, the way `--defer` does.
- **Rules:**
  - `.claude/rules/cube-authoring.md`: run the test before pushing a change to
    `src/cube/model/`.
  - `src/dbt/kipptaf/models/marts/CLAUDE.md`: after a `--target dev` build of a
    change to a mart that Cube reads, or anything upstream of one, run it with
    `--cube-marts-dataset zz_<user>_kipptaf_marts`.
  - Each rule gives the run command.

## Left to the builder

- The node script's shape and how the test calls it.
- How to map a public share to its grouping dimensions through its helpers.
- Whether `sum_region_students_needed*` on the goals view gets case 1 only (that
  view has no `count_students` or `is_iep`).

## Done when

- The test passes on `main` against prod.
- It fails when pointed at a dataset where `dim_student_enrollments` reads the
  pre-#6820 rollup. One way to get that dataset: a dev build of the pre-#6820
  `int_students__enrollment_status_rollup` SQL.
- Both rules are in place, and `trunk check` is clean.
