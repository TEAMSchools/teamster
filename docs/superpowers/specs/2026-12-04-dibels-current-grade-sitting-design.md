# Keep the DIBELS Benchmark sitting at the student's current grade

Issue: [#6606](https://github.com/TEAMSchools/teamster/issues/6606). Follows
#6508. Refs #5807.

## Intent

A student can hold 2 Benchmark sittings in 1 window in mCLASS, each at a
different grade. Since #6508 the DIBELS models keep the later one. Marya (domain
owner, through Anthony and the #6508 Asana approval task) asked for a different
rule: keep the latest sitting **at the student's current grade**.

"Current grade" means the SIS grade, not the grade mCLASS records. Today the
models only check mCLASS's own `enrollment_grade = assessment_grade`, which can
agree with a sitting the SIS says is the wrong grade.

Two sittings in 1 window stay an mCLASS data error. The fix there is to delete
or move the wrong sitting; the models only decide what to show until then.

## Goals

- One pick rule, read by every consumer: Benchmark rows, both PM branches, and
  everything downstream of `int_amplify__all_assessments`.
- The pick fits the warn, defend, error pattern in `.claude/rules/dbt-yaml.md`.
- The models stop being source `int_` models that read domain data, so A1 holds
  without an A1 exemption. The 2 picks become declared A5 business rules.

## Non-goals

- Changing anything about students with 1 sitting per window.
- Adding a grade match between PM probes and the benchmark sitting in the PM
  branches. They inherit the corrected pick; nothing else in them changes.
- Renaming the moved models.
- Fixing other #5807 baseline lines (the location crosswalk reads).
- The NJDOE universal screener extract, which reads the mCLASS Benchmark model
  with no sitting pick. Deferred to #6607.
- Building a DIBELS progress monitoring mart. Benchmark scores are already in
  `fct_assessment_scores_enrollment_scoped`; PM scores, PM eligibility and PM
  met-criteria have no mart. Moving the 6 `rpt_` models onto marts is future
  work, recorded as A2 baseline lines on #5810-#5812.

## Anti-goals

- Benchmark and PM disagreeing about which sitting a student holds.
- Silently dropping a student who has a sitting but no SIS stint for the year.
- Dropping the old `kipptaf_amplify` relations.

## Effect today (prod, 2026-12-04)

8 windows across AY2025 and AY2026 hold 2 sittings that pass the mCLASS grade
check. 7 already pick the sitting at the SIS grade. 1 changes: the student's SIS
grade sitting is empty (no composite, no date) and a scored sitting 1 grade up
wins today. Under the new rule that student reads Not Tested for BOY and their
BOY->MOY PM rows drop (5 internal, 5 aimline), because PM eligibility comes from
the BOY composite. This is the outcome Marya's rule implies.

## Approaches

1. **Move the DIBELS chain into `assessments/` (picked).** The pick joins the
   SIS in a domain `int_`. All consumers share it. Clears 2 #5807 baseline
   lines. Costs a bigger diff, and the 4 models change dataset and Dagster asset
   key.
2. **A1 exemption on `int_amplify__benchmark_student_summary`.** Smallest diff,
   but adds an exemption to a standard and works against #5807.
3. **SIS pick only in the dashboard's domain models.** Rejected: the other ~15
   readers of `int_amplify__all_assessments` would keep "latest" and disagree
   with the dashboard.

Charlie picked 1 for the SIS grade and the move.

## Design

### Move

`git mv` these 4 models and their properties yml from
`src/dbt/kipptaf/models/amplify/intermediate/` to
`src/dbt/kipptaf/models/assessments/intermediate/`, names unchanged:

| Model                                    | Why it moves                         |
| ---------------------------------------- | ------------------------------------ |
| `int_amplify__benchmark_student_summary` | Joins the SIS for the pick           |
| `int_amplify__all_assessments`           | Reads the above                      |
| `int_amplify__pm_met_criteria`           | Reads `int_amplify__all_assessments` |
| `int_amplify__pm_met_criteria_aimline`   | Reads `int_amplify__all_assessments` |

- Both folders set only `+schema` in `dbt_project.yml`, so the move changes the
  dataset from `kipptaf_amplify` to `kipptaf_assessments` and nothing else.
- Dagster asset keys include the schema (dagster-dbt `default_asset_key_fn`), so
  each key moves from `kipptaf/amplify/<model>` to
  `kipptaf/assessments/<model>`. No code in `src/teamster` names these keys.
  History on the old keys stays under the old keys.
- The 4 models are views. The old views in `kipptaf_amplify` stay in place and
  keep serving the old logic. Do not drop them. A 30-day `JOBS_BY_PROJECT` check
  (2026-12-04) found no reader outside dbt CI, Dagster, the Codespace and
  people's ad-hoc queries.

### Baseline

13 lines in `src/dbt/kipptaf/standard-baseline.tsv` name these models. Line
numbers are as of `origin/main` on 2026-12-04; match by content.

- Gap closed, delete (lines 41, 45, 137, 138): 2 marts (#5809) and the 2 PM
  met-criteria models (#5807) read the moved models, which are domain `int_`
  models after the move. Comment on #5809 that its 2 DIBELS lines are fixed.
- Gap remains, keep as A2 (lines 212, 281, 282, 339, 419-422, 503): 6 `rpt_`
  models read DIBELS intermediates and no mart covers DIBELS progress
  monitoring. After the move A1 allows the read, but A2 is still unmet. Relabel
  each line's rule from `A1` to `A2`; the issue column stays (#5810-#5812).
  Charlie's decision: the gaps stay in the baseline, not only in issue comments.

### Check change: A2 baseline lines

Today a baseline line is stale when the check no longer produces its violation
(`compare()`, `scripts/check_dbt_standard.py:561-570`), and a stale line fails
the run (`:703-705`). The check never produces A2, so an A2 line would always be
stale. Change the check so that:

- An `A2` baseline line is stale only when its model no longer reads its detail
  model (the manifest edge is gone). When someone moves the `rpt_` onto a mart,
  the check then asks them to delete the line.
- `--write-baseline` (`:688-691`) keeps `A2` lines whose edge still exists,
  instead of dropping them with the rest of the file rewrite.
- A2 lines still need a `#N` issue, like every other line.
- The check still does not detect A2 on its own; a person adds an A2 line.

Add tests to `tests/scripts/test_check_dbt_standard.py` next to
`test_load_baseline_and_compare` (`:674`): an A2 line with the edge present is
not stale; with the edge gone it is stale; `--write-baseline` keeps it.

Update the A2 rule's "Enforced by" in `.claude/rules/dbt-architecture.md` to say
the baseline can record an A2 gap and the check keeps it until the read is gone.
That section is published through `docs/reference/dbt-conventions.md`.

### Defend: the pick

In `int_amplify__benchmark_student_summary`, the `sittings` CTE joins the
student's latest SIS stint for the year and sorts sittings at that grade first:

```sql
left join {{ ref("int_students__student_enrollments") }} as e
    on bss.student_primary_id = e.student_number
    and bss.academic_year = e.academic_year
    and bss._dbt_source_project = e._dbt_source_project
    and e.rn_year = 1

row_number() over (
    partition by academic_year, student_primary_id, benchmark_period
    order by
        (assessment_grade_int = e.grade_level) desc,
        device_date desc,
        sync_date desc,
        assessment_grade desc
) as rn_sitting
```

- `rn_year = 1` is the stint with the latest `exitdate` in the year, in both the
  PowerSchool and Focus unions: the grade the student is in now, or ended a past
  year in.
- Left join: a student with no SIS stint keeps today's behavior (the comparison
  is null and sorts with the false rows, so date decides).
- The existing `where enrollment_grade = assessment_grade` filter stays.
- The pick keeps an empty current-grade sitting over a scored off-grade one.
  That is Marya's rule, and it is what makes the 1 student read Not Tested.
- CI diffs with `--no-renames` (`.github/workflows/dbt-standard.yaml:56`), so
  every line of a moved model counts as changed and A5 runs on every pick in it.
  Two picks will be flagged. Both are business rules, so declare them (Charlie's
  decision): on `int_amplify__benchmark_student_summary`,
  `standard_exempt: {A5: {rn_sitting: <reason>}}` (Marya's sitting rule); on
  `int_amplify__all_assessments`,
  `standard_exempt: {A5: {rn_highest: <reason>}}` (best PM score per measure per
  round). Run the check after the move; declare any other pick it flags the same
  way only if it is a business rule, and stop and ask if it is not.

### Warn

Keep the `warn` `unique_combination_of_columns` on
`int_amplify__mclass__benchmark_student_summary`. Rewrite its description: until
someone fixes the record in mCLASS, the models keep the sitting at the student's
SIS grade, then the later one.

### Error: the proof

Once the sort guarantees the pick, no data test can fail, so the proof is a unit
test on `int_amplify__benchmark_student_summary`:

- 2 BOY sittings for 1 student: grade 7 scored and dated later, grade 6 with no
  date. SIS stint at grade 6 with `rn_year = 1`.
- Expect only grade 6 rows survive.
- A second case with no SIS stint: the later sitting wins, as today.

Use `format: sql` inputs where a dict fixture cannot introspect a moved model
(see unit-test fixture notes in `.claude/rules/dbt-yaml.md`). The existing
`error` uniqueness test on the model stays as the grain backstop.

### Descriptions

- `int_amplify__benchmark_student_summary` model description: replace "keep the
  later sitting" with the SIS-grade rule. Update `assessment_grade`, which says
  it equals the enrolled grade.
- The uniqueness test description: "Proves the latest-sitting pick held" becomes
  the SIS-grade pick.

### Docs and skill

- `docs/models/dibels-dashboard-data-model.md`: the pick rule, the empty-sitting
  consequence, the new dataset.
- `.claude/skills/dibels-dashboard/`: `references/model-architecture.md` (the
  pick, the move), `references/diagnosing.md` (the 2026-12-04 measurement
  above), and any reference to `kipptaf_amplify` for these 4 models.
- Sweep `*.{sql,yml,md}` for
  `kipptaf_amplify.int_amplify__(benchmark_student_summary|all_assessments|pm_met_criteria)`.

## Verification

- `uv run dbt build --select int_amplify__benchmark_student_summary+` in dev
  with `--defer --favor-state`. Error tests pass.
- Unit test passes.
- Compare the dev build to prod: row counts per model and the number of changed
  rows. Expect only the 1 student's rows to differ.
- Layer check passes with the baseline edits, run against a fresh `dbt parse`
  manifest and the PR diff (`--no-renames`), as CI runs it.
- `uv run pytest tests/scripts/test_check_dbt_standard.py`.
- Trunk check on changed SQL, YAML and markdown.

## Left to the builder

- Exact unit-test fixtures and which columns to assert.
- Wording of the updated descriptions and exemption reasons.
