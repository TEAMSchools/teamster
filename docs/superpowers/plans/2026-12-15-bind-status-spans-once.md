# Bind status spans to stints once Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Bind ELL, IEP, meal and bucket spans to enrollment stints in 1 model,
and move buckets off `dim_student_enrollments` to a new stint x subject mart, so
a Cube share + `count_students` query plans (#6795).

**Architecture:** The 3 status models return to span grain. A new domain model,
`int_students__enrollment_status_union`, unions all span types and left-joins
them to `int_students__enrollment_stints` once.
`int_students__enrollment_status_rollup` pivots it to stint grain without
buckets. The new mart `dim_student_enrollment_buckets` reads it for buckets.
Cube reads buckets through 2 hidden role cubes.

**Tech Stack:** dbt (BigQuery), Cube YAML, BigQuery dry runs.

**Spec:** `docs/superpowers/specs/2026-12-15-bind-status-spans-once-design.md`

## Global Constraints

- Every ELL, IEP, meal and bucket value per stint stays the same. Value parity
  is a merge gate.
- No status rule changes: ELL = any span; IEP = latest span; NJ meal = the span
  covering October 15 of the academic year, else the earliest; Miami meal = the
  latest; bucket = latest span per subject, `Bucket 4` fill only for
  `academic_year >= 2025` and `grade_level != 99`, null otherwise.
- No materialization change. Every model stays at its folder default.
- No existing surrogate key changes.
- Every pick (`row_number()` filtered to `= 1` downstream) lives in the union
  model, with `standard_exempt` A5 and the hash `check_dbt_standard.py` prints.
  The rollup keeps no exemption.
- PII tags: copy existing tags. In the new mart, both keys and `bucket` are
  `true` and `subject` is `false`.
- SQL follows S1–S20 in `.claude/rules/dbt-sql.md`. YAML follows
  `.claude/rules/dbt-yaml.md`. Unit-test inputs for models that are not yet in
  the warehouse (the union model) use `format: sql`.
- Run every command from the worktree
  `/workspaces/teamster/.claude/worktrees/cbini/refactor/claude-bind-status-spans-once`.
  Use `uv run`. dbt commands take `--project-dir src/dbt/kipptaf`.
- Before the first local dbt build, invoke the `dbt-local-dev` skill.
- `--target dev` only. Never run `--target staging` or `--target prod`.

## Review Focus

1. **A stint that exits on its entry date** (`last_enrolled_date < entrydate`).
   ELL, IEP and meal spans still bind, as they do today. Bucket spans do not.
   Pinned in Task 3 (`exit_on_entry`).
2. **A graduate placeholder stint** (`entrydate` null, grade 99). It gets 1
   null-status union row, false or null in the rollup, and no bucket-mart row.
   Pinned in Tasks 3 and 5.
3. **A bucket assignment with no exit date.** It never reaches the next year's
   stint. Pinned in Task 3 (the bucket cases moved from `bucket_status`).
4. **A Miami student with stints in 2 years.** The single all-history span gives
   each stint its own clipped row. Pinned in Task 3 (`miami_default`).
5. **Unclipped spans newly failing the overlap and grain tests.** A source
   overlap outside any stint was hidden by clipping until now. Task 7 runs these
   tests. If one fails, stop and report the rows to the user (redacted). Do not
   loosen the test.

---

### Task 1: `int_students__bucket_assignments` drops the roster join

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__bucket_assignments.sql`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__bucket_assignments.yml`

**Interfaces:**

- Produces: the same columns as today. Rows now include PowerSchool programs for
  students with no enrollment that year.

- [ ] **Step 1: Update the unit test.** Remove the
      `int_students__student_enrollments` input. Add the program row for student
      `5009` / `kippnewark` / 2026 / Reading to `expect`, with
      `rn_assignment_year_desc: 1`. Change the description: drop "Keeps
      PowerSchool programs only for students enrolled in that region and year".
- [ ] **Step 2: Run it and confirm it fails.**
      `uv run dbt test --select unit_int_students__bucket_assignments --project-dir src/dbt/kipptaf --target dev`.
      Expected: FAIL. Either the model still refs the removed input, or the 5009
      row is missing.
- [ ] **Step 3: Remove the join.** Delete the `inner join` to
      `int_students__student_enrollments` and the `p.` alias prefixes. In the
      model description, drop "keeping PowerSchool programs only for students
      enrolled in that region and year". Change "int_students__bucket_status
      turns these rows into enrollment spans" to
      "int_students__enrollment_status_union binds these rows to enrollment
      stints".
- [ ] **Step 4: Run the test again.** Expected: PASS.
- [ ] **Step 5: Check the other reader.** Confirm that
      `int_extracts__student_enrollments_subjects.sql` reads the model at about
      line 313 through a join driven from the roster, so rows for unenrolled
      students cannot add rows. If it does not, stop and report.
- [ ] **Step 6: Commit.**
      `git add -u && git commit -m "refactor(dbt): drop roster join from int_students__bucket_assignments"`

### Task 2: Status models return to span grain

**Files:**

- Modify: `int_students__ell_status.sql`, `int_students__iep_status.sql`,
  `int_students__meal_eligibility_status.sql` under
  `src/dbt/kipptaf/models/students/intermediate/`
- Modify: their 3 properties files under `properties/`

**Interfaces:**

- Produces (all 3): `student_number`, `_dbt_source_project`,
  `effective_date_start`, `effective_date_end` (unclipped source span), and
  `is_current`.
  - ELL adds `is_ell`.
  - IEP adds `iep_classification`, `special_education_code`,
    `special_education_name`, `special_education_placement`, `is_iep`.
  - Meal adds `meal_eligibility`, `is_meal_eligible`.
- Removed (all 3): `_dbt_source_relation`, `academic_year`, `entrydate`.
- Miami spans: `effective_date_start = cast('1900-01-01' as date)` and
  `effective_date_end = cast('9999-12-31' as date)`, 1 per student.

- [ ] **Step 1: Rewrite the meal unit test.** Remove the
      `int_students__enrollment_stints` input. Keep `int_focus__students`
      (students 2 and 3, `kippmiami`) and an empty `stg_titan__person_data`.
      Expect 2 rows, each with `effective_date_start: 1900-01-01` and
      `effective_date_end: 9999-12-31`: student 2 reads `Unknown` / false,
      student 3 reads `F` / true.
- [ ] **Step 2: Run it and confirm it fails.**
      `uv run dbt test --select unit_int_students__meal_eligibility_status_miami --project-dir src/dbt/kipptaf --target dev`.
      Expected: FAIL.
- [ ] **Step 3: Check the ELL identity path.** Using the BigQuery MCP, count
      `stg_powerschool__s_nj_stu_x` rows by `_dbt_source_project`. If any are
      `kippmiami`, also count Miami rows in `int_students__enrollment_stints`
      with a non-null `students_dcid`. If Miami NJ-leg rows exist and Miami
      stints carry no `students_dcid`, today those rows bind to nothing, so
      filter the NJ legs to `_dbt_source_project != 'kippmiami'` with an S20
      comment. Otherwise add no filter.
- [ ] **Step 4: Remove the stint binding from each model.**
  - Delete each `enrollments` CTE.
  - **ELL:** `nj_primary` and `nj_secondary` read `stg_powerschool__s_nj_stu_x`
    inner-joined to `stg_powerschool__students` on `njs.studentsdcid = s.dcid`
    and `_dbt_source_project`, and output the raw `lepbegindate` and
    `coalesce(lependdate, '9999-12-31')` (or `lepbegindate2` and
    `liependdate2`). `pm_leg` reads `int_students__student_core_fields` where
    the project is `kippmiami` and `lep_status`.
  - **IEP:** `nj_leg` is `nj_leg_raw`'s output. `pm_leg` reads
    `int_students__student_core_fields` where the project is `kippmiami`, with
    `coalesce(spedlep, 'No IEP')`.
  - **Meal:** `nj_leg` is `nj_leg_raw`'s output. `miami_leg` reads
    `int_focus__students` where the project is `kippmiami`.
  - Miami legs use the dates in _Interfaces_. Drop the removed columns from
    every union branch (S17).
- [ ] **Step 5: Update the properties files.** Delete the 3 removed column
      entries. Rewrite each model description: "spans per student and region,
      unclipped; int_students__enrollment_status_union binds them to stints.
      Miami carries 1 span per student covering every date." Rewrite the date
      column descriptions as the source span's start and end. Keep the grain
      tests unchanged.
- [ ] **Step 6: Run the meal test again.** Expected: PASS.
      `uv run dbt compile --select int_students__ell_status int_students__iep_status --project-dir src/dbt/kipptaf --target dev`
      should compile cleanly.
- [ ] **Step 7: Commit.**
      `git add -u && git commit -m "refactor(dbt): return student status models to span grain"`

The rollup does not compile against these models until Task 4. Do not build it
between tasks.

### Task 3: New `int_students__enrollment_status_union`; retire `int_students__bucket_status`

**Files:**

- Create:
  `src/dbt/kipptaf/models/students/intermediate/int_students__enrollment_status_union.sql`
- Create:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__enrollment_status_union.yml`
- Delete: `int_students__bucket_status.sql` and its properties file

**Interfaces:**

- Consumes: the Task 2 status models, `int_students__bucket_assignments`, and
  `int_students__enrollment_stints` (read once).
- Produces these columns, in S6 order:
  - `student_number` int64, `_dbt_source_project` string, `academic_year` int64,
    `entrydate` date, `grade_level` int64: stint keys, on every row.
  - `status_type` string: `ell`, `iep`, `meal`, `bucket`, or null on the 1 row
    of a stint with no span.
  - `subject` string: `Reading` or `Math` on bucket rows, else null.
  - `span_start` date: the unclipped start. On bucket rows this is
    `assignment_date`.
  - `effective_date_start` and `effective_date_end` date: clipped to the stint.
  - `is_ell` bool, `iep_classification`, `special_education_code`,
    `special_education_name`, `special_education_placement` string, `is_iep`
    bool, `meal_eligibility` string, `is_meal_eligible` bool, `bucket` string.
    Each is null on rows of another type.
  - `rn_status` int64: 1 = the chosen span per stint, `status_type` and
    `subject`.
- Grain, at `error`: `student_number`, `_dbt_source_project`, `academic_year`,
  `entrydate`, `status_type`, `subject`, `span_start`.

Binding rules (today's, unchanged):

- Join on `student_number`, `_dbt_source_project`, and overlap:
  `span_start <= enrollment_end` and `span_end >= entrydate`, where
  `enrollment_end = coalesce(last_enrolled_date, '9999-12-31')`.
- Bucket spans: `span_end = coalesce(exit_date - 1 day, '9999-12-31')`. Drop
  rows where `assignment_date > span_end` in the span CTE. Bucket spans also
  match `academic_year`. They bind only to stints with
  `entrydate <= enrollment_end`.
- ELL, IEP and meal spans have neither extra bucket condition.
- Write the type-specific conditions without `or` in `on` (S10). Use a span-side
  `bind_academic_year` (null except on buckets), compared as
  `coalesce(sp.bind_academic_year, e.academic_year) = e.academic_year`. Use a
  stint-side `bucket_bind_end` (null when `entrydate > enrollment_end`), chosen
  by a both-sides expression on the span's type.
- Clip: `greatest(span_start, entrydate)` and `least(span_end, enrollment_end)`.

`rn_status` ordering:

- Partition by the stint keys, `status_type` and `subject`.
- Order by `is_oct15_span desc`, then `span_sort asc`, then `span_start desc`.
- `is_oct15_span` is true only on non-Miami meal rows whose clipped window
  contains `date(academic_year, 10, 15)`.
- `span_sort` is `unix_date(effective_date_start)` on non-Miami meal rows and
  `-unix_date(effective_date_start)` on every other row.
- Compute both as named columns in a CTE before the window.

Unit tests. Every `given` uses dict rows except `bucket_assignments`, which
stays `format: sql`. Each `expect` lists the same columns in every row.

- [ ] **Step 1: Write `unit_int_students__enrollment_status_union_buckets`.**
      Move the `int_students__bucket_status` unit test here unchanged (its
      stints and assignments), with empty ELL, IEP and meal inputs. Expect the
      same 5 bucket rows, with `status_type: bucket`, `span_start` equal to the
      old `assignment_date`, and `rn_status` 1 where `is_latest_in_enrollment`
      was true and 2 where it was false. Also expect 1 `status_type: null` row
      for student 5002, whose stint exits on its entry date and so binds no
      bucket. Every 5001 stint has a bucket row, so none of them gets a null
      row.
- [ ] **Step 2: Write `unit_int_students__enrollment_status_union_statuses`.**
      All cases are in 1 fixture. Every row is `grade_level` 5 unless stated.
  - `two_stints`: student 10, `kippnewark`, 2025, stints 2025-09-02 to
    2025-12-19 and 2026-01-05 to null. ELL span 2025-06-01 to 9999-12-31 becomes
    2 `ell` rows, clipped to 2025-09-02/2025-12-19 and 2026-01-05/9999-12-31,
    each `rn_status` 1.
  - `iep_latest`: student 11, `kippcamden`, 2025, stint 2025-09-02 to null. IEP
    spans start 2024-09-01 (`No IEP`, end 2025-10-31) and 2025-11-01
    (`Resource`, open). Expect 2 `iep` rows; the 2025-11-01 row has
    `rn_status` 1.
  - `meal_oct15_nj`: student 12, `kippnewark`, 2025, stint 2025-09-02 to null.
    Meal spans start 2025-07-01 (`F`, end 2025-09-30) and 2025-10-01 (`R`,
    open). Both bind. `R` covers 2025-10-15, so it has `rn_status` 1, even
    though `F` is earlier.
  - `meal_no_oct15_nj`: student 13, `kippnewark`, 2025, stint 2025-11-03 to
    null. Spans start 2025-11-03 (`F`, end 2025-12-31) and 2026-01-01 (`R`,
    open). Neither covers 2025-10-15, so the earliest, `F`, has `rn_status` 1.
  - `miami_default`: student 14, `kippmiami`, stints in 2025 (2025-08-12 to
    2026-06-04) and 2026 (2026-08-12 to null). Meal span 1900-01-01 to
    9999-12-31 (`F`) becomes 2 `meal` rows, each clipped to its own stint.
  - `exit_on_entry`: student 15, `kippnewark`, 2026, stint 2026-10-05 to
    2026-10-04. ELL span 2026-09-01 to 9999-12-31 still binds 1 `ell` row
    (clipped 2026-10-05/2026-10-04, as today).
  - `placeholder`: student 16, `kippnewark`, 2026, `entrydate` null,
    `grade_level` 99. Expect exactly 1 row, with `status_type` null.
  - `no_span`: student 17, `kippcamden`, 2025, stint 2025-09-02 to null, no
    spans. Expect 1 row with `status_type` null.
- [ ] **Step 3: Run both tests and confirm they fail.**
      `uv run dbt test --select int_students__enrollment_status_union,test_type:unit --project-dir src/dbt/kipptaf --target dev`.
      Expected: FAIL (the model does not exist).
- [ ] **Step 4: Write the model SQL and its properties file.** The description
      covers the binding rules above and states the grain. The grain test is at
      `error`. Use `rn_status` as the column described in _Interfaces_. PII:
      `student_number` and every status column `true`.
- [ ] **Step 5: Run the tests again.** Expected: PASS.
- [ ] **Step 6: Delete `int_students__bucket_status`.** Remove its `.sql` and
      properties file, following _Retiring a model_ in
      `.claude/rules/dbt-models.md` (delete; issue no `drop`). Then
      `rg -n 'int_students__bucket_status' src docs/reference scripts tests`
      should return only the rollup's refs, which Task 4 removes.
- [ ] **Step 7: Commit.**
      `git add -u && git add src/dbt/kipptaf/models/students/intermediate/int_students__enrollment_status_union.sql src/dbt/kipptaf/models/students/intermediate/properties/int_students__enrollment_status_union.yml && git commit -m "refactor(dbt): bind student status spans to stints once"`

The A5 hash comes in Task 4 Step 6, once the layer check runs over the whole
diff.

### Task 4: The rollup pivots the union; the dimension drops buckets

**Files:**

- Modify: `int_students__enrollment_status_rollup.sql` and its properties file
- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollments.sql`
  and `properties/dim_student_enrollments.yml`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__enrollment_status_union.yml`
  (A5 exemption)

**Interfaces:**

- Consumes: the union model columns from Task 3.
- Produces: the rollup with today's columns and grain, minus `ela_bucket` and
  `math_bucket`. The dimension also loses those 2 columns.

- [ ] **Step 1: Rewrite the rollup unit tests.** Delete
      `unit_int_students__enrollment_status_rollup_buckets` (Task 5 owns its
      cases). Rewrite `_two_stints` and `_two_ell_spans` with 1 input,
      `ref("int_students__enrollment_status_union")`, as `format: sql` rows
      carrying the union columns. Keep the expected values. Add 1 case: a stint
      whose only union row is `status_type` null reads `is_ell`, `is_iep` and
      `is_meal_eligible` false, and `iep_classification` and `meal_eligibility`
      null.
- [ ] **Step 2: Run them and confirm they fail.**
      `uv run dbt test --select int_students__enrollment_status_rollup,test_type:unit --project-dir src/dbt/kipptaf --target dev`.
      Expected: FAIL.
- [ ] **Step 3: Rewrite the rollup.**
  - Read the union model where `rn_status = 1`, and group by the 4 stint keys.
  - IEP and meal text columns use `max(...)`; only 1 row per stint carries each
    of them.
  - `is_ell`, `is_iep` and `is_meal_eligible` use
    `coalesce(logical_or(...), false)`.
  - Delete the CTEs and both bucket columns. In the properties file, drop the
    `standard_exempt` block and the 2 bucket columns, and remove the bucket
    sentence from the description.
- [ ] **Step 4: Update the dimension.** Remove `sr.ela_bucket` and
      `sr.math_bucket` from the SQL. Remove both columns from the properties
      file, and remove the bucket keys (about lines 566 and 574) from every
      `given` and `expect` row of its unit tests.
      `rg -n 'ela_bucket|math_bucket' src/dbt` should then return nothing. The 3
      `rpt_tableau__enrollment_*` readers select no bucket column, so no
      contract changes.
- [ ] **Step 5: Run the tests.**
      `uv run dbt test --select "test_type:unit,int_students__enrollment_status_rollup" "test_type:unit,dim_student_enrollments" --project-dir src/dbt/kipptaf --target dev`.
      Expected: PASS.
- [ ] **Step 6: Run the layer check.**
      `uv run dbt parse --project-dir src/dbt/kipptaf --no-partial-parse`, then
      `git diff -U0 --no-renames origin/main...HEAD > <scratchpad>/pr.diff`
      (staged work committed first), then
      `uv run python scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratchpad>/pr.diff`.
      It reports an A5 error on `rn_status` and prints the hash. Add to the
      union properties file: `config.meta.standard_exempt.A5.rn_status` with
      `reason: Business rule — the latest span per stint, type and subject; for New Jersey meal, the span covering October 15, else the earliest.`
      and that `sha`. Rerun the check. Expected: no errors.
- [ ] **Step 7: Commit.**
      `git add -u && git commit -m "refactor(dbt): pivot the status rollup from the union model and drop buckets from dim_student_enrollments"`

### Task 5: New mart `dim_student_enrollment_buckets`

**Files:**

- Create:
  `src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollment_buckets.sql`
- Create:
  `src/dbt/kipptaf/models/marts/dimensions/properties/dim_student_enrollment_buckets.yml`
- Modify: `src/dbt/kipptaf/models/exposures/cube.yml` (add
  `- ref("dim_student_enrollment_buckets")` after `dim_student_enrollments`)

**Interfaces:**

- Consumes: the union model.
- Produces a contract-enforced table at 1 row per stint and subject, for stints
  with `academic_year >= 2025` and `grade_level != 99`:
  - `student_enrollment_bucket_key` string: PK,
    `dbt_utils.generate_surrogate_key` over the 4 `student_enrollment_key`
    inputs plus `subject`.
  - `student_enrollment_key` string: `{{ student_enrollment_key(...) }}`, with
    `config.meta.foreign_key` to `ref('dim_student_enrollments')`, in the same
    form as `dim_student_section_enrollments.yml`.
  - `subject` string: `Reading` or `Math`.
  - `bucket` string: `Bucket 1`–`Bucket 4`.

- [ ] **Step 1: Write `unit_dim_student_enrollment_buckets`.** Move the cases
      from the deleted rollup bucket test. The input is the union model,
      `format: sql`. Expect:
  - student 1 (2025): Reading `Bucket 2`, Math `Bucket 4`
  - student 2 (2024): no rows
  - student 3 (grade 99): no rows
  - student 4 (2026): Reading `Bucket 4`, and Math `Bucket 3` from its
    `rn_status` 1 row (the other Math row is rn 2)

  Assert only `subject` and `bucket`. The 4 expected rows are distinct on those
  2 columns.

- [ ] **Step 2: Run it and confirm it fails.**
      `uv run dbt test --select dim_student_enrollment_buckets,test_type:unit --project-dir src/dbt/kipptaf --target dev`.
- [ ] **Step 3: Write the mart.** Read the union once, where `rn_status = 1`,
      `academic_year >= 2025` (S20 comment: the first year of the 4-bucket
      model) and `grade_level != 99`. Group by the stint keys, with a
      `reading_bucket` and a `math_bucket`, each `max(if(...))`. Then
      `cross join unnest(['Reading', 'Math']) as subject` and
      `coalesce(if(subject = 'Reading', reading_bucket, math_bucket), 'Bucket 4')`.
      List the columns explicitly in the final select (A9).
- [ ] **Step 4: Write the properties file.** Describe the model and every
      column. Add `unique` on the PK at `error` and `accepted_values` +
      `not_null` on `subject` and `bucket` at `error`. Add `contains_pii` on
      every column, per _Global Constraints_.
- [ ] **Step 5: Run the test again.** Expected: PASS.
- [ ] **Step 6: Commit.**
      `git add -u && git add src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollment_buckets.sql src/dbt/kipptaf/models/marts/dimensions/properties/dim_student_enrollment_buckets.yml && git commit -m "feat(dbt): add dim_student_enrollment_buckets at stint x subject grain"`

### Task 6: Cube

**Files:**

- Create: `src/cube/model/cubes/students/student_enrollment_ela_buckets.yml` and
  `student_enrollment_math_buckets.yml`
- Modify: `src/cube/model/cubes/students/student_school_enrollments.yml`,
  `src/cube/model/cubes/student_assessments/student_assessment_scores.yml`,
  `src/cube/model/cubes/student_assessments/student_assessments.yml`
- Modify:
  `src/cube/model/views/student_assessments/student_assessment_expectations_view.yml`,
  `src/cube/model/views/students/student_attendance_enrollment_daily_view.yml`,
  `student_attendance_enrollment_periods_view.yml`,
  `student_section_enrollments_view.yml`

Read `.claude/rules/cube-authoring.md` (it loads on the first Read of a model
file) before you edit.

**Interfaces:**

- Produces 2 hidden cubes. Each has
  `sql_table: kipptaf_marts.dim_student_enrollment_buckets`, `public: false`, PK
  `student_enrollment_bucket_key`, and dimensions `student_enrollment_key`,
  `subject` and `bucket`. `student_school_enrollments` joins each `one_to_one`
  on `student_enrollment_key` plus `{<role cube>}.subject = 'Reading'` (or
  `'Math'`).
- `student_assessment_scores.bucket` keeps its name, and its CASE reads
  `{student_enrollment_ela_buckets.bucket}` and
  `{student_enrollment_math_buckets.bucket}`.

- [ ] **Step 1: Add the 2 role cubes and their joins.** Give every member
      `meta.contains_pii` per _Global Constraints_.
- [ ] **Step 2: Repoint the scores `bucket` CASE.** Update the YAML comment
      above it. `proficiency_rollup` keeps `student_assessment_scores.bucket`.
- [ ] **Step 3: Expectations.** Replace the `ela_bucket` include with `bucket`,
      read from the join path
      `student_assessment_expectations.student_section_enrollments.student_school_enrollments.student_enrollment_ela_buckets`.
      Keep `contains_pii: true`. Restate the `ai_context` without `ela_bucket`
      or `math_bucket`: DIBELS is reading, so this is the ELA bucket; for
      scores, use `student_assessment_scores_view.bucket`; null before 2025-26.
      In the `Status` folder, replace `ela_bucket` with `bucket`. (Plan choice:
      the spec put this member on the expectations cube. A view include from the
      ELA role cube gives callers the same single `bucket` member with no new
      cube SQL.)
- [ ] **Step 4: Remove the old members.** Delete `ela_bucket` and `math_bucket`
      from `student_school_enrollments.yml`, from the includes and folders of
      the 3 student views, and from `bucket_subject`'s description in
      `student_assessments.yml` (name the role cubes or the scores `bucket`
      member instead). `rg -n 'ela_bucket|math_bucket' src/cube/` should return
      nothing.
- [ ] **Step 5: Run the checks.**
      `uv run scripts/sync_cube_descriptions.py --check` and
      `uv run pytest tests/cube/ 2>&1 | tail -n 30` (run
      `npm --prefix src/cube ci` first if `node_modules` is missing). Expected:
      both pass.
- [ ] **Step 6: Commit.**
      `git add -u && git add src/cube/model/cubes/students/student_enrollment_ela_buckets.yml src/cube/model/cubes/students/student_enrollment_math_buckets.yml && git commit -m "refactor(cube): read buckets from dim_student_enrollment_buckets role cubes"`

### Task 7: Verification gates

No commit unless a fix is needed. Record each result in the PR body.

- [ ] **Step 1: Dev build.** Follow `dbt-local-dev` for the `--defer` state
      path, then run:

      `uv run dbt build --select int_students__bucket_assignments int_students__ell_status int_students__iep_status int_students__meal_eligibility_status int_students__enrollment_status_union int_students__enrollment_status_rollup dim_student_enrollments dim_student_enrollment_buckets --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state <prod manifest dir> 2>&1 | tail -n 40`

      Expected: every model and test passes, including the 2 overlap singular
      tests. A failure on an overlap or grain test is Review Focus 5: stop and
      report it.

- [ ] **Step 2: Value parity.** With the BigQuery MCP, compare the dev and prod
      relations:
  - The dev rollup against prod `int_students__enrollment_status_rollup`: full
    outer comparison on the 4 stint keys (`is not distinct from` for
    `entrydate`) for every non-bucket column. Expected: 0 differing rows.
  - Dev `dim_student_enrollment_buckets`, pivoted by subject, against prod
    `dim_student_enrollments.ela_bucket` and `math_bucket` by stint. A missing
    mart row must match a null prod value. Expected: 0 differences.

  Report counts only; no row values outside the terminal. If a difference
  appears, stop and report it (spec: _Decisions that are not Charlie's_).

- [ ] **Step 3: Planning.** Point
      `/tmp/claude-1000/s/947264816284/scratchpad/drytest.py` (rebuild it from
      the spec's _Evidence_ section if the scratchpad was cleared) at the dev
      relations, and dry-run:
  - share + `count_students`: unsliced, and by `is_iep`, `is_ell` and
    `meal_eligibility`
  - 14 stacked `count_students` copies
  - the multi-stage measures of the 2 attendance views
  - a plain scores query by `bucket` and `is_iep`
  - the `proficiency_rollup` build shape

  Expected: all plan.

- [ ] **Step 4: Cube compile.** Follow `cube-ops` → _Testing a model variant
      locally_: a copy of `src/cube/model` with the 2 role cubes and
      `dim_student_enrollments` redirected to the dev schema. Then compile
      through `/sql`:
  - a scores query by `bucket`
  - an expectations query by `bucket`
  - a scores query by `bucket` and `bucket_subject` that compiles to
    `FROM prod_pre_aggregations.*proficiency_rollup*`

  Run `grep -rn 'zz_' src/cube/` afterward. Expected: nothing.

- [ ] **Step 5: Lint and unit tests.**
      `uv run dbt test --select "test_type:unit,students" "test_type:unit,marts.dimensions" --project-dir src/dbt/kipptaf --target dev 2>&1 | tail -n 20`
      and
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed files> </dev/null`.
      Expected: clean.
- [ ] **Step 6: Open the PR.** Push the branch. Open a draft PR from
      `.github/pull_request_template.md` with `Closes #6815` and `Refs #6795`.
      List the gate results, and the PII tags on the new mart for Compliance to
      confirm. Mark the PR ready once Steps 1–5 pass. Then follow `pr-ci-review`
      (CI watch and `claude-review` processing are pre-authorized).
