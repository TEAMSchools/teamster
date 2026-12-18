# Model architecture

How the internal and aimline chains are built and kept apart, and the join and
grain hazards that have bitten.

## What's in here

- Benchmark is not per data model -- it must be single-sourced
- The participation roster spans three expectation models
- The two chains share no model -- split at the source, not behind a flag
- Do not hoist a downstream filter into the shared gate
- The Benchmark half moved to
  `int_assessments__dibels_benchmark_student_summary`
- `region` on the PM model must be the city form
- `UNION ALL` binds by position, and a same-typed misplacement is silent
- `all_assessments` carries scored rows only -- do not LEFT join the scores
- A dedup step belongs to exactly one grain
- Miami needs focus_student_number on the aimline PM model too -- FIXED (model
  since merged)
- Slice on `expected_*`, never on a scores-side column
- The ELA schedule join: crosswalk, not title search; Miami's two sources
- A code's standards are sat together, and a warn test guards the rollup
- The PM branches each read one intermediate
- Filtering PM rows: `assessment_type` and `model_type` say the same thing
- The OR criteria is spelled NULL, and it is live on history
- PM rows are 1 per probe -- every PM reader applies its method's gate
- The Benchmark branch reads one intermediate
- One section rule: the resolver's
- A region goal is not a sum of school goals
- PM rows in the marts: 4 key inputs to keep in step
- The roster and the Benchmark intermediate read enrollment live, the dashboard
  spine reads it nightly
- TODO -- shared active/current schools model needs more eyes

## Benchmark is not per data model -- it must be single-sourced

`data_model` distinguishes the two **PM** methods. Benchmark has no such split:
it tests every student against one set of expectations, so its rows carry
`data_model = 'Benchmark'` and are emitted from **one** branch only.

**Benchmark will never be by levels.** That is a standing rule from academics,
not a description of today's data -- Benchmark has no Below / Well Below cohort
because it is what assigns students to those cohorts in the first place. So the
by-levels range holds PM rows only, and Benchmark belongs in the 16-column
source. Do not add Benchmark rows to the by-levels tab, and do not "restore"
them if a future paste drops them.

The `if(assessment_type = 'Benchmark', 'Benchmark', <branch>)` sits on BOTH
branches even though the aimline side can no longer fire it. That is the
invariant expressed as code: if Benchmark ever does reappear in by-levels, the
two rows collide on the grain and the uniqueness test fails, rather than
silently doubling. Filtering Benchmark out of the aimline branch instead would
drop it quietly, which is worse.

Getting this wrong is silent. When the stack first landed, Benchmark rows were
emitted from both branches at identical counts (576 and 576 for AY2026), and
three things broke without any test or contract failing:

- `int_assessments__benchmark_expected_tests` inner-joins the gate on
  `assessment_type = 'Benchmark'` with **no `data_model` predicate**, so every
  Benchmark row doubled.
- `int_students__dibels_participation_roster` computed
  `count(*) over (partition by academic_year, region, grade, admin_season, round_number)`
  as `expected_row_count`, counting both branches. Measured: prod runs 4-8
  expected rows per group, the stacked version 8-16. That halves every
  benchmark-completion percentage.
- The grain test on the intermediate still passed, because `data_model` is part
  of its key. A duplicate across branches is a legitimate row by that
  definition.

**The two branches' Benchmark rows are not interchangeable.** They agree on
dates, criteria, rounds, credit type and subjects, and differ on exactly one
column: `month_round`, on ~96 rows a year. The by-levels range carries the
corrected values and V1 carries the stale network-wide labels, because the
`month_round` fix was only ever run against the new tab. Miami AY2026 is the
clearest case -- BOY starts 2026-09-08, and V1 says `August` while by-levels
says `September`; EOY starts 2027-04-26, V1 says `May`, by-levels says `April`.

So either source Benchmark from the by-levels branch, or fix V1's `month_round`
first. Fixing V1 is preferable -- then the branches agree and the constraint
disappears -- but note that neither one-shot fix would have targeted it: the
Benchmark `month_round` fix indexed a 17-column layout, the derived-column
backfill indexed 18, and V1 is 16. The rule is small enough to re-derive:
`month_round` is the month of that Benchmark round's `Start Date` in
`reporting__terms`, keyed on `(academic_year, region, admin_season)`.

## The participation roster spans three expectation models

`int_students__dibels_participation_roster` answers "was this student expected
to test, and did they" -- and that question now has three different shapes. Its
`expected_row_count` partition has to match the model, or students get penalised
for rounds they were never in.

| Model       | Expected-count grain                                                                                                                             |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| Benchmark   | region / grade / season. Steady year over year.                                                                                                  |
| Internal PM | region / grade / season / round. Below and Well Below are tracked **together** -- they are expected to test the same measures in the same round. |
| Aimline PM  | region / grade / season / round / **`measure_standard_level`**.                                                                                  |

The aimline row is the one that changes behaviour, in principle: its expected
set is per cohort, so if a round tests Well Below only, a Below student was
never expected to test and counting them against a cohort-blind expected set
marks them non-participating for a round they were correctly absent from. The
cohort has to be in the partition **and** matched to the student's own level.

**In today's data it changes nothing, and you should say so rather than quote a
figure.** Measured on the live by-levels sheet: 790 AY2025
`(region, grade, season, round, measure)` combinations, every one present for
both cohorts -- zero cohort-only rows in either direction. The sheet was built
by duplicating the 16-column PM rows per cohort, so it is symmetric by
construction. Build the cohort into the grain anyway, so a future split needs no
restructuring, but do not claim an asymmetry exists. If a prior version of this
skill or a model description cites a Well-Below-only row count, it was not
measured -- re-derive it before repeating it.

Worth raising with academics: the by-levels sheet as it stands does not express
the differentiated testing the aimline model was built to support.

## The two chains share no model -- split at the source, not behind a flag

| Chain                | Range                          | Gate                                                        | PM expectations                             |
| -------------------- | ------------------------------ | ----------------------------------------------------------- | ------------------------------------------- |
| Internal + Benchmark | 16-column Expected Assessments | `int_google_sheets__dibels_expected_assessments`            | `int_google_sheets__dibels_pm_expectations` |
| Aimline              | 18-column by-levels            | `int_google_sheets__dibels__expected_assessments_by_levels` | none — the gate is the whole chain          |

**Do not reach for a discriminator here.** It was tried: one gate unioning both
ranges, tagged `data_model` (`internal` / `aimline` / `Benchmark`), in the grain
and in the `min_pm_round` / `max_pm_round` partition. It was abandoned, and the
reasons generalize:

- The flag carried the exact hazard it was supposed to manage. Every consumer
  inner-joins the gate as a membership test, so one that forgot to filter
  `data_model` matched every score twice. Measured on
  `rpt_gsheets__dibels_pm_goal_setting`: 1,650 rows against a real grain of 550.
- It changed the internal gate's column set for no benefit to the internal
  chain, which is the one with a prod contract and live consumers.
- Benchmark had to be assigned to a branch anyway, and emitting it from both
  doubled every dashboard Benchmark row and inflated participation expected
  counts from 4-8 to 8-16. CI caught none of it.

Splitting at the source removes the column and the hazard together, leaves the
internal gate byte-identical to what its consumers expected, and made
`rpt_gsheets__dibels_pm_goal_setting` a no-change model. The user's framing was
_"i legit think we should just split things between internal and aimline"_ --
and that applies to the gate, not only to the PM expectations below it.

The aimline gate differs from the internal one in two ways beyond the source:
`measure_standard_level` is in the grain **and** in the min/max round partition
(a shared partition would give both cohorts the wider range once a round is
expected of only one), and its terms unnest is a `cross join` rather than a
`left join`, because every row in that source is a PM round and every PM terms
row carries a band -- there is no null-band Benchmark row to preserve.

Both gates open with a `terms` CTE that explodes `reporting__terms` on
`grade_band` into one row per grade level, so a grade joins its own band's
window. On the internal gate a Benchmark row has no band, so its `grade_level`
is null and the join lets any grade match -- the grade is inherited from the
expected-assessments side. Before this, the join had no grade predicate at all,
which fanned AY2025 PM out 3x (2,370 rows against 790 real ones) and let a grade
pick up a band's dates that did not include it.

## Do not hoist a downstream filter into the shared gate

Tempting and wrong: `assessment_include is null` is repeated across consumers
(`int_students__dibels_participation_roster`, the method gates in every PM
reader, both branches of `int_assessments__dibels_benchmark_student_summary`,
the dashboard's BM branch, and both method branches of
`int_assessments__dibels_pm_expected`), so putting it once in
`int_google_sheets__dibels_expected_assessments` looks like a cleanup. Two
things break.

1. **`min_pm_round` / `max_pm_round` change silently.** `WHERE` is evaluated
   before window functions, so filtering in the same `SELECT` that computes them
   makes the season's first and last round exclude cancelled rounds. Measured on
   AY2025: 675 rows shifted on `min_pm_round`, 1,386 on `max_pm_round`. Whether
   a cancelled round should still bound the season is a real question for
   academics -- it is not a question to answer as a side effect of deduplicating
   a filter.
2. **`pm_days` changes too.** `int_google_sheets__dibels_pm_expectations`
   projects `assessment_include` since 2026-12-11, and the Internal branch of
   `int_assessments__dibels_pm_expected` filters on it, so cancelled rounds are
   already off the dashboard. Its `pm_days` still counts their school days.
   Filtering in the gate would drop those days from goal setting, which is the
   same academics question as point 1.

The gate's own properties yml already documents the contract -- _"Rows are
switched off with `assessment_include` rather than filtered in SQL... downstream
models express that as `assessment_include is null`"_ -- so a filter in the gate
SQL contradicts the model's own description. Leave it to consumers. The aimline
model is a consumer and applies it itself.

## The Benchmark half moved to `int_assessments__dibels_benchmark_student_summary`

`int_assessments__dibels_all_assessments` used to compute benchmark composites,
the aggregated level columns and `overall_probe_eligible` inline, then reuse
them in its PM branch. With two PM methods, both needing the same eligibility,
that had to move upstream. The new model holds the whole Benchmark half;
`all_assessments` selects from it and pads the PM-only columns with typed nulls
(`probe_number`, `total_number_of_probes`, `score_change`, `aimline_status`,
`aimline_season_student_goal`, `aimline_value_by_date`,
`met_measure_standard_goal`).

Its SY24 grades 7-8 rows come from Amplify DDS, not mClass: the model unions the
frozen table `kipptaf_amplify.int_amplify__dibels_data_farming_unpivot` through
`source()`. The models that built that table
(`int_amplify__dds__data_farming_unpivot`,
`stg_google_sheets__dibels_df_student_xwalk`) are disabled, so the frozen table
is the only copy. Do not drop it or re-enable its builders.

Three things about it are load-bearing:

- **`rn_pm_eligibility` is how the PM branches get one row per administration.**
  The model's own grain is one row per measure, so a PM round joined to it
  without this filter fans out by the measure count (measured 9x and 7.6x on the
  two methods before the fix). The PM half of
  `int_assessments__dibels_all_assessments` filters `rn_pm_eligibility = 1` in
  its join to this model.
- **`rn_measure_year` is how a reader gets one row per student, year and
  measure.** The participation roster takes the year-level composite and
  probe-eligible columns from the Composite row with `rn_measure_year = 1`.
  `rn_pm_eligibility` is per period and still returns up to 3 rows a year. Do
  not swap the rank for a `distinct` (S12). Two windows can share a
  `client_date` or both lack one, so the tie-break is `round_number` (BOY 1, MOY
  2, EOY 3). Never sort `period` as text: it puts MOY ahead of EOY.
- **One Benchmark sitting per student and window.** Two sittings at different
  grades in one window are an mCLASS data error: a warn test on
  `int_amplify__mclass__benchmark_student_summary` lists them for deletion in
  mCLASS. Until then `rn_sitting` keeps the sitting at the student's SIS grade
  (`int_students__enrollment_stints`, `rn_year = 1`), else the later one. That
  is academics' rule (approved under #6508, built in #6606): the SIS-grade
  sitting wins even with fewer scores, so the student can read Not Tested and
  lose PM rows. Do not change it back to "latest". The SIS join is why this
  model and its readers (`int_assessments__dibels_all_assessments`,
  `int_assessments__dibels_pm_expected`) live in
  `models/assessments/intermediate/`, dataset `kipptaf_assessments`, with
  `rn_sitting` declared an A5 business-rule pick. Its grain test, without
  `assessment_grade_int`, proves the pick held; the unit test
  `__current_grade_sitting_wins` proves which sitting wins.
- **`overall_aimline_composite_level` uses the literal `'No data'`, never
  null.** It inner-joins to `measure_standard_level` on the by-levels gate, and
  null joins to nothing -- which would look identical to "not eligible" but for
  the wrong reason. `'No data'` and `At/Above Benchmark` both match no by-levels
  row, which is correct: neither is aimline-eligible. Do not "simplify" it back
  to null.

The `order by` in `rn_pm_eligibility` prefers the Composite row but does not
require one. `row_number()` always assigns 1 within a partition, so a
student-period with no Composite row still yields exactly one row -- 312 such
student-periods in AY2025, all retained. If someone asks "does a student without
a composite get dropped?", the answer is no, and that is the reason.

## `region` on the PM model must be the city form

`int_people__location_crosswalk` has two region-ish columns and they are not
interchangeable. `location_region` is the long-form legal entity name
(`TEAM Academy Charter School`). Every DIBELS model joins on the city form --
`Newark`, `Camden`, `Miami`, `Paterson` -- derived as:

```sql
initcap(regexp_extract(lc.location_dagster_code_location, r'kipp(\w+)')) as region,
```

Emitting `location_region` from the aimline PM model (since merged into
`int_amplify__mclass__pm_student_summary`) made the expectation-gate join never
match. At the time the PM branches LEFT joined the scores, so it surfaced as
35,546 aimline rows in which every single row was untested, with no error
anywhere. The branches inner-join now, so the same mistake would instead produce
**zero aimline rows** -- louder, but still not an error. Either way, diagnose
this class of bug by adding the join predicates cumulatively and watching where
the row count collapses; a region join that resolves to the wrong name form
fails silently in both shapes.

## `UNION ALL` binds by position, and a same-typed misplacement is silent

Two bugs of this shape in one session on
`int_assessments__dibels_all_assessments`:

- `score_change` (NUMERIC) at position 29 in one branch against `model_type`
  (STRING) in the other. **Failed loudly** -- types disagreed.
- `overall_probe_eligible` at position 32 in the PM branch against position 37
  in the Benchmark branch. Both STRING, so BigQuery accepted it. It surfaced
  only because `model_type` started returning `'Yes'` in query output.

So a clean build is not evidence the branches line up. When editing either
branch of a wide union, diff the two projected column lists by ordinal, not by
eye.

## `all_assessments` carries scored rows only -- do not LEFT join the scores

An intermediate version of both PM branches LEFT joined the score source so that
"expected but not tested" became a row. **That was reverted, deliberately. Do
not reintroduce it.** This model has only ever carried scored rows, and Not
Tested is the participation roster's job.

The roster already answers it without help: it reads the gate directly, counts
the measures expected for a (year, region, grade, season, round) as
`expected_row_count`, and compares that to `actual_row_count`: from this model
on Benchmark rows, and counted from each method's gated probes on PM rows. The
dashboard's PM branch does the same at measure granularity -- it drives off the
gate's `expected_measure_standard` and LEFT joins this model, so an unscored
measure still gets a named row there. Two places already manufacture the
absence; a third only lets them disagree.

Two things the LEFT-join version taught, both still worth knowing:

- **Untested rows carried no measure identity.** `measure_standard`,
  `measure_name` and `measure_name_code` all come off the score, so on an
  untested row they were null and every such row for a round was byte-identical.
  20,074 AY2025 rows collapsed to about 9,600 distinguishable ones. If anyone
  proposes emitting absences from a model again, the expected value has to come
  with them.
- **A window partition key from a LEFT-joined side is nullable.** `max_score`
  originally partitioned on `surrogate_key` and `measure_standard`, both from
  the score side: every untested row for a round collapsed into one partition
  and `rn_highest = 1` kept 8 rows out of 20,081. Any model that turns absences
  into rows has this hazard -- check every `partition by` against which join
  produced each column.

`max_score` now ranks every probe, unfiltered, into `rn_highest`, partitioned on
`academic_year, student_number, period, assessment_grade_int, round_number, measure_standard`
and ordered by
`measure_standard_score desc, client_date desc, probe_number desc`.
**`academic_year` is load-bearing**: round numbers restart every year, so
without it a student's AY2026 round 1 competes with their AY2025 round 1 for the
same measure and one real score is dropped. `period` and `assessment_grade_int`
keep a PM sitting at another grade in the same round from being dropped.
`probe_number` makes the pick deterministic: it only separates probes that tie
on day and score, which never differ in verdict (measured December 2026). The
readers filter `rn_highest = 1` in their method gates.

## A dedup step belongs to exactly one grain

The highest-value lesson in this whole refactor. It sat in prod for years,
produced no error, and understated real student outcomes.

Prod's `assessments_scores` unioned all three branches -- mCLASS Benchmark, DDS
Benchmark, PM -- into one CTE. A single `max_score` ranked the whole union and
the final `SELECT` split it back apart by `assessment_type`. **One dedup step,
two different kinds of row.**

Its sort key was `measure_standard_level_int desc`, which is correct for
Benchmark (the column holds 1-4; keep the highest level for the slot). The PM
branch writes `null as measure_standard_level_int` -- PM has no level -- so on
every PM row the sort had nothing to sort by and the pick among a student's
probes was whatever BigQuery reached first. `partition by surrogate_key` had the
same defect: it means the benchmark summary's key on one side, the PM model's
key on the other.

**Nobody chose a null sort key for PM.** They chose one for Benchmark, and PM
was in the same CTE. That is the shape to watch for.

It deduped PM at all only by accident:
`int_amplify__mclass__pm_student_summary`'s surrogate key used to omit
`probe_number` and `device_date`, so it collided across a student's probes --
67,984 AY2025 rows against 33,917 distinct keys. **Fixed in #5305**: the key now
covers student, school year, PM period, measure, probe, device date and
assessment grade, and the model carries a severity-error natural-key test. The
diagnostic lesson still stands: `count(distinct surrogate_key) < count(*)` on a
model whose key you have not read is not proof of fan-out -- using it that way
mis-read 1,352 genuine multi-probe rounds as gate duplication during this
session.

Measured on AY2025, every effect in one direction:

| Effect                                             | Rows  |
| -------------------------------------------------- | ----- |
| Round-measure slots holding more than one probe    | 1,352 |
| Reported score lower than the student's best       | 634   |
| `met_measure_standard_goal` flipped not-met to met | 139   |
| `met_admin_benchmark_goal` flipped not-met to met  | 85    |

Average understatement 10.25 points. Every flip went not-met to met: students
were told they missed a goal they had hit, and it propagated through
`met_measure_name_code_goal` to the round-level met/not-met on the dashboard.

**Separately, prod's PM completion gate never fires.** Every PM row in the prod
participation roster is `completed_test_round = false` -- all 39,981 across
`BOY->MOY` and `MOY->EOY`, not one `true`; only Benchmark seasons have true
rows. So prod can never credit an `AND` round whatever the student scored, and
its only 1s come through the null (OR) branch, which skips the gate. The
refactored roster produces 15,078 true Internal PM rows, so the gate fires for
the first time and PM attainment rises against prod. Corrected, not regressed --
say so before anyone compares the two.

**The rule: if a CTE unions grains and then ranks, one side's sort key is
meaningless on the other and nothing fails.** Dedup before the union, or split
the model. Extracting the Benchmark half is what gave PM its own `max_score`,
which is what made a PM-meaningful sort key possible at all.

Corollary for reviewers: when you see `order by <col> desc` in a window over a
UNION, check that `<col>` is populated in every branch. A `null as <col>`
literal in any branch is the tell.

## Miami needs focus_student_number on the aimline PM model too -- FIXED

**This was the unexplained 961-row gap between the two PM methods on AY2025. It
was a bug, not a design difference, and it was total for Miami. Fixed by
applying the macro in `int_amplify__mclass__pm_student_summary_aimline`, since
merged into `int_amplify__mclass__pm_student_summary`, which matches the 2 files
on the raw id and applies the macro once, after the match. The table below is
the before state, kept so the symptom stays recognisable if it regresses.**

| Region   | Internal rows / students | Aimline rows / students |
| -------- | ------------------------ | ----------------------- |
| Camden   | 8,686 / 1,111            | 8,686 / 1,111           |
| Newark   | 23,502 / 2,983           | 23,502 / 2,983          |
| Paterson | 3,358 / 382              | 3,358 / 382             |
| Miami    | 961 / 420                | **0 / 0**               |

Three regions match exactly. Miami loses every row.

**Cause.** `int_amplify__mclass__pm_student_summary` resolves the student id
through the `focus_student_number` macro (`src/dbt/kipptaf/macros/utils.sql`),
which adds 8,400,000,000 to a kippmiami id for `academic_year <= 2025`.
`int_amplify__mclass__pm_student_summary_aimline` does not apply it, so it
passes Amplify's raw 6-digit id straight through. Measured on AY2025: Miami ids
are 10 digits and every one of the 5,503 internal rows starts `8400`, against 6
digits on the aimline side. `int_assessments__dibels_benchmark_student_summary`
keys on the network number, so every Miami PM row fails that join in the aimline
branch.

The tell is that the two sources look identical until you compare id SETS. Both
carry 67,984 AY2025 rows, 7,861 students, 8 measures, and identical per-region
row counts -- Miami 5,503 rows / 978 students on both sides. A full outer join
on `student_primary_id` is what exposes it: 978 Miami students resolve as
"internal only" and the same 978 as "aimline only". Compare sets, not counts.

**The fix, and where it has to go.** `focus_student_number` is applied in the
`enriched` CTE, taking `c.student_primary_id`, `c.academic_year` and
`lc.location_dagster_code_location` -- the crosswalk column directly, not the
`_dbt_source_project` alias derived in the same SELECT, since BigQuery has no
lateral column aliases. It must NOT go in `combined` or earlier: the join in
`combined` matches the two SFTP files on their shared raw id, so offsetting
before that join breaks the merge. `c.* except (student_primary_id)` plus the
re-add keeps the column name.

After the fix all four regions match between methods (Miami 961 rows / 420
students on both), the aimline model still holds 67,984 AY2025 rows with 67,984
distinct surrogate keys, the two files still merge 1:1 (0 rows with no base
side, 2,986 base rows with no aimline goal as before; the model has since become
a LEFT join from the base file), all 5,503 Miami rows carry the offset, and
Benchmark stays byte-identical to prod.

**The macro is year-scoped -- keep the call anyway.** It offsets `year <= 2025`,
so from AY2026 Miami's raw id already IS the network number and the two sides
align without help. AY2026 cannot confirm that yet -- it has zero tested PM rows
in either method, since no PM scores have landed. Re-check once SY26-27 scores
arrive rather than assuming, and do not remove the macro call on the grounds
that the current year does not need it -- it is what makes the historical years
join.

**Do not chase this through the gates or the eligibility rule.** Ruled out by
measurement, in this order: expectations are identical (both methods 55,591
expected measures on AY2025, same 24,594 roster rows); gate coverage at
`(region, grade, admin_season)` is identical, zero rows on either side of a full
outer join; the two eligibility predicates select the same 9,405 benchmark rows,
because `overall_probe_eligible = 'Yes'` and
`overall_aimline_composite_level in ('Below Benchmark', 'Well Below Benchmark')`
are the same condition and the gate's `measure_standard_level` carries exactly
those two values; and the score-side filter
`enrollment_grade = assessment_grade and assessment_grade is not null` passes
67,896 rows / 7,861 students in both sources. Swapping one variable at a time is
what isolated it -- the internal gate and internal eligibility joined to the
AIMLINE source reproduces the aimline numbers exactly (4,476 students, 35,546
slots), which proves the gate is innocent.

## The ELA schedule join: crosswalk, not title search; Miami's two sources

The 2 PM branches take the teacher and section from
`int_students__course_enrollments`, filtered to `core_subject = 'ELA'` and
`rn_core_subject_year = 1`. The Benchmark branch takes the section from
`int_assessments__resolved_section_enrollments` instead, joined on student,
academic year, window, project and `source_type = 'dibels'`, so it matches the
expectation bridges and the scores fact. Do not move it back to the primary ELA
pick: Cube would then count a student under one teacher and the dashboard under
another. The intermediate keeps the primary ELA join only for `is_scheduled`.
`core_subject` comes from the course-subject crosswalk sheet, which also holds
the Florida course codes. Do not replace it with a course-title search: ACCESS
course titles shorten Language Arts to `LA`, so `LIKE '%LANG%'` misses them.
Miami's schedule comes from Focus (Focus staff id) from AY2026 and from the
frozen PowerSchool archive before that, so `teacherid` is not unique across
regions. The `%SC%` section exclusion over-matches on that archive (a homeroom
named after USC reads unscheduled), which is why Miami AY2024 has a lower
`scheduled` rate.

## Slice on `expected_*`, never on a scores-side column

The dashboard has two parallel dimension sets. `expected_*` comes from the
enrollment spine crossed with the expectation gate and is populated on EVERY PM
row; the scores-side columns come through the LEFT join and are null wherever no
probe happened. AY2025, 89,730 PM rows: every scores-side column is null on
exactly the same 18,766 (9,383 per method), every spine column on zero.

Binding a view to the wrong one deletes the untested students from the
denominator. Nothing errors, every percentage still sums to 100, and the rate
goes UP. The symptom is a Not Tested slice disappearing after a field swap.

Three pairs are easy to confuse -- close names, identical values wherever both
exist, only one survives a non-test:

| Safe                         | Drops untested      |
| ---------------------------- | ------------------- |
| `expected_test`              | `period`            |
| `expected_measure_name_code` | `measure_name_code` |
| `expected_grade_level_int`   | `assessment_grade`  |

Also safe: `expected_round_number`, `expected_measure_name`,
`expected_measure_standard`, `expected_month_round`, `expected_start_date` /
`expected_end_date`, `region`, `school`, `student_number`, `grade_level_int`,
`round_test_status`, `measure_test_status`. Also unsafe: `measure_name`,
`measure_standard`, `measure_standard_level`, `client_date`, `start_date`,
`mclass_student_number`.

This is the data model owner's deliberate design -- the spine exists to force
the nulls to show -- so a view reaching for a scores-side dimension is a mistake
to correct, not a style choice.

## A code's standards are sat together, and a warn test guards the rollup

**Do not add an `Incomplete Measure` status.** It was proposed 2026-09-19 and
measured away: within a multi-standard code a student sits every standard or
none, because the pair comes off ONE probe administration (NWF-CLS and NWF-WRC
from a single NWF sitting, ORF and ORF-Accu from one passage). AY2025 partial
groups: 0 on Internal, 0 on Aimline. A dead enum value costs the next reader
more than it saves.

Aimline's partials are a publication gap, not a participation gap -- 1,030
groups where the student sat both and Amplify published one aimline, 868 where
it published neither. `No Aimline Data` already names that. `n_sat` is never 1.

`met_measure_name_code_goal` DEPENDS on the pairing: it rolls up with `avg()`
over the code partition and sees only verdicted rows, so a half-sat group would
report the sat standard's verdict as the whole measure's. Guarded by
`rpt_tableau__dibels_dashboard__measure_code_sat_all_or_none` at
`severity: warn`.

**If the warning fires**, the source has stopped pairing the two standards:
Amplify split a code into separately administered probes, or a code gained a
second standard from a different sitting. The extract keeps building, and the
code-grain numbers start overstating attainment for the affected students. The
test stores its failures, so see which code broke and how far it spread:

```sql
select
    model_type,
    expected_measure_name_code,
    count(*) as partial_groups,
    countif(n_standards_sat = 1) as sat_exactly_one,
from `teamster-332318`.kipptaf_dbt_test__audit.rpt_tableau__dibels_dashboard__measure_code_sat_all_or_none
group by model_type, expected_measure_name_code
order by partial_groups desc
```

Then make a partial group unknown rather than a pass. The internal rollup in the
Internal branch of `int_assessments__dibels_pm_expected` is
`if(avg(met_measure_standard_goal) over (<code partition>) = 1, 1, 0)`, and the
`pm_results` step cannot see a skipped standard: it holds scored rows only.
Bring the expected standard count per code in from
`int_google_sheets__dibels_pm_expectations`, count the verdicted standards over
the same partition, and return null when verdicted is below expected. Do not
invent a third shape: copy the aimline branch's `n_code_unpublished` /
`code_min_met` pattern (`countif` plus `min`), which already keeps an absent
verdict unknown. That fix is also the point at which `Incomplete Measure` stops
being dead and becomes the right status value to add, because the aimline null
would then mean either No Aimline Data or a participation gap.

## The PM branch reads one intermediate

The dashboard model's PM rows, both methods, read
`int_assessments__dibels_pm_expected`, one row per expected measure per method
(`model_type` is in the grain). Change PM row logic there, not in the dashboard
model, which only adds student attributes and the section's teacher. The
dashboard model holds no gate join and no stint pick of its own.

Before it merged on 2026-12-07 (PR #6531), the 2 methods were separate models,
`int_assessments__dibels_aimline_expected_tests` and
`int_assessments__dibels_internal_expected_tests`. Neither reached prod.

The methods share the enrollment filter, the stint pick, the score and status
columns and the roster join. Only who and what is expected differs, and each
method keeps that in its own union branch (`probes`, `scaffold`, `goal_rows`).
The internal method's PM goals and probe-eligibility joins run **after** the
stint pick, because they read the picked stint's grade; moving them into the
scaffold could pick a different stint.

Things to keep when editing it:

- It reads enrollment live from `int_students__enrollment_stints`, as the roster
  and the Benchmark intermediate do. Do not move it onto the spine.
- A stint overlaps a window through `last_enrolled_date`, the last day the
  student was enrolled. A student whose last enrolled day is the day before a
  window opens is not expected in it. Do not widen the overlap by a day to bring
  such a row back; the Benchmark intermediate uses the same rule.
- Neither has a row pick of its own. One PM score per student, round and measure
  reaches each, because the method gate keeps `rn_highest = 1` and
  `int_assessments__dibels_benchmark_student_summary` keeps one Benchmark
  sitting per window. If its uniqueness test fails, find the upstream fan-out;
  do not add a rank here.
- The section is the resolver's, per student and PM round (next section). The
  intermediate keeps the primary ELA join only for `is_scheduled`.
- After a change, prove the dashboard did not move: build it in dev and compare
  the row fingerprint with prod, one query per build (last section's method).

## Filtering PM rows: `assessment_type` and `model_type` say the same thing

On `rpt_tableau__dibels_dashboard`, `assessment_type = 'PM'` is exactly
`model_type in ('Internal', 'Aimline')` -- AY2025 gives PM/Aimline 44,865,
PM/Internal 44,865, Benchmark/BM 111,892, with no row crossing. Neither filter
narrows the other, so adding both proves nothing. Use `model_type`: it is the
column that separates the two PM methods, which is the filter a view actually
needs.

## The OR criteria is spelled NULL, and it is live on history

**Do not read the `else max()` branch as dead legacy.** `pm_goal_criteria` never
holds the string `'OR'` in any year. The OR behaviour is what **null** means,
and the `case pm_goal_criteria when 'AND' then min() else max() end` sends null
down the `max()` path.

The history, from `stg_google_sheets__dibels_expected_assessments` PM rows:

| Year | `AND`   | null  | Live rows                                          |
| ---- | ------- | ----- | -------------------------------------------------- |
| 2024 | 20      | 142   | **0** -- all switched off via `assessment_include` |
| 2025 | 254     | 536   | 222 AND, 367 null                                  |
| 2026 | **883** | **0** | 883 -- first fully-AND year                        |

So on AY2025 the OR path is live on 367 rows, more than half. SY26-27 is a clean
cut: every row is `AND`, no nulls at all.

**What the OR meant.** Academics used to let a student pass a round by meeting
one _set_ of measures or a single measure, rather than all of them. The code
expresses that exactly: `max()` runs over `met_measure_name_code_goal`, which is
already the AND-within-a-code (both NWF standards, both ORF standards). So a set
had to be complete, but only one set had to pass. From SY26-27 a student must
meet every measure, which is why every row is now `AND`.

**Consequences for `met_pm_round_overall_criteria`.** Its `case` has an `'AND'`
branch and a null branch, and that is complete -- there is no third value to
handle.

The null branch skips `completed_test_round` for a reason that is logical rather
than stylistic. A round's met/not-met cannot be computed at all for a student
who did not finish it -- **unless the criteria is OR**:

- `AND` needs every measure, so a skipped measure leaves the result
  **indeterminate**. There is no way to know whether the student would have met
  it, so the round cannot be credited.
- Null (OR) needs any measure, so one passing measure settles the round. What
  was skipped cannot change the answer.

Measured on AY2025, among students whose round criteria passed but who did not
complete the round: **374 `AND` rows score 0, and 222 null rows score 1.** Do
not "simplify" the gate away -- it is load-bearing under `AND`.

Worth carrying into any reporting conversation: those 374 are not failures, they
are **unmeasurable**. `met_pm_round_overall_criteria` cannot say so -- 0 means
both "did not meet" and "could not be evaluated" -- so `pm_round_status` sits
beside it and labels them `Round Incomplete`. With `AND` network-wide from
SY26-27 that population only grows, which is why T&L's categories keep _Not
Tested_ separate from _Below_ rather than folding it in.

An earlier version of this section called the missing `'OR'` branch an inert
gap, on the evidence that zero AY2025 rows carry `'OR'`. That was literally true
and thoroughly misleading -- the OR behaviour is live, under a different
spelling.

## PM rows are 1 per probe -- every PM reader applies its method's gate

**The highest-value thing to check when touching anything downstream of
`int_assessments__dibels_all_assessments`.** Since December 2026 (#6611) its PM
rows belong to no method: 1 row per published probe, `model_type = 'PM'`, with
the round the probe fell in (null outside every window), both methods'
eligibility columns and an unfiltered `rn_highest`. A PM count without a gate
counts every probe -- the extra probes in a round, probes outside any round,
probes no method expected, students neither method covers. Nothing fails.

The 2 gates, copied into every PM reader:

- Internal: `is_internal_gate_probe` (`rn_highest = 1` and
  `overall_probe_eligible = 'Yes'`, named once on
  `int_assessments__dibels_all_assessments`), inner join to
  `int_google_sheets__dibels_expected_assessments` (`assessment_include` and
  `pm_goal_include` null) on year, region, grade, season, round and measure.
- Aimline: `rn_highest = 1`, inner join to
  `int_google_sheets__dibels__expected_assessments_by_levels` (same include
  filters) on year, region, grade, season, round, measure and
  `measure_standard_level = overall_aimline_composite_level`.

The readers: `int_assessments__dibels_pm_expected` (both methods) and
`int_students__dibels_participation_roster` (which counts each method's gated
probes per round). Each gates in a CTE of its own (`internal_probes`,
`aimline_probes`, `gated_probes`; the expected model's `probes` reads the first
two), joined to the sheet at the **probe's** region and grade. Do not fold the
gate into the PM expected model's left joins: those key on the enrolled
student's grade and cohort, and a gate there drops or keeps different rows than
today's counts rest on. The gate reads the probe row's own eligibility columns,
never the roster's `eligibility_key`, for the same reason.

`int_assessments__benchmark_scores` reads PM probes too (its `dibels_pm_probes`
CTE), for the scores fact's `standard` rows, with a different gate:
`rn_highest = 1`, a round, and `overall_aimline_composite_level is not null`. It
takes no method gate, because each method's verdict comes from a left join to
`int_assessments__dibels_pm_expected`, which is null where the method does not
expect the probe. The composite-level filter is what keeps a student's 2
same-day probes at 2 grades from becoming 2 rows for 1 sitting; dropping it
fails the fact's `unique` key test. It also drops probes neither method counts.

Why not 1 row per method, as before: both methods judge the same probes, and a
row per method meant every consumer had to filter `model_type` or count twice.
That bug shipped 3 times on the aimline branch, all silent:

| Consumer                                  | What it had               | Effect                                                            |
| ----------------------------------------- | ------------------------- | ----------------------------------------------------------------- |
| `rpt_tableau__dibels_dashboard` PM        | nothing                   | **4x** -- 2x on the score join, 2x on roster                      |
| `int_assessments__dibels_pm_met_criteria` | nothing                   | 72,970 rows from 17,004 distinct score keys                       |
| `rpt_gsheets__dibels_pm_goal_setting`     | `period in ('BOY','MOY')` | one coincidence from averaging PM into a benchmark starting score |

(`int_assessments__dibels_pm_met_criteria` and its `_aimline` sibling are
disabled. Their logic is now the 2 branches of the `pm_results` step in
`int_assessments__dibels_pm_expected`.)

**Every Benchmark consumer is safe for a reason it does not always state.** Each
is one refactor from breaking:

| How it survives                                                  | Which                                                                                                                                                                                                                                                                                 |
| ---------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Filters `assessment_type` explicitly                             | `rpt_gsheets__dibels_bm_goals_calculations`, `dim_assessments`, `dim_assessment_administrations`, `fct_assessment_scores_enrollment_scoped`, `int_assessments__score_anchors`, `rpt_gsheets__assessment_roster`, `int_reporting__promotional_status`, `rpt_deanslist__reading_levels` |
| Filters `measure_standard = 'Composite'`, which PM never carries | `int_extracts__student_enrollments_subjects`, `rpt_tableau__mtss_rti`, `rpt_gsheets__mtss_rti`, `rpt_gsheets__kippmiami_payout_roster`                                                                                                                                                |
| Benchmark seasons never equal PM seasons (`BOY` vs `BOY->MOY`)   | the dashboard's own BM branch, and its composite read                                                                                                                                                                                                                                 |

"Correct because a composite filter happens to exclude PM" is not a design, and
the fix when you touch one is to state the scope, not to rely on the coincidence
holding.

**How to audit it in one command** (a PM reader shows `rn_highest`):

```bash
cd src/dbt/kipptaf
for f in $(grep -rl int_assessments__dibels_all_assessments models --include=*.sql \
           | grep -v 'int_assessments__dibels_all_assessments.sql'); do
  printf '%-3s %-3s  %s\n' "$(grep -c assessment_type "$f")" \
    "$(grep -c rn_highest "$f")" "${f#models/}"
done | sort -k2 -n
```

A reader with neither is not automatically a bug -- check what else scopes it --
but it is always worth reading.

**A round's criteria must agree across its measure rows.** Both methods judge a
round with the `pm_goal_criteria` on each measure's sheet row (AND, or null for
OR). When the rows of one round disagree, `int_assessments__dibels_pm_expected`
sets `met_pm_round_criteria` to null for the whole round, under that method, so
the round reads not met everywhere instead of met on some rows. The singular
tests `stg_google_sheets__dibels_pm_goals__round_criteria_disagree` and
`stg_google_sheets__dibels__expected_assessments_by_levels__round_criteria_disagree`
warn with the rounds to fix on the sheet. Do not resolve the clash in the model
(for example "AND wins"): which criteria applies is T&L's call.

## The Benchmark branch reads one intermediate

The dashboard model's Benchmark rows read
`int_assessments__benchmark_expected_tests`. Change Benchmark row logic there,
not in the dashboard model, which only adds student attributes, the BM Goals
columns and the resolved section's teacher.

Two things to keep when editing the intermediate:

- It reads enrollment live from `int_students__enrollment_stints`, as the roster
  does. Do not move either back onto the spine (next section).
- Its score join has no grade predicate. A student who sat only at another grade
  keeps that score and reads Tested, as the dashboard shows.

## Level change between Benchmark windows is computed once, in `all_assessments`

`int_assessments__dibels_all_assessments` computes the 2 level-change columns in
its `benchmark_latest` CTE. `int_assessments__benchmark_scores` renames them to
`proficiency_level_change_since_*`, and the scores fact passes them through. A
Cube member or `rpt_` that needs window-to-window growth reads those columns. Do
not rebuild it from `boy_composite` / `moy_composite` / `eoy_composite`.

- The level number is `measure_standard_level_int` (1 Well Below to 4 Above).
  `performance_band_label_number` is Illuminate and Focus only. Do not widen it.
- A window already has 1 Benchmark sitting: `rn_sitting` in
  `int_assessments__dibels_benchmark_student_summary` picks it. `rn_highest` is
  PM-only and null on Benchmark rows, so do not use it here.
- A missing window gives null. It never falls back to an earlier window.
- The comparison ignores `_dbt_source_project`, so a student who changed region
  between windows still gets a change. The summary's grain test (1 sitting per
  student, year, window and measure, across regions) keeps that safe.

## One section rule: the resolver's

The dashboard's teacher, both expectation bridges and the enrollment-scoped
scores fact all take the section from
`int_assessments__resolved_section_enrollments`. Do not give the dashboard its
own section join back: a second rule makes the dashboard and Cube name different
teachers for the same student. A change to which section a DIBELS window reports
under goes in the resolver, and it moves all of them together.

PM rows use it too, since 2026-12-07 (Charlie's call as data model owner).
`int_assessments__score_anchors` has a `dibels_pm` source type: one anchor per
student and PM round from `int_assessments__dibels_pm_expected`, across both
methods, on the round's latest probe date, else the round's last day. Its
`administration_period` is the round label (`BOY->MOY: R3`), and the dashboard
joins it on `expected_round_label`. Since 2026-12-11 the expectations union
reads `dibels_pm` rows too, with an inner join: a PM round with no section is
dropped, not sent to the student-scoped bridge (the data model owner's call).
Every mart join on the resolver names its own source type. Before the move, PM
rows took the student's primary ELA section at the stint's school.

A Benchmark student the resolver gives no section goes on the student-scoped
bridge. Its score is in no scores fact yet (_Known issues_ in the reference
doc), so a mart count reads that student Not Tested.

The resolver sees only sections that `base_powerschool__course_enrollments`
keeps. PowerSchool marks every section a student leaves as dropped, final
sections at withdrawal and year end included, and that package model decides
which dropped sections still count. When many students with a DIBELS score land
on the student-scoped bridge, check that rule before the resolver.

The resolver names its section `section_enrollment_id` and
`section_enrollment_source_project`, not `cc_dcid`, because Miami's sections
come from Focus. Join them to `int_assessments__course_enrollments.cc_dcid`.

The bridges read `int_assessments__benchmark_expected_tests` at 1 row per
student and window through `rn_student_window = 1`. Do not swap the rank for a
`distinct` (S12).

## A region goal is not a sum of school goals

`dim_assessment_goals` keeps the BM Goals sheet's region count in its own
columns (`region_students_needed_count*`), repeated on every school row in the
region; take the max per region, grade and window, never the sum. Never add
school counts to get a region goal, and never "fix" a region count that differs
from the sum of its schools: T&L sets the region goal on its own.

The sheet repeats the region count on every school row. When those rows
disagree, `int_google_sheets__dibels_bm_goals_region_rollup` nulls that count on
purpose, so the region goal drops out, and the warn test
`stg_google_sheets__dibels_bm_goals__region_counts_disagree` names the rows for
T&L to fix. Do not pick one of the values instead.

A goals-sheet school that matches no abbreviation on the locations sheet is
dropped on purpose too, region count included, so a typo cannot open a region
group with no `location_key`. The warn `relationships` test on
`stg_google_sheets__dibels_bm_goals.school` names it.

## PM rows in the marts: 4 key inputs to keep in step

Added 2026-12-11. A PM round is an administration keyed on `'dibels'`,
`'Composite'`, the year, the region's project, the round label and
`test_type = 'Progress Monitoring'`. These literals and the label are hashed in
several models, and nothing but the hash ties them together:

- `test_type` `'Progress Monitoring'` (or `'Benchmark'`):
  `dim_assessment_administrations`, `dim_assessments`, `int_assessments__goals`
  and `int_assessments__expected_tests_union`. Each carries a "keep in step"
  comment.
- The round label: built only by the `dibels_pm_round_label` macro
  (`macros/utils.sql`), which `int_assessments__dibels_pm_expected` and
  `int_assessments__goals` both call. Never inline the `format`.
- `assessment_goal_key` hashes `response_type_code` last, so a PM goal is per
  measure. `dim_assessment_goals` and the union's `goals` CTE call the same
  macro; a goal key mismatch means one of them is passing different inputs.
- Only measures the internal method expects carry a goal key. Do not give
  aimline rows one: their target is per student and belongs on the score row.
- `int_assessments__goals` keeps a PM goal row only for a round the internal
  method expects in `int_assessments__dibels_pm_expected`, because only that
  method sets PM goals. The goals sheet still holds rows for switched-off rounds
  (AY2024 Newark and Camden); without the gate they orphan their administration
  key.

PM goal schools join the locations sheet on `school_short_name = abbreviation`,
as the Benchmark goals do. 3 school numbers repeat on the locations sheet with a
second, unabbreviated row, so a join on `powerschool_school_id` fans out.

`fct_assessment_scores_enrollment_scoped`'s PM branch hashes the same
administration key with `'Progress Monitoring'` literals, and its section comes
from the resolver's `dibels_pm` rows. A change to the round label or the
literals changes the fact, the bridge and the dim together.

In Cube, the participation measures filter `test_type = 'Benchmark'` and the
goals view filters it in its access policy. A new DIBELS measure on those cubes
needs the same filter, or it counts PM rows. The scores view has no such filter:
PM scores sit beside Benchmark scores, the view's `ai_context` tells callers to
filter or group DIBELS by `test_type`, and `proficiency_rollup` carries
`test_type`. That was the data model owner's call on 2026-12-11, not an
oversight.

## The roster and the Benchmark intermediate read enrollment live, the dashboard spine reads it nightly

Models in the family read enrollment from different places:

| Model                                       | Enrollment source                                                     |
| ------------------------------------------- | --------------------------------------------------------------------- |
| `rpt_tableau__dibels_dashboard`             | `int_extracts__student_enrollments_subjects`, a table rebuilt nightly |
| `int_students__dibels_participation_roster` | `int_students__enrollment_stints`, a view, read live                  |
| `int_assessments__benchmark_expected_tests` | `int_students__enrollment_stints`, read at its nightly build          |
| `int_assessments__dibels_pm_expected`       | `int_students__enrollment_stints`, read at its nightly build          |

The spine is built from that same enrollment model through left joins only, with
no filter on enrollment rows. It reads it through
`int_extracts__student_enrollments`, a table rebuilt hourly. So a stint that
differs between them changed after the hourly build that fed the spine's last
rebuild, up to an hour before 01:00. Nothing else can make them differ.

**Do not move the roster or the intermediate back onto the spine.** Both
criteria models read the roster, and the DIBELS marts will read the criteria
models and the intermediate. A mart may not reach an `int_extracts__` model
directly or through an intermediate (A12).

What the gap does on the dashboard, until the spine's next rebuild:

- A student whose stint changed can have rows without a round status and without
  PM verdicts, because both criteria models inner join the roster.
- A student whose stint start date changed, or who newly enrolled, loses their
  Benchmark, Aimline and Internal rows: the dashboard joins each intermediate's
  rows to the spine on `entrydate`. The window columns
  (`measure_standard_round_verdicts`, the round statuses) on that student's
  other rows shift too, because a round left the set they are worked out over.

The teacher lags by a build too. `int_assessments__score_anchors` and the
resolver build at 00:30, 05:30, 10:30, 13:30, 15:30 and 17:30. The 05:30 build
follows the 04:45 expected tables, but the 05:00 dashboard refresh runs before
it, so the morning refresh joins that night's expected rows to anchors built
from the previous day's expected tables. A newly expected student or round has a
null teacher on the dashboard until the next day's refresh; Cube has it from
05:30. Benchmark and PM behave the same way.

When the roster or the intermediate and the dashboard disagree for a handful of
students, treat it as refresh timing until shown otherwise, and check that
before reading any logic. Compare each student's stints (`entrydate`,
`exitdate`, `region`, `grade_level`) between the spine's ELA rows and
`int_students__enrollment_stints`, and compare the 4 eligibility columns between
the spine and `int_assessments__dibels_benchmark_student_summary`. A student who
differs on neither is not a timing case.

One cause looks like timing and is not. The roster keeps one row per round with
a pick ordered by exit date only, and its join to
`int_assessments__dibels_all_assessments` is at measure grain. When that model
carries two different `actual_row_count` values inside one round, the surviving
value is arbitrary and can differ between two reads of the same data. The query
for it is under _Known issues_ in the reference document.

The roster inlines the enrollment view, and the dashboard model expands the
roster several times. So a query that references two builds of
`rpt_tableau__dibels_dashboard` fails with "query is too complex". Run one query
per build and compare a row fingerprint:
`sum(cast(farm_fingerprint(to_json_string(t)) as bignumeric))` by `model_type`,
`academic_year` and `region`.

## TODO -- shared active/current schools model needs more eyes

Deferred deliberately; do not build it as a side effect of DIBELS work.

Three consumers each resolve "which schools count" independently, and they want
different things: **FRESH** wants schools it is _recruiting for_
(`finalsite_recruitment_year`, including Finalsite-only schools with no SIS rows
yet, entered by SRE through the intake in the fresh-dashboard skill's Step 0c);
**DIBELS** wants all years for Benchmark and the current year for PM (for now);
**CSGF** wants past and current. A shared `is_active` boolean would be wrong for
three of those four cases -- what is actually common is region resolution plus a
school-by-academic-year presence relationship each consumer filters itself.

Findings to carry in, so the next person doesn't re-derive them:

- `int_students__schools` (Charlie, #4731 / PR #4775) is the SIS-agnostic school
  spine and already has five mart consumers, but it is deliberately INCLUSIVE
  (an anti-join shape chosen so the `999999` graduated-students sentinel
  survives) and its Focus branch carries neither `schoolcity` nor
  `state_excludefromreporting`. Build on it; don't build beside it.
- `max_syear is null` (Focus) is the only active-school predicate in the repo,
  and it exists in exactly one place: `int_tableau__fresh_enrollment_scaffold`.
- **`min_syear` is NULL for all seven Miami schools** -- `max_syear` is a CLOSE
  marker only, so Focus metadata cannot tell you when a school opened. Per-year
  presence has to come from data (`int_students__calendar_day` carries schoolid
  x academic_year for both SISes).
- Region without `schoolcity`: `{{ extract_region(...) }}` on
  `_dbt_source_project`, which yields values matching `reporting__terms.region`
  exactly.
- FRESH's `finalsite_new` overlay must NOT move into a shared model -- it
  depends on a human intake step and deliberately includes schools with zero SIS
  presence.
