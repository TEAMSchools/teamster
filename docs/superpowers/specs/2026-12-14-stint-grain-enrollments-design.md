# Stint-grain enrollments: fix `pct_students_at_level` without a table

Refs #6723. Supersedes the table approach in PR #6725 (closed).

## Intent

The Cube measure `student_assessment_scores_view.pct_students_at_level` fails on
every production query with BigQuery's "query is too complex" error. Fix it at
the cause, so it stays fixed without a table and without a refresh lag.

The cause is structural. The marts that every student query joins are views
built on `int_students__student_enrollments`, a wide roster. The status dims
each re-read that roster to bind their spans to stints, and
`dim_student_enrollment_status` reads 5 of them, several twice. A multi-stage
measure plans its base query 6 times, and the roster ends up expanded 72 times.

The end state also settles a data-model question raised in review:
`dim_student_enrollment_status` is a 1:1 split of the stint dim, and its
per-attribute rollup is a reshape that belongs in an intermediate.

## Evidence (2026-12-14, prod manifest and free dry runs)

- Cube emits 4 CTEs for the measure. `cte_3` reads `cte_0` twice and `cte_2`
  twice, and `cte_2` reads `cte_0` and `cte_1`, so BigQuery plans the base query
  6 times.
- Table reads per copy of the base query, counting `ref()` multiplicity through
  views (a proxy for planning cost): `dim_student_enrollment_status` 590,
  `dim_student_enrollments` 58, `dim_student_section_enrollments` 56, the
  rest 6. The roster (54 reads) appears 12 times per copy.
- Dry runs of Cube's SQL shape:
  - Current: fails.
  - Status dim with each source read once (4 status dims + 1 roster read):
    fails. Deduplicating refs inside the dim is not enough.
  - Status join replaced by 1 roster read for `is_out_of_district`: plans.
  - No status join: plans.
- What defines a stint inside the roster costs about 13 reads: the 3 district
  PowerSchool enrollment sources (3), the Focus roster (2),
  `int_students__calendar_week` (1, Focus year end) and
  `int_students__calendar_day` (7, the in-session clamp behind
  `has_enrolled_day`). The other ~40 reads are enrichment: the address pick
  through `int_students__students` (13), Focus year grain and student
  attributes, advisory, and 13 joins in the final select.
- Estimated end state per copy: about 130 reads, near the "no status join"
  variant that plans. This is an estimate; PR 2 must confirm it with a dry run
  against a dev build.

## Goals

- `pct_students_at_level` returns rows for the default query and for queries
  sliced by any stint-grain status field (IEP, ELL, meal, bucket, 504,
  homeroom).
- Every stint-grain attribute has one home: `dim_student_enrollments`.
- Every mart in the student lineage stays a view.
- Cube's public member names do not change.

## Non-goals

- Migrating the ~40 other readers of `int_students__student_enrollments`
  (assessment `int_`s, attendance, `int_extracts__`, `rpt_gsheets__`). They keep
  reading the wide roster.
- Changing any status rule (IEP latest span, the Oct 15 meal rule, bucket latest
  span with Bucket 4 default, ELL, false normalization). The rollup moves
  layers; its behavior does not change.
- Changing materialization of any model.

## Anti-goals

- A fix that makes every student query pay the status cost. Merging the status
  columns into `dim_student_enrollments` before the status dims are cheap would
  do this.
- A change to a reported count without the domain owner's sign-off.

## Approaches considered

1. **Build `dim_student_enrollment_status` as a table** (PR #6725). Smallest
   diff and fixes every slice. Rejected: it adds a refresh lag, and 2 Tableau
   enrollment models inner-join the dim, so new stints would drop out of their
   counts between runs. It also leaves the cause in place.
2. **Store `is_in_reporting_scope` on the scores fact.** Fixes the default query
   only. Status-sliced queries still fail. Rejected as the main fix.
3. **Narrow stint model plus merge (chosen).** Fixes the cause and the data
   model in one design, with no table. Costs a larger change, so it ships as 2
   PRs, the first of which fixes production on its own.

Charlie chose approach 3 with PR 1 shipping first, as sequential PRs against
`main` (not stacked), so each gets `claude-review` and dbt Cloud CI.

## Design

### PR 1: stint flags onto `dim_student_enrollments`

Fixes the default query.

- Add `is_out_of_district`, `is_504`, `is_sipps`, `is_tutoring` and
  `is_self_contained` to `dim_student_enrollments`, read from
  `int_students__student_enrollments`, which it already reads. Normalize with
  the same `coalesce(..., false)` the status dim applies today, so values do not
  change.
- Remove those 5 columns from `dim_student_enrollment_status`, its SQL, its
  properties file and its unit tests.
- Cube: move the 5 members from the `student_enrollment_status` cube to
  `student_school_enrollments`. Point `is_in_reporting_scope` at
  `{student_school_enrollments.is_out_of_district}`. In each view, move the 5
  names from the `student_enrollment_status` include list to the
  `student_school_enrollments` include list so public names stay the same. Check
  every view's `prefix` setting on both join paths before moving names.
- Tableau: the 3 `rpt_tableau__enrollment_*` models read `is_self_contained`,
  `is_504` and `is_out_of_district` from `dim_student_enrollments` instead.
- Tag each new mart column `contains_pii` (Cube reads this mart), copying the
  status dim's current tags.
- Homeroom stays on the status dim until PR 2.

Done when: a dry run of Cube's SQL for the measure by `mastery_level` plans
against the branch build, and after merge a Cube `load` returns rows.

### PR 2: narrow stint model, rollup intermediate, merge, retire

Fixes status-sliced queries and the data model.

1. **Narrow stint model.** A new domain intermediate at stint grain holding the
   stint keys, dates, window and the stint's own flags, built from the ~13-read
   stint inputs. `int_students__student_enrollments` reads it and adds the
   enrichment, so the two never disagree on which stints exist.
2. **Span intermediates.** Move each status dim's span logic into a domain
   intermediate that reads the narrow model instead of the roster: one per
   status (ELL, IEP, meal, bucket, 504). Each status dim becomes a thin mart
   over its span intermediate, with unchanged columns, keys and values. This
   keeps the rollup within A1 (a domain `int_` may not read marts) and stops the
   status dims depending on each other. `dim_student_section_enrollments`
   switches its `enrollments` input to the narrow model too.
3. **Rollup intermediate.** Move the per-stint collapse out of
   `dim_student_enrollment_status` into a domain reshape intermediate (A3 suffix
   `_rollup`) that reads the span intermediates. Read each span intermediate
   once: one ranked read per status, not one CTE per rule branch.
4. **Cost gate.** Dev-build steps 1–3 with the merged shape of step 5, then
   dry-run Cube's SQL against it for: the default scores query; the scores
   measure sliced by `is_iep`, `meal_eligibility`, `ela_bucket` and homeroom
   name; and the multi-stage measures of the 2 attendance views
   (`student_attendance_enrollment_daily_view`,
   `student_attendance_enrollment_periods_view`). All must plan before steps 5
   and 6 land. **Fallback if any fails:** skip the merge and the retirement.
   `dim_student_enrollment_status` stays a separate mart, rewritten as a thin
   read of the rollup intermediate; homeroom still moves (step 6). The merge
   waits for a later change.
5. **Merge.** `dim_student_enrollments` joins the rollup and carries every
   stint-grain status column.
6. **Homeroom.** Move to the section-enrollment pattern: Cube reads homeroom
   name and section number from `student_homeroom_section`, which
   `student_school_enrollments` already joins on `is_current_homeroom`.
7. **Retire `dim_student_enrollment_status`.** Its data now lives in full on
   `dim_student_enrollments`, so delete the model, its properties, its tests,
   its `cube.yml` exposure entry and its Cube cube, per _Retiring a model_ in
   `.claude/rules/dbt-models.md`.

`is_504` keeps its PR 1 source, the roster's stint flag. The rollup does not
read the 504 span intermediate (built from 504 plans, a different source);
reading it would change 504 counts. (Claude's call: matches today's behavior.)

Done when: dry runs plan for the measure by `mastery_level` and sliced by
`is_iep`, `meal_eligibility`, `ela_bucket` and homeroom name (the homeroom path
adds a second section-enrollment read; Claude's call to gate on it, since
homeroom is in Goals); Cube `load`s return rows after merge; and the 2
`pct_students_at_level__dki_*` comparisons in
`src/cube/validation/ddi_suite.yml` go back to `confirmed: true`.

## Constraints

- **Upstream edits in a marts PR must be additive** (`marts/CLAUDE.md`, _Spec
  authoring context_). PR 2 step 1 refactors `int_students__student_enrollments`
  to read the narrow model, which is not additive. The compelling reason is a
  production bug in a Cube measure with no other fix that avoids a table. If
  review disagrees, split step 1 into its own PR ahead of the marts work.
- **A4, 1 model per grain.** The narrow model and the roster share stint grain.
  Resolution: the narrow model is the canonical stint-grain model; the roster
  becomes its enrichment. Charlie decides as data model owner.
- **A1.** A domain intermediate may not read marts, so the rollup reads the span
  intermediates of step 2, never the status dims. Charlie chose this over an A1
  baseline entry or a collapse inside `dim_student_enrollments`.
- **Merged-dim cost.** After the merge, every query joining
  `dim_student_enrollments` pays the status cost, including the attendance
  views, the latest-enrollment cubes and the `students` cube. The step 4 gate
  exists for this; whether BigQuery prunes unused LEFT JOINs to views is
  unverified, so the gate does not rely on it.
- **A5.** The rollup's row picks move from a mart to an intermediate, where they
  are allowed as grain projections. They need a `standard_exempt` entry with the
  pinned hash the layer check prints.
- **Hash discipline.** No surrogate key changes. `student_enrollment_key` keeps
  its inputs everywhere.
- **Retiring a model** leaves the prod relation in place; no `drop`.
- **Breaking-change rule.** Every consumer of a moved or removed column ships in
  the same PR (Cube, Tableau, any `select *` contract).

## Decisions that are not Charlie's

- **Homeroom pick rule (domain owner).** Today Miami homeroom comes from
  `int_focus__advisory`, which picks the highest `course_period_id` per student,
  year and school. `is_current_homeroom` picks per stint, active section first,
  then latest end and entry dates. PowerSchool's advisory pick matches
  `is_current_homeroom` in practice. For Miami students with 2 homerooms, the
  shown homeroom may change. The domain owner confirms before PR 2 merges.
- **PII tags (Compliance).** New and moved columns copy their current tags. Any
  new column on the narrow model or rollup needs a tag Compliance confirms.

## Known gaps for the builder

- **Focus section number.** `dim_course_sections.identifier` is null for Focus
  rows; the Focus label is `cc_section_number` in
  `int_students__course_enrollments`. PR 2 must fill it for Focus, or Miami
  homeroom name and section number go blank.
- **Homeroom name derivation.** Today's label is the non-digit part of the
  section number, falling back to the teacher's name (PowerSchool), or the Focus
  short name, falling back to the teacher's name. PR 2 must reproduce it from
  section-enrollment data. Where it lives (a section-dim column or a Cube
  member) is the builder's call, following natural grain.
- **Columns the status dims need from the narrow model:** `student_number`,
  `_dbt_source_project`, `_dbt_source_relation`, `academic_year`, `entrydate`,
  `last_enrolled_date`, and `students_dcid` (ELL). The Miami meal leg reads
  `lunch_status` from the roster: either carry it on the narrow model or read it
  from its source.
- **Columns `dim_student_enrollments` needs** include roster-computed fields
  (`is_retained_year`, `year_in_network`, `cohort_primary`, the `rn_*` ranks,
  `districtcoderesident_stint`). Keep reading those from the roster unless they
  are stint inputs; the cost target is the status path, not this dim's own read.
- **Graduate placeholders** (NJ `grade_level = 99`) stay in the narrow model and
  in `dim_student_enrollments`; the status dims keep their
  `entrydate is not null` filter.

## Left to the builder

- Model names for the narrow stint model and the rollup.
- Test choice per `.claude/rules/dbt-yaml.md`: grain uniqueness on each new
  model; the status dim's unit tests move with the rollup.
- How to verify value parity for moved columns (a dev build compared against
  prod, by key).
