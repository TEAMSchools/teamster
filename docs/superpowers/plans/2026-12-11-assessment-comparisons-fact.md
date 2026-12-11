# Assessment comparisons fact Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `fct_assessment_comparisons`, a long fact of the city, state, and
neighborhood-school state test results from the comps sheet, and retire
`dim_assessment_comparisons`.

**Architecture:** A domain `int_` in `assessments/` conforms the sheet's test
name and region to the shared assessment type and business unit values, and
drops rows with nothing to compare. The fact reads that `int_`, hashes its keys
through the key macros, and keeps the sheet's grain. The old dimension and the
old sheet tab's staging model and source are disabled.

**Tech Stack:** dbt (BigQuery), kipptaf project.

**Spec:** [#6629](https://github.com/TEAMSchools/teamster/issues/6629) and its
owner-decisions comment. Cube work is out of scope
([#6762](https://github.com/TEAMSchools/teamster/issues/6762)).

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-assessment-comparisons`
  (`<wt>` below). Every `git` call uses `git -C <wt>`; every dbt call uses
  `--project-dir <wt>/src/dbt/kipptaf`. Run
  `uv run dbt deps --project-dir <wt>/src/dbt/kipptaf` once, in its own call,
  before the first dbt command.
- The fact stores no KTAF rows (Region, KTAF NJ, KTAF FL).
- Keys go through `assessment_key()` and `region_key()` in
  `macros/entity_keys.sql` (A7). A state test's key is
  `assessment_key(assessment_type, module_code, null, null)`, matching
  `dim_assessments`.
- Mart columns follow R1-R10; every mart column carries
  `config.meta.contains_pii: false` (aggregates and reference keys).
- `models/marts/facts/` defaults tests to `severity: error`; do not repeat it.
- Retire by disabling (`config: enabled: false`), never by deleting or dropping.
- No `select *` in the fact's final select (A9).

## Review Focus

1. A new test name on the sheet (for example a renamed FL test): the
   `assessment_type` case returns null, and a `not_null` test on the `int_`
   fails the build instead of hashing a placeholder key. Test in Task 1.
2. A new region on the sheet: `business_unit_code` returns null, caught the same
   way. Test in Task 1.
3. A sheet row with both `percent_proficient` and `total_students` null:
   dropped, so the fact holds 46 fewer rows than the rpt's sheet rows. Checked
   in Task 3.
4. `ALG01`: the sheet splits the Total row by school level, so `school_level`
   stays in the grain and the key. Checked by the `unique` test in Task 2.
5. State rows repeat per region: the fact's description says their counts do not
   add across regions. Reviewed in Task 2.

---

### Task 1: Domain `int_` that conforms the sheet

**Files:**

- Create:
  `<wt>/src/dbt/kipptaf/models/assessments/intermediate/int_assessments__state_test_comparisons.sql`
- Create:
  `<wt>/src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__state_test_comparisons.yml`

**Interfaces:**

- Consumes: `ref("stg_google_sheets__state_test_comparison_demographics")`.
- Produces, 1 row per `academic_year`, `aligned_test_code`, `school_level`,
  `region`, `comparison_entity`, `comparison_demographic_group`,
  `comparison_demographic_subgroup` (the staging grain): those 7 columns plus
  `assessment_type` (string), `business_unit_code` (string),
  `total_proficient_students` (float64), `total_students` (int64),
  `percent_proficient` (float64).

- [ ] **Step 1: Write the unit test** in the properties yml, `format: sql`
      input, 4 `given` rows and the expected output:
  - NJSLA / ELA05 / Newark / City → `state_nj_njsla`, `TEAM`
  - FAST / MAT03 / Miami / Neighborhood Schools → `state_fl_fast`, `KIPP_MIAMI`
  - subgroup `SE Accommodation` → no row
  - `percent_proficient` and `total_students` both null → no row

- [ ] **Step 2: Run it and see it fail**

  Run:
  `uv run dbt test --select int_assessments__state_test_comparisons,test_type:unit --project-dir <wt>/src/dbt/kipptaf`
  Expected: error, model does not exist.

- [ ] **Step 3: Write the model.** 1 select over the staging model, `where` the
      subgroup is not `SE Accommodation` or `Blank` and not both figures null
      (name that rule `has_figure` in a CTE if S10 requires). Two `case` columns
      with no `else`, so an unknown value is null:
  - `assessment_type` from `assessment_name`: `NJSLA` → `state_nj_njsla`,
    `NJGPA` → `state_nj_njgpa`, `NJSLA Science` → `state_nj_njsla_science`,
    `FAST` → `state_fl_fast`, `FSA` → `state_fl_fsa`, `Science` →
    `state_fl_science`, `EOC` → `state_fl_eoc`.
  - `business_unit_code` from `region`: `Newark` → `TEAM`, `Camden` → `KCNA`,
    `Paterson` → `KPAT`, `Miami` → `KIPP_MIAMI`.

  Properties yml: model and column descriptions;
  `dbt_utils.unique_combination_of_columns` on the 7 grain columns at `error`;
  `not_null` at `error` on `assessment_type` and `business_unit_code`.

- [ ] **Step 4: Build and test**

  Run:
  `uv run dbt build --select int_assessments__state_test_comparisons --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod --project-dir <wt>/src/dbt/kipptaf 2>&1 | tail -n 30`
  Expected: unit test, grain test, and both `not_null` tests pass.

- [ ] **Step 5: Commit** — `feat(dbt): conform the state test comparisons sheet`

### Task 2: `fct_assessment_comparisons`

**Files:**

- Create:
  `<wt>/src/dbt/kipptaf/models/marts/facts/fct_assessment_comparisons.sql`
- Create:
  `<wt>/src/dbt/kipptaf/models/marts/facts/properties/fct_assessment_comparisons.yml`
- Modify: `<wt>/src/dbt/kipptaf/models/exposures/cube.yml:14` (replace the
  `dim_assessment_comparisons` ref with `fct_assessment_comparisons`)

**Interfaces:**

- Consumes: Task 1's `int_assessments__state_test_comparisons`.
- Produces columns, in this order: `assessment_comparison_key`,
  `assessment_key`, `region_key`, `academic_year`, `school_level`,
  `comparison_entity`, `comparison_demographic_group`,
  `comparison_demographic_subgroup`, `total_proficient_students`,
  `total_students`, `percent_proficient`.

- [ ] **Step 1: Write the model.**
  - `assessment_comparison_key`: `generate_surrogate_key` (no macro exists for
    this entity) over `academic_year`, `assessment_type`, `aligned_test_code`,
    `school_level`, `business_unit_code`, `comparison_entity`,
    `comparison_demographic_group`, `comparison_demographic_subgroup`.
  - `assessment_key`:
    `assessment_key("assessment_type", "aligned_test_code", "null", "null")`,
    matching `dim_assessments`' state branches (`source_assessment_id` and
    `test_type` both null; `generate_surrogate_key` hashes a bare null and a
    cast null the same).
  - `region_key`: `region_key("business_unit_code")`.
  - No `discipline`, `assessment_name`, or `grade_range_band`: the first 2 come
    through `assessment_key` (R9); add the third only when a Cube member reads
    it.

- [ ] **Step 2: Write the properties yml.** Contract columns with `data_type`;
      `unique` on `assessment_comparison_key` plus a `primary_key` constraint
      (`warn_unsupported: false`); `foreign_key` constraints to
      `dim_assessments` and `dim_regions` in the view-mart form (view is the
      default materialization). Model description says: 1 row per published
      result for a comparison population, State rows repeat once per region so
      counts do not add across regions, and `percent_proficient` is the
      published percent, the only figure on rows with no counts. Every column
      gets a description and `contains_pii: false`.

- [ ] **Step 3: Build and test**

  Run:
  `uv run dbt build --select fct_assessment_comparisons --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod --project-dir <wt>/src/dbt/kipptaf 2>&1 | tail -n 30`
  Expected: contract and `unique` pass.

- [ ] **Step 4: Check the FKs resolve.** BigQuery MCP on the dev relation: every
      `assessment_key` matches a `kipptaf_marts.dim_assessments` row and every
      `region_key` matches a `kipptaf_marts.dim_regions` row. Expected: 0
      orphans for each.

- [ ] **Step 5: Commit** — `feat(dbt): add fct_assessment_comparisons`

### Task 3: Retire the old models and reconcile

**Files:**

- Modify:
  `<wt>/src/dbt/kipptaf/models/marts/dimensions/properties/dim_assessment_comparisons.yml`
  (`config: enabled: false`)
- Modify:
  `<wt>/src/dbt/kipptaf/models/google/sheets/staging/properties/stg_google_sheets__state_test_comparison.yml`
  (`config: enabled: false`)
- Modify: `<wt>/src/dbt/kipptaf/models/google/sheets/sources-external.yml:66`
  (`enabled: false` under the `src_google_sheets__state_test_comparison` entry's
  `config:`)
- Modify: `<wt>/src/dbt/kipptaf/standard-baseline.tsv:42` (delete the line)

- [ ] **Step 1: Make the 4 edits.** Leave both `.sql` files in place.

- [ ] **Step 2: Parse and run the layer check**

  Run:
  `uv run dbt parse --no-partial-parse --project-dir <wt>/src/dbt/kipptaf 2>&1 | tail -n 5`
  then
  `VIRTUAL_ENV= uv --directory <wt> run python <wt>/scripts/check_dbt_standard.py --project-dir <wt>/src/dbt/kipptaf 2>&1 | tail -n 20`
  Expected: parse succeeds; the layer check reports no new violation and no
  stale baseline line.

- [ ] **Step 3: Reconcile with the rpt.** BigQuery MCP: full outer compare of
      the dev fact (joined back to region and test code) against
      `kipptaf_extracts.rpt_tableau__state_assessments_dashboard_comps` where
      `comparison_entity in ('City', 'State', 'Neighborhood Schools')`, on the 7
      grain columns plus `total_students` and `percent_proficient`. Expected:
      the rpt has 9,092 such rows and the fact has 9,046; the 46 rpt rows with
      no match are exactly the rows with both figures null; every matched row
      agrees.

- [ ] **Step 4: Lint**

  Run, with cwd `<wt>`:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <every file the branch touched: the 4 new model files, cube.yml, the 2 disabled properties files, sources-external.yml, and this plan> </dev/null`
  Expected: no findings.

- [ ] **Step 5: Commit** — `feat(dbt): retire dim_assessment_comparisons`
