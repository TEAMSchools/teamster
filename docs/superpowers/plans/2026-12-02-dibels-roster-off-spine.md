# DIBELS roster and Benchmark intermediate off the spine: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** `int_students__dibels_participation_roster` and
`int_assessments__benchmark_expected_tests` read enrollment from
`int_students__student_enrollments`, so no future mart over them reaches an
`int_extracts__` model (A12, #6475 option A).

**Architecture:** Two CTE swaps. The extract spine
(`int_extracts__student_enrollments_subjects`) is
`base_powerschool__student_enrollments`, itself a `select *` of
`int_students__student_enrollments`, cross joined with 2 subjects and left
joined to everything else. So 1 subject's rows are exactly 1 row per stint, with
the same values. Only the 4 DIBELS composite columns the roster read from the
spine need a new home: `int_amplify__benchmark_student_summary`, where the spine
got them.

**Tech Stack:** dbt (BigQuery), kipptaf project.

**Spec:** `docs/superpowers/specs/2026-12-02-dibels-benchmark-cube-design.md`,
_PR 1: spine moves_.

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-dibels-benchmark-fact`,
  branch `cbini/feat/claude-dibels-benchmark-fact` (linked to #6475; merging
  closes it). Use absolute paths and `git -C <worktree>`.
- Local build, same full selection on every rerun:
  `uv run dbt build --select int_students__dibels_participation_roster int_assessments__benchmark_expected_tests int_amplify__pm_met_criteria int_amplify__pm_met_criteria_aimline rpt_tableau__dibels_dashboard --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod --project-dir src/dbt/kipptaf`
- Comparisons: 1 query per side (prod, then dev). 2 references to
  `rpt_tableau__dibels_dashboard` in one query do not plan.
- Redact student IDs on GitHub (`Student A`). Counts under 10 read `<10`.
- Update `docs/models/dibels-dashboard-data-model.md` and the `dibels-dashboard`
  skill in this PR. The skill's ask-before-push question still applies.

## Review Focus

1. A student with 2 stints in 1 window: the roster's `rn` pick and the
   intermediate's stint pick must keep 1 row per grain key. Covered by the
   existing uniqueness tests in the Task 3 build.
2. Self-contained and out-of-district students must stay out of
   `int_assessments__benchmark_expected_tests`. Covered by the Task 3 row
   comparison: any new student is a diff with a cause.
3. A student with no Composite that year: the roster must show `No Test` for the
   4 composite columns, as before. Covered by the `coalesce` in the parked
   commit and the Task 3 comparison.
4. Miami rows: the spine and `int_students__student_enrollments` share Miami's
   exit dates (the +1 day lives only in
   `int_students__student_enrollment_union`). Covered by the Task 3 comparison
   per region.
5. Stints edited after the spine's 01:00 rebuild: rows for those students may
   differ. Expected; name each one in the proof.

---

### Task 1: Roster reads the domain enrollment model

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__dibels_participation_roster.sql`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__dibels_participation_roster.yml`

**Interfaces:**

- Produces: the roster's columns and grain are unchanged.

- [ ] **Step 1: Cherry-pick the parked commit**

Run: `git -C <worktree> cherry-pick -n 5a49eb67c3` Expected: applies clean
(`main` has not touched either file since). If it conflicts, port the `students`
CTE and the description paragraph by hand.

- [ ] **Step 2: Apply the #6475 review findings that touch this file**

- Rename the `students` CTE's enrollment alias from `e` to `se`; `e` is already
  used for `expected_tests` in a later CTE.
- Leave the join without `_dbt_source_project` (A10). It matches the spine's
  join, `int_amplify__benchmark_student_summary` keys on `student_number`, and
  adding it changes behavior. Charlie's call to override.
- Leave the uniqueness test as is. It partitions on the grain the `rn = 1` pick
  enforces, so it guards the pick's partition, not the data; changing it is
  outside this PR.

- [ ] **Step 3: Compile**

Run:
`uv run dbt compile --select int_students__dibels_participation_roster --project-dir src/dbt/kipptaf 2>&1 | tail -n 5`
Expected: no error; compiled SQL has no `int_extracts__` reference
(`rg -c int_extracts__ <compiled path>` prints nothing).

### Task 2: Benchmark intermediate reads the domain enrollment model

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__benchmark_expected_tests.sql:2-19`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__benchmark_expected_tests.yml`
  (description only, where it names the spine)

**Interfaces:**

- Produces: the `enrollments` CTE keeps its 9 output columns and names
  (`academic_year, student_number, _dbt_source_project, entrydate, exitdate, region, schoolid, school, grade_level`),
  so nothing below it changes.

- [ ] **Step 1: Swap the `enrollments` CTE**

`from {{ ref("int_students__student_enrollments") }}`, with
`school_abbreviation as school`. Filters: `is_self_contained is not true`,
`not is_out_of_district`, `enroll_status in (0, 2, 3)`. Drop the
`iready_subject = 'Reading'` filter: on the spine it only picks 1 of the 2
subject rows per stint.

- [ ] **Step 2: Update the yml description** where it says enrollment comes from
      `int_extracts__student_enrollments_subjects`.

- [ ] **Step 3: Compile**

Run:
`uv run dbt compile --select int_assessments__benchmark_expected_tests --project-dir src/dbt/kipptaf 2>&1 | tail -n 5`
Expected: no error; no `int_extracts__` in the compiled SQL.

### Task 3: Build and prove against prod

- [ ] **Step 1: Build**

Run the Global Constraints build command `2>&1 | tail -n 30`. Expected: all
models and tests pass (warn tests at their prod counts).

- [ ] **Step 2: Compare the dashboard, 1 query per side**

Against the prod relation (its dataset from the prod manifest), then the dev
relation:

```sql
select
    academic_year,
    model_type,
    region,
    count(*) as n_rows,
    sum(cast(farm_fingerprint(to_json_string(t)) as bignumeric)) as fp,
from `<relation>` as t
group by academic_year, model_type, region
```

Expected: every group matches. For any group that differs, list the differing
students (query each side for that group's `student_number`, fingerprint per
row) and name a cause for each: a stint edited after 01:00, or the known
arbitrary `actual_row_count` pick (_Known issues_ in the reference doc).

- [ ] **Step 3: Compare `int_assessments__benchmark_expected_tests` the same
      way**, grouped by `academic_year, region, admin_season`.

Expected: matches, or every difference named as in Step 2.

- [ ] **Step 4: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "refactor(dbt): read DIBELS enrollment from the domain model"
```

Body: what moved, and the proof result (counts only, no IDs). `Refs #6473`.

### Task 4: Reference doc and skill

**Files:**

- Modify: `docs/models/dibels-dashboard-data-model.md`
- Modify: `.claude/skills/dibels-dashboard/references/model-architecture.md`

- [ ] **Step 1: Port commit `3d76b52207` by hand.** It conflicts with `main`.
      Read it with `git show 3d76b52207`, and carry its option-A wording into
      the current files: the roster and the Benchmark intermediate read
      enrollment live.

- [ ] **Step 2: Apply the 3 doc findings from #6475**

- The reference doc's _Worth knowing_ bullet on the roster: a stint edited after
  the dashboard's refresh can leave a row without a round status and without PM
  verdicts.
- The skill: the roster inlines the enrollment view, so a query with 2
  references to the dashboard model no longer plans. Compare with 1 query per
  side.
- `model-architecture.md`: drop "the marts read the criteria models"; no mart
  does yet.

- [ ] **Step 3: Lint**

Run:
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <the 2 files and both .sql/.yml from Tasks 1-2> </dev/null 2>&1 | tail -n 20`
Expected: only formatting findings (the commit hook fixes those).

- [ ] **Step 4: Commit**

```bash
git -C <worktree> add -u
git -C <worktree> commit -m "docs(dbt): DIBELS roster and Benchmark intermediate read enrollment live"
```

### Task 5: Pull request

- [ ] **Step 1: Push and open the PR** from `.github/pull_request_template.md`.
      Plain-language summary; the proof table from Task 3 (counts, `<10` for
      small cells); `Closes #6475`, `Refs #6473`.

- [ ] **Step 2: Watch CI and process `claude-review`** per `pr-ci-review`.
