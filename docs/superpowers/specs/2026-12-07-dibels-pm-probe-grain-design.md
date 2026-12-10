# DIBELS progress monitoring at probe grain

Issue: #6611. Built on PR #6531 (branch
`anthonygwalters/feat/claude-dibels-aimline-expected-tests`), which Charlie took
over on 2026-12-07.

## Intent

Progress-monitoring (PM) data reaches the DIBELS dashboard through 2 parallel
chains, 1 per method (internal goals sheet, Amplify aimline). Each chain applies
its method's expectation list and a best-score pick before any analysis, so a
probe Amplify published can vanish before anyone decides whether it counts. The
2 methods judge the same test: in AY2025 and AY2026 every aimline probe is also
an internal probe with the same score.

Charlie's direction: the aimline values are columns on the PM data, and
expectations are an analysis question applied downstream, not a data-modeling
one. This work makes the PM half of the domain model 1 row per published probe,
with both methods' columns on it, and moves expectations and the pick below it.

## Goals

- 1 Amplify PM intermediate, carrying the aimline columns.
- The PM half of `int_assessments__dibels_all_assessments` holds 1 row per
  published probe, with no expectation filter, no pick, and no row per method.
- 1 round-level model replaces the 2 met-criteria models, with the method as a
  column.
- The dashboard's output is unchanged.

## Non-goals

- What "met" means under either method. Every verdict, label and rule stays as
  it is today (academics own these).
- Removing the Trajectory columns. Academics dropped Trajectory (2026-09-24),
  but the dashboard extract still carries the fields; removing them is a
  separate change with the workbook.
- PM in the marts (#6625).
- The disabled topline models (`int_topline__dibels_pm_weekly`,
  `int_topline__student_metrics`). They stay disabled and are not repointed.

## Anti-goals

- Any change in a reported number on the dashboard or the participation roster.
  This is a refactor; a count that moves is a bug.
- A Benchmark reader of `all_assessments` noticing the change.

## Facts this design rests on (prod, 2026-12-07)

- `int_amplify__mclass__pm_student_summary` and `_aimline` hold identical rows
  and scores for AY2025 (67,984) and AY2026 (38,716). The base model also holds
  AY2022–AY2024 from the API feed (64,018 rows), where aimline is null.
- 0 rows in `stg_amplify__mclass__sftp__pm_student_summary_aimline` collide on
  the probe key, so the collision guard drops nothing today.
- The 2 expectation sheets (`int_google_sheets__dibels_expected_assessments` PM
  rows and `int_google_sheets__dibels__expected_assessments_by_levels`) carry
  identical round windows (academic year, region, grade, season, round, start,
  end) in AY2025 and AY2026. Round assignment is therefore method-neutral.
- Both expectation sheets cover AY2025 and AY2026 only. AY2022–AY2024 probes
  therefore get no round and reach no reader that matches on rounds; no year
  cutover is needed.
- No PM probe has measure `Composite`. PM periods are `BOY->MOY`, `MOY->EOY` and
  `After EOY`; `After EOY` has no round window.
- Probes that tie on the pick's order (same student, measure, day and score): 88
  groups in AY2025, 47 in AY2026. Tied probes never differ in `aimline_status`
  or `sync_date`, so which one wins changes no verdict.
- Readers of `all_assessments`: 22. Only these touch PM rows: the participation
  roster, the 2 met-criteria models, and the 2 expected-tests intermediates. The
  rest filter `assessment_type = 'Benchmark'` or
  `measure_standard = 'Composite'`. `rpt_gsheets__dibels_pm_goal_setting` reads
  Benchmark rows only.

## Approaches considered

Scope (Charlie chose B):

- A. Narrow: a probe model feeds only the expected-tests intermediates;
  `all_assessments` keeps its per-method PM rows. Smaller, but leaves 2 models
  repeating every probe.
- B. Wide: the PM half of `all_assessments` itself becomes probe grain. Touches
  the roster too, but leaves 1 PM shape for every reader.

Where per-method round results live once the met-criteria models merge (Charlie
chose 2):

- Option 1: inside each expected-tests intermediate. No shared round model, but
  2 long models get longer.
- Option 2: 1 round-level model with `model_type` as a column, each method's
  branch keeping its own logic. Chosen.

## Design

### 1. Amplify: 1 PM intermediate

- Fold the aimline join from `int_amplify__mclass__pm_student_summary_aimline`
  into `int_amplify__mclass__pm_student_summary`: `aimline_status` and
  `aimline_value_by_date` (coalesced across the 2 SFTP files, as today), and
  `aimline_season_student_goal` (the aimline file's `goal`). Keep the coalesce
  and its comment; keep the collision guard.
- The API branch (AY2022–AY2024) carries null aimline columns.
- Disable `int_amplify__mclass__pm_student_summary_aimline`.

### 2. `all_assessments` PM half at probe grain

- 1 branch, reading the merged Amplify model. Grain: 1 row per published probe
  (the Amplify probe key: student, school year, PM period, measure, probe
  number, device date, assessment grade).
- Round: left join the round windows on academic year, region, grade, season,
  and device date between start and end. `round_number`, `month_round`,
  `start_date`, `end_date` are null when no window matches (`After EOY`, years
  without PM rounds).
- Eligibility and cohort: left join
  `int_assessments__dibels_benchmark_student_summary` as today
  (`rn_pm_eligibility = 1`, same grade, the season that opened the PM period),
  and carry both `overall_probe_eligible` (internal) and
  `overall_aimline_composite_level` (aimline) as columns. No row is dropped for
  a missing match. Both columns are null on a probe at a grade other than the
  kept Benchmark sitting's, or with no Benchmark match. Those are exactly the
  probes today's inner join drops, so a reader's method gate (below) drops them
  too.
- Aimline columns: `aimline_status`, `aimline_season_student_goal`,
  `aimline_value_by_date`, and `met_measure_standard_goal` derived from
  `aimline_status` as today. Internal columns: `score_change`.
- Pick: keep `rn_highest` as a column, with `model_type` removed from its
  partition, and stop filtering on it. The partition otherwise stays as today,
  with `measure_standard` in place of `expected_measure_standard`. Add
  `probe_number desc` as the last tie-break so the pick is deterministic; it
  only separates probes that tie on day and score, which never differ in verdict
  (my call). Its `standard_exempt` A5 hash is re-pinned.
- `model_type` on PM rows becomes `'PM'`. Benchmark rows keep `'BM'`.
- `actual_row_count` on PM rows: null. Counting tested measures per round is per
  method, so it moves to the roster.

### 3. 1 round-level model

- New model `int_assessments__dibels_pm_results_union` (Charlie's name): 1 row
  per student, round, measure standard and `model_type` (`'Internal'` /
  `'Aimline'`). `_union` because it stacks the 2 method branches (A3).
- 2 branches, `union all`, each holding today's logic of its model unchanged:
  the internal branch from `int_assessments__dibels_pm_met_criteria`, the
  aimline branch from `int_assessments__dibels_pm_met_criteria_aimline`. Each
  reads `all_assessments` PM rows with `rn_highest = 1`, and applies its own
  expectation and eligibility gate, which today sits in the `all_assessments`
  branch:
  - Internal: the PM expected list
    (`int_google_sheets__dibels_expected_assessments`) by measure,
    `overall_probe_eligible = 'Yes'`, and the goals sheet as today.
  - Aimline: `by_levels`, matched on the student's
    `overall_aimline_composite_level`, as today.
- The column list is the union of both models' columns. A column only 1 method
  fills is null on the other's rows, and its description says which. Window
  partitions are computed within each branch, so they need no `model_type`.
- Uniqueness: today's met-criteria grain plus `model_type`.
- Disable both `int_assessments__dibels_pm_met_criteria` and
  `int_assessments__dibels_pm_met_criteria_aimline`. The disabled topline model
  keeps its ref to the old name.
- Sweep the old names out of yml descriptions, the reference doc and the skill
  (`rg --hidden`, `*.{sql,yml,md}`).

### 4. Readers

Every reader of the probe rows applies 1 filter set, the method gate, which
reproduces what today's `all_assessments` branch let through:

- Internal: `rn_highest = 1`, `overall_probe_eligible = 'Yes'` on the probe row,
  a round, and the measure on the internal PM expected list for that region,
  grade, season and round.
- Aimline: `rn_highest = 1`, a round, and the measure on the `by_levels` list
  for that region, grade, season, round and the probe row's
  `overall_aimline_composite_level`.

The gate reads the probe row's own eligibility columns, never the roster's
`eligibility_key` (which comes from the Composite row with
`rn_measure_year = 1`), because the probe row's columns are what today's counts
rest on.

- Round model: each branch applies its method gate.
- Participation roster: count each method's gated probes per student and round.
  This replaces the per-method `actual_row_count` it reads today. Its
  `'Internal'`/`'Aimline'`/`'BM'` keys stay; only the PM count's source changes.
- Expected-tests intermediates: every `all_assessments` PM join (score joins and
  `stint_candidates`) applies the method gate in place of
  `model_type = 'Internal'` / `'Aimline'`; the met-criteria join reads
  `int_assessments__dibels_pm_results_union` filtered on `model_type`.

### 5. Docs

- Model properties yml for every touched model.
- `docs/models/dibels-dashboard-data-model.md` and the `dibels-dashboard` skill
  (`references/model-architecture.md`, `references/diagnosing.md`), per the
  skill's update rule.

## Verification

Each check compares the branch build with the pre-change baseline (prod, or the
#6531 branch build for models prod does not have yet). Matching means equal row
counts and an empty `except distinct` both ways.

- `rpt_tableau__dibels_dashboard`: unchanged.
- `int_students__dibels_participation_roster`: unchanged.
- Both expected-tests intermediates: unchanged.
- `int_assessments__dibels_pm_results_union` filtered to
  `model_type = 'Internal'`, on the columns
  `int_assessments__dibels_pm_met_criteria` has, equals that model; the same for
  aimline.
- `all_assessments` Benchmark rows: unchanged. PM rows through each method gate
  reproduce today's per-method PM rows. Where a tie made today's pick land on a
  different probe, compare without `probe_number`, `total_number_of_probes` and
  `sync_date`, and report how many rows that covers.
- The merged Amplify model equals the aimline model on AY2025–AY2026 and the
  base model on every year, aimline columns aside.

## Left to the builder

- Column order, CTE names, and descriptions.
- Whether the round-window lookup reads 1 of the 2 sheets (they agree) or a
  `distinct` projection of it. Annotate any `distinct` per S12.
- Which baseline each check uses when prod and the #6531 branch differ.
