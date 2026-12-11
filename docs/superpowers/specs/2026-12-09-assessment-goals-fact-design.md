# One home for assessment goals

Issues: #6627 (slice 2), #6563 (slice 3), #6628 (slice 4). Umbrella: #6626.
Slice 5 (#6625, DIBELS progress monitoring) is out of scope: its administrations
do not exist in the marts yet.

## Why

Assessment goals live in 3 marts today: `dim_assessment_goals` (state-test and
DDI percent goals), `dim_assessment_module_goal_rules` (DDI adjustments by
module type) and `fct_assessment_goals` (DIBELS Benchmark student counts). Each
score row carries keys to the first 2, and Cube applies the DDI module rule per
score row. DIBELS goals sit in a separate fact with a `goal_level` switch and a
Cube diamond (`locations` and `regions` both joined directly).

This change puts every goal in 1 mart, `dim_assessment_goals`, with the module
rule applied in dbt.

## Goals, non-goals, anti-goals

- Goals:
  - `dim_assessment_goals` holds every state-test, DDI and DIBELS Benchmark
    goal, each value on the 1 row whose grain gives it 1 answer.
  - The DDI module rule is applied in dbt, once.
  - Each score row reaches its goals through 1 key, so the DDI "highest goal
    among the slice's scored rows" rule (#6417) keeps working in Cube.
  - `dim_assessment_module_goal_rules`, `fct_assessment_goals` and
    `assessment_module_goal_rule_key` are retired.
- Non-goals:
  - DIBELS PM goals (#6625).
  - Campus or state goals, and an organization-unit dimension. None are needed
    while every goal level is a column.
  - Changing any goal value or rule. Values and their meaning belong to the DDI
    and DIBELS owners; this is a structure change only.
- Anti-goals (a failure even if it builds):
  - Any DDI Suite, State Testing Analysis Tool or DIBELS goal measure returns a
    different number than today, for the current or prior year.
  - A score row that matches a goal today and loses it.

## Approaches considered

| Approach                                                                                                                                | Verdict                                                                                                                                                                                                    |
| --------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Wide dim at the goal sheets' grain (school × year × grade × subject × module type; × period for DIBELS); levels and variants as columns | **Chosen.** Each value has 1 answer at this grain. Each score matches 1 row. Goals exist as soon as they are in the sheet.                                                                                 |
| The same wide dim at administration × school × grade                                                                                    | Rejected. Repeats each goal on every administration of the same module type (a Down copy inside the table), and a goal waits for its administration to exist.                                              |
| Long goals fact (administration × org unit × grade × group × goal type), compared through shared dimensions                             | Rejected. Cube's multi-fact views need every shared dimension joined directly to both facts; the scores fact has no school or grade, and #6417's scored-rows rule can't hold across 2 separate aggregates. |
| Effective goal values copied onto each score row                                                                                        | Rejected. Copies 1 value onto thousands of rows of the largest fact.                                                                                                                                       |
| No goals mart                                                                                                                           | Not possible. Cube reads marts only (A8), no existing mart has the grain, and the DDI comparison depends on the query's slice, so dbt can't store it as a per-row verdict.                                 |

## Rule amendment (`.claude/rules/dbt-marts.md`, _Grain_)

Slice 1's goal bullet says a group goal is never reached through a key on an
event row. This design does exactly that, so the bullet changes in this PR:

- A goal set for a group is a row in 1 goals dimension at the grain the goal is
  set at. An event row carries 1 key to it when each event falls under exactly 1
  goals row. Goal levels above that grain (region) are columns, the same value
  on every row they cover; consumers aggregate them with `max`, or a nested
  aggregate where they must be summed.
- Wide on structure, long on data. A fixed list (goal levels, raw vs
  differentiated, the 3 student groups the goal sheet has columns for) may be
  columns. A list someone extends by adding sheet rows (module types, subjects)
  is part of the grain.
- A per-event verdict (`is_mastery`) and a per-student target keep their current
  wording.

A6 ("long in the core") gets a pointer to this carve-out.

## Design

### `dim_assessment_goals`, rebuilt

Grain: 1 row per school × academic year × grade level × goal scope, where the
scope is:

- academic goals: subject and module type (module type null for state tests,
  which the module rule does not cover; `state_assessment_code` as today);
- DIBELS Benchmark: benchmark period.

| Column                                                                                     | Meaning                                                                                                                                                            |
| ------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `assessment_goal_key`                                                                      | PK through the `assessment_goal_key` macro (A7), inputs extended with module type and benchmark period, and a family literal first so the 2 scopes cannot collide. |
| `location_key`                                                                             | FK to `dim_locations`.                                                                                                                                             |
| `assessment_administration_key`                                                            | FK to `dim_assessment_administrations`. DIBELS rows only: the region's Benchmark administration for the year and period (exactly 1). Null on academic rows.        |
| `academic_year`, `grade_level`, `academic_subject`, `module_type`, `state_assessment_code` | Degenerate scope columns, null where the scope doesn't use them. The builder drops any with no Cube reader.                                                        |
| `grade_goal`, `school_goal`, `region_goal`, `assessment_band_goal`                         | Raw percent goals from the academic goals sheet. Region values repeat on every school in the region.                                                               |
| `grade_goal_differentiated`, `school_goal_differentiated`, `region_goal_differentiated`    | The raw goal with the DDI module rule applied; Illuminate module types only.                                                                                       |
| `school_students_needed_count`, `_iep`, `_mll`                                             | DIBELS Benchmark: students the school's goal needs At or Above Benchmark, for All Students, IEP and MLL.                                                           |
| `region_students_needed_count`, `_iep`, `_mll`                                             | The same for the region, repeated on every school in it.                                                                                                           |

Only columns a Cube member reads ship ("every column has a reader").
`organization_goal`, `grade_band_goal` and `quarterly_assessment_goal` are
dropped unless the builder finds a reader; `quarterly_assessment_goal` is used
inside the rule in dbt.

Stays a view unless the scores fact's rebuild needs otherwise; if made a table,
FKs move to `config.meta.foreign_key` (`marts/CLAUDE.md`).

### Upstream: `int_assessments__goals` (domain `int_`)

1. Academic rows: `int_assessments__academic_goals` (school × year × grade ×
   subject), high school null-grade rows expanded to grades 9-12, crossed with
   the Illuminate module types the region's rules sheet names for that subject
   and grade. Apply the rule exactly as Cube does today
   (`grade_goal_differentiated` in `student_assessment_scores.yml`):
   `coalesce(rule.goal, if(module_type in ('QA', 'CRQ', 'MQQ'), quarterly_assessment_goal, null), base_goal + coalesce(rule.goal_offset, 0))`.
   Module types with no rule get the raw goal, as today.
2. DIBELS rows: `stg_google_sheets__dibels_bm_goals` at school × year × grade ×
   period, IEP and MLL kept as columns (no unpivot), joined to the region's
   Benchmark administration for the FK.
3. `union all` of both, unique on the grain (error test).

Step 1's module-type list must include every Illuminate module type a score can
carry, or a score loses its raw goal. The builder either crosses with the module
types in `dim_assessments` or keeps a null-module-type row as a fallback; check
against today's match rate.

### Scores fact

`fct_assessment_scores_enrollment_scoped` keeps `assessment_goal_key`, rehashed
with the score's module type added (internal branch) and unchanged inputs plus
the family literal (state branch). DIBELS score rows stay null: no Cube member
compares a DIBELS score row with its goal. Remove
`assessment_module_goal_rule_key` and the `module_goal_rules` CTE and joins.

### Retire

Disable `dim_assessment_module_goal_rules` and `fct_assessment_goals`
(`enabled: false`; never delete), and
`int_assessments__benchmark_goal_counts_unpivot` if nothing else reads it.
Remove the `assessment_module_goal_rule_key` macro once nothing calls it. Update
`cube.yml`'s `depends_on`.

### Cube

- `student_assessment_goals` reads the rebuilt dim. The scores cube's join to it
  stays; `student_assessment_module_goal_rules` and its join are deleted.
- The 3 `*_goal_differentiated` dimensions become plain columns. Their `_max_*`
  helpers, `*_goal_distance` and `*_goal_status` measures keep their SQL shape.
- `student_assessment_goal_counts` is deleted. Its members move to
  `student_assessment_goals`, which gains `many_to_one` joins to
  `student_assessment_administrations` and `locations` for the goals view only
  (`join_path`); the scores view keeps its existing `locations` path.
- Region counts sum with a nested aggregate: inner `max` grouped by region,
  administration and grade, then `sum`. Proven locally on Cube 1.8.37 with
  `add_group_by` on a joined member (`regions.region_key` through `locations`);
  its compiled SQL matched a hand-written query.
- `student_assessment_goals_view` access: `row_level` on the school's
  `abbreviation`, as on the scores view. A school-scoped viewer still sees their
  region's goal on their school's rows. The `goal_level` filter and its OR
  branch go.
- Public member names stay where the meaning is unchanged. `goal_level` and
  `student_group` leave the goals view; the group is in the member name.
- #6397's open item (the exact-equality "met" check in `grade_goal_status`)
  carries over unchanged.

## Breaking changes

- `assessment_goal_key` changes composition on both the dim and the scores fact.
- `dim_assessment_goals` gains DIBELS rows, module-type rows and columns.
- `fct_assessment_goals` and `dim_assessment_module_goal_rules` are disabled;
  `assessment_module_goal_rule_key` leaves the scores fact.
- #6627's "no change to existing DIBELS keys" condition is waived; its "same
  numbers" condition stands.
- Every Cube reader ships in this PR.

## Verification

- dbt: `unique` on `assessment_goal_key`; the `int_` grain test; FK population
  of `assessment_goal_key` on the scores fact, compared with today's match rate
  (`marts/CLAUDE.md`, _Verify FK population_).
- A warn test on the goals sheet staging that region goals agree across a
  region's school rows (0 of 280 keys disagree today), since Cube's `max` would
  hide a disagreement.
- Every region DIBELS goal has at least 1 school row carrying it, or the
  nested-aggregate measure drops it. Today's counts match (134 and 134); confirm
  key for key.
- Before and after, for the current and prior academic year, the same numbers
  from: every DDI Suite differentiated goal, distance and status measure; the
  State Testing Analysis Tool goal members (#6577); and the DIBELS goal
  measures.

## Left to the builder

- Whether any dropped sheet column has a reader.
- The module-type fallback in step 1.
- The rule's grade-range match where the expanded high school grades straddle a
  rule boundary.
