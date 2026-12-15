# Bind student status spans to stints once; buckets at stint x subject grain

Refs #6815. Context: #6795 (open, the planning failure), #6794, #6723.

## Intent

`dim_student_enrollments` is too expensive for BigQuery to plan. Since #6794
joined `int_students__enrollment_status_rollup` to it, a Cube share measure plus
`count_students` fails with "query is too complex" (#6795).

The cost is duplicated work inside the views, not one heavy input:

- Each status model (ELL, IEP, meal, bucket) binds its own spans to enrollment
  stints. BigQuery inlines `int_students__enrollment_stints` about 7 times per
  copy of the dimension.
- `int_students__bucket_assignments` reads the wide roster
  `int_students__student_enrollments` only as an enrolled-student filter that
  both of its readers already apply.

Remove the duplication first, so that any later materialization (#6795) builds
the smallest model that works. Fix a grain violation on the way: a bucket varies
by subject, so it belongs at stint x subject, not on the stint dimension
(_Grain_, "Across", in `.claude/rules/dbt-marts.md`).

## Evidence (2026-12-15, dry runs against prod)

Cube's compiled SQL for `pct_students_at_level` plus `count_students` by
`mastery_level` (overall, Illuminate, 2025), with relations swapped inline. A
failure is "Not enough resources for query planning". "Stacked copies" is the
plain `count_students` query `UNION ALL`-ed N times, a relative headroom
measure.

| Dimension variant                      | Share + count | By `is_iep` | Stacked copies   | By bucket                  |
| -------------------------------------- | ------------- | ----------- | ---------------- | -------------------------- |
| Current                                | fails         | fails       | 6 plan, 8 fail   | n/a                        |
| No rollup join                         | plans         | n/a         | 28 plan, 40 fail | plans with the bucket mart |
| Buckets moved, bindings as today       | plans         | plans       | 14 fail          | fails                      |
| Bind once, buckets moved (this design) | plans         | plans       | 14 plan, 20 fail | fails                      |

- View-expansion leaf reads: `dim_student_enrollments` 553; the rollup 434, of
  which `int_students__bucket_status` read twice is 292;
  `int_students__bucket_assignments` 124, of which the wide roster is 114.
- Fixing only the bucket path (roster join dropped, bucket status read once,
  buckets left on the dimension) still fails share plus count.
- Bucket usage by the Cube service account, last 90 days: scores fact 2,465
  jobs, expectations bridge 2, section enrollments 1, attendance daily 1. All
  but 8 of the scores jobs are plain group-by queries; the 8 are multi-stage
  shares sliced by bucket, and 2 of them failed planning.
- The `proficiency_rollup` build shape (1 plain group-by with `is_iep` and
  `bucket` through 2 role joins to the bucket mart) plans against this design,
  even stacked 4 times. Only the multi-stage share by bucket fails.

## Goals

- Share plus `count_students` plans unsliced and sliced by `is_iep`, `is_ell`,
  and `meal_eligibility`.
- At least 14 stacked `count_students` copies plan.
- Every ELL, IEP, meal, and bucket value per stint is unchanged.
- Buckets live at stint x subject grain. Scores and expectations expose 1
  `bucket` member.

## Non-goals

- A share sliced by bucket alongside the dimension. No view-only design in the
  spike plans it. It returns to #6795 with the materialization comparison.
- Any materialization change.
- Any status rule change: ELL any span, IEP latest span, the meal October 15
  rule, bucket latest span with `Bucket 4` fill from 2025-26.
- `dim_student_section_enrollments`, which also reads stints, and
  `dim_student_504_status`.

## Anti-goals

- A changed count or label for any stint. Value parity is a merge gate.
- A bucket member that can silently put 1 student in 2 bucket groups.

## Approaches

- **A. One long model holds the binding, read by both consumers (chosen).** The
  status models return to span grain. A new domain model unions their spans and
  binds them to stints once. The rollup and the bucket mart both read it. Cost:
  1 more model. It gives the binding 1 home and gives #6795 1 table candidate.
- **B. Each reader binds for itself.** No new model, but the binding logic lives
  in the rollup and the bucket mart, and a materialization needs 2 tables. A
  macro would share the code but not the query-time cost.
- **Dropped: the rollup becomes the bound model, and the dimension picks each
  status off it.** The dimension would reference the view once per status, which
  is 3 expansions and worse than today.
- **Dropped: a pivot straight to stint grain with `ela_bucket` and
  `math_bucket`.** Puts subject wide in an intermediate (A6).

Charlie chose A. He also chose to drop buckets from the attendance and
section-enrollment views, and to show 1 `bucket` member where a subject exists.

## Design

### 1. `int_students__bucket_assignments`: drop the roster join

Delete the inner join to `int_students__student_enrollments` (`rn_year = 1`).
Both readers already restrict to enrolled students: the new union model binds
bucket spans by student, region, academic year, and date, and
`int_extracts__student_enrollments_subjects` drives from the roster.
`rn_assignment_year_desc` partitions by year, region, student, and subject, so
extra rows for unenrolled students do not change an enrolled student's rank.
Update the model description and drop the unit-test case that asserts the
filter.

### 2. Status models return to span grain

`int_students__ell_status`, `int_students__iep_status`, and
`int_students__meal_eligibility_status` stop reading
`int_students__enrollment_stints`. Each emits its source spans per student and
region, unclipped.

- Grain stays (`student_number`, `_dbt_source_project`, `effective_date_start`),
  the grain their uniqueness tests already assert. The overlap tests keep
  working unchanged.
- Drop the stint columns (`academic_year`, `entrydate`, `_dbt_source_relation`)
  from their output and properties.
- **NJ legs** end at their existing raw spans (`nj_leg_raw` in IEP and meal).
  ELL's NJ legs resolve `student_number` from `stg_powerschool__students` on
  `studentsdcid = dcid` and region, instead of through the stint's
  `students_dcid`.
- **Miami legs** have no source dates. Today each takes the stint's window. Each
  becomes 1 span per student covering every date (open start, `9999-12-31` end).
  Binding clips it to each stint, which gives today's result. These spans now
  start from `int_students__student_core_fields` (IEP, ELL) and
  `int_focus__students` (meal) instead of from stints, keeping today's
  `'No IEP'` and `'Unknown'` defaults. A Miami stint whose student is missing
  from those tables would read null instead of the default; on 2026-12-15, 0 of
  9,983 Miami stints were missing. (Claude's call.)
- `int_students__bucket_status` is retired: the union model holds its data in
  full. Delete it and its tests per _Retiring a model_ in
  `.claude/rules/dbt-models.md`; move its unit-test cases to the union model.
  `int_students__bucket_assignments` is the bucket span model.

### 3. New domain model: the stint binding

Proposed name `int_students__enrollment_status_union` (A3 reshape suffix;
Charlie confirms).

- Reads `int_students__enrollment_stints` once, the 3 status models, and
  `int_students__bucket_assignments`.
- Unions the spans long with `status_type` (`ell`, `iep`, `meal`, `bucket`),
  `subject` (bucket only), and typed status columns, null where they do not
  apply (S17 padding).
- Left-joins stints to the union on student, region, and date overlap, and clips
  each span to the stint (`greatest` start, `least` end). Bucket spans also
  match on `academic_year`, as `int_students__bucket_status` does today, so an
  assignment with no exit date never reaches a later year's stint. The bucket
  conversions move here unchanged: `exit_date` is half-open (minus 1 day), and
  same-day assignments and stints that exit on their entry date cover no date.
  Express the per-type join as a named column on the span side (S10), not an
  `or` in `on`.
- A stint with no span keeps 1 row with null `status_type`, so both readers see
  every stint without reading stints again.
- Carries the stint keys and `grade_level`, and computes the picks as ranks (A5,
  `standard_exempt` with pinned hashes): latest span per stint, status type, and
  subject; the meal October 15 rank.
- Grain: stint x `status_type` x `subject` x the span's unclipped start
  (`assignment_date` for buckets). Clipped starts collide when 2 spans begin
  before the stint's entry date. Uniqueness test at `error`.

### 4. `int_students__enrollment_status_rollup`: pivot of the union model

Reads only the union model. Pivots ELL, IEP, and meal to stint grain with the
same rules and the same output columns, minus `ela_bucket` and `math_bucket`.
Keeps its grain test. The 2-stints and 2-ELL-spans unit tests stay, with inputs
rewritten for the new parents. The bucket unit test moves to step 6.

### 5. `dim_student_enrollments`: drop the buckets

Remove `ela_bucket` and `math_bucket` from the SQL, the contract, and the
properties. Grep `marts/` and `extracts/` for `select *` consumers of the
dimension and update their contracts.

### 6. New mart: buckets at stint x subject

Proposed name `dim_student_enrollment_buckets` (Charlie confirms).

- 1 row per stint and subject (`Reading`, `Math`) for stints from 2025-26 on,
  excluding grade 99. Before 2025-26 and on grade 99 rows there is no row, and
  the consumer's left join reads null, as the dimension column does today.
  (Claude's call: same consumer result, fewer rows.)
- `bucket` is the latest span's bucket, or `Bucket 4` when the stint has no span
  for that subject.
- Columns: `student_enrollment_bucket_key` (PK, `generate_surrogate_key` over
  the `student_enrollment_key` inputs plus `subject`), `student_enrollment_key`
  (FK to `dim_student_enrollments` under `config.meta.foreign_key`), `subject`,
  `bucket`. Every FK resolves: the mart's stints come from
  `int_students__enrollment_stints`, and the `equal_rowcount` test at `error` on
  `int_students__student_enrollments` (which inner-joins stints) keeps the
  dimension's rows the same set.
- PII: both keys and `bucket` `true`, `subject` `false`, copying the tags the
  bucket columns carry today. Compliance confirms.
- Tests: `unique` on the PK at `error`; the bucket unit test from step 4.
- Add it to `cube_semantic_layer.depends_on` in the exposures.

### 7. Cube

- **2 hidden role cubes** over `kipptaf_marts.dim_student_enrollment_buckets`,
  for example `student_enrollment_ela_buckets` and
  `student_enrollment_math_buckets`, each a fresh `sql_table` cube
  (`public: false`). `student_school_enrollments` joins each `one_to_one` on
  `student_enrollment_key` plus a readable literal
  (`{CUBE}.subject = 'Reading'`). This follows the role-cube rule in
  `.claude/rules/cube-authoring.md` and needs no join that references a third
  cube.
- **Scores:** `student_assessment_scores.bucket` keeps its name and its
  `CASE {student_assessments.bucket_subject}`, now reading the 2 role cubes.
  `proficiency_rollup` keeps the member. Confirm it still matches with a
  `dry_run` and that it compiles against the branch build.
- **Expectations:** replace the `ela_bucket` include with a `bucket` member on
  the expectations cube built the same way. Restate the view-override
  `ai_context` without `ela_bucket`.
- **Removed:** `ela_bucket` and `math_bucket` on `student_school_enrollments`
  and their includes in `student_attendance_enrollment_daily_view`,
  `student_attendance_enrollment_periods_view`, and
  `student_section_enrollments_view`. Then
  `grep -rn 'ela_bucket\|math_bucket' src/cube/` returns nothing, prose
  included. Update `student_assessments.bucket_subject`'s description, which
  names the dimension columns.
- Run `uv run scripts/sync_cube_descriptions.py --check` and
  `uv run pytest tests/cube/` with `node_modules` installed.

## Verification gates (before the PR leaves draft)

1. **Value parity.** Dev build of the changed models with `--defer`, then
   compare by stint against prod: every rollup column (0 differences), and
   `dim_student_enrollment_buckets` against prod `ela_bucket` / `math_bucket` (0
   differences, null rows matched to absent rows).
2. **Planning.** The dry-run harness, pointed at the dev build, for the Goals
   queries plus the multi-stage measures of the 2 attendance views. Stacked
   copies of at least 14 plan. Cube's compiled SQL for a plain scores query by
   `bucket` and `is_iep`, and for the `proficiency_rollup` build, plans.
3. **Cube.** Local compile of a scores query by `bucket`, an expectations query
   by `bucket`, and `proficiency_rollup` still matching a bucket query.
4. dbt unit tests for every changed model directory, and the layer check.

## Constraints

- **A5.** Every pick moves into the union model, with a fresh `standard_exempt`
  hash. The rollup keeps none of its own.
- **A4.** The union model is the only model at its grain; the retired
  `int_students__bucket_status` leaves no sibling.
- **Hash discipline.** No existing surrogate key changes. The new mart's PK is a
  structural add.
- **Breaking-change rule.** Every consumer of a removed column ships in this PR:
  Cube, contracts, and any `select *` consumer.
- **CI fan-out.** These models sit under most student marts, so dbt Cloud CI's
  `state:modified+` rebuilds a large graph. Expect unrelated warn tests.

## Decisions that are not Charlie's

- **PII tags** on the new mart and union model columns copy existing tags.
  Compliance confirms.
- No business rule changes, so no domain-owner call is expected. If parity finds
  a difference, it goes to the bucket or status rule's owner before merge.

## Left to the builder

- Final model and cube names, within A3 and the Cube naming rule.
- The union model's typed column list, and whether the meal October 15 rank uses
  clipped or unclipped dates. It must match today's result, and the parity gate
  checks it.
- The open-start date for Miami spans.

## Revision 2026-12-15: buckets move to the subject status fact

Charlie changed the design after PR review. It replaces Design sections 3
(bucket branch), 6 and 7.

- `bucket` is a column on `fct_student_subject_status_annual` at student x year
  x discipline grain. It is the year's latest assignment
  (`int_students__bucket_assignments.rn_assignment_year_desc = 1`), Bucket 4
  when there is none, and null before 2025-26. That fact is already the DDI
  Suite's per-subject status, and Cube already joins it through its ELA and math
  role cubes, so `dim_student_enrollment_buckets` and its 2 bucket role cubes
  are not built.
- `int_students__enrollment_status_union` binds ELL, IEP and meal only. It has
  no `subject` or `bucket` column.
- Against prod's stint buckets, 13 of 46,124 stint-subjects since 2025-26
  change. Each goes from Bucket 4 to the student's assignment that year, where
  the assignment does not overlap that stint's dates.
- `int_students__student_core_fields` is deleted. Its only readers, the Miami
  legs of the ELL and IEP status models, read `int_focus__students` directly.
