# DIBELS progress monitoring at probe grain — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the PM half of `int_assessments__dibels_all_assessments` 1 row
per published probe with both methods' columns, replace the 2 met-criteria
models with `int_assessments__dibels_pm_results_union`, and leave every
dashboard and roster number unchanged.

**Architecture:** The Amplify source `int_` absorbs the aimline columns. The
domain model stops filtering PM rows and carries a calendar round, both
eligibility columns and a ranked pick column. Each reader applies its method's
gate (pick, round, eligibility, expected list); the new union model stacks the 2
methods' round logic unchanged.

**Tech stack:** dbt 1.x on BigQuery, kipptaf project; verification through the
BigQuery MCP (`execute_sql_readonly`).

**Spec:** `docs/superpowers/specs/2026-12-07-dibels-pm-probe-grain-design.md`
(read it first; this plan argues from it).

**Worktree:**
`/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-dibels-aimline-expected-tests`.
Run every `git` with `git -C <worktree>`, every dbt command as `uv run dbt ...`
from `<worktree>/src/dbt/kipptaf`, and open dbt files with the Read tool. Invoke
the `dibels-dashboard` and `dbt-local-dev` skills before the first edit and the
first build.

## Global constraints

- No reported number changes: dashboard, roster, expected-tests and each
  method's round results equal their baselines.
- What "met" means is academics'. Copy each met-criteria model's logic into its
  branch unchanged; do not "fix" a rule.
- Retire by disabling (`config: enabled: false`), never by deleting.
- Trajectory columns stay. Disabled topline models are not touched.
- PM rows in `all_assessments` carry `model_type = 'PM'`; Benchmark rows keep
  `'BM'`.
- The method gate (spec section 4) reads the probe row's own
  `overall_probe_eligible` / `overall_aimline_composite_level`, never the
  roster's `eligibility_key`.
- Rules: A3–A5, S1–S20 (`.claude/rules/dbt-architecture.md`,
  `.claude/rules/dbt-sql.md`), YAML conventions (`.claude/rules/dbt-yaml.md`).
- Lint every touched SQL/YAML/markdown file with
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
  from inside the worktree before each commit.
- Do not push. The DIBELS skill requires asking Charlie before every push.

## Verification method

All comparisons run against live prod or a same-day fingerprint, so source
refreshes do not create false differences.

- **Live compare** (prod relation is a view over prod tables, and the branch's
  code for it equals `main`'s): `all_assessments`, both met-criteria models, the
  roster. Prod `rpt_tableau__dibels_dashboard` is also a live baseline once Task
  0 step 3 shows the branch dashboard equals it. A live compare passes when both
  `select count(*) from (new except distinct old)` and the reverse return 0, and
  `count(*)` is equal.
- **Fingerprint** (no prod relation): the 2 expected-tests intermediates.
  `select count(*) as n, bit_xor(farm_fingerprint(to_json_string(t))) as fp from <relation> as t`.
  Take the baseline in Task 0 and compare the same day; if Amplify data has
  refreshed since, rebuild the baseline from a throwaway worktree at commit
  `a8b31490d1` and re-take it.
- Dev relations live in `zz_<GITHUB_USER>_kipptaf_<schema>` (dbt prints the
  name). Prod: `kipptaf_amplify`, `kipptaf_assessments`, `kipptaf_students`,
  `kipptaf_tableau`.

## Review focus

1. Off-grade probes and probes with no Benchmark match: must never reach a
   reader. Pinned in Task 3 step 5 (gated counts equal today's per-method rows).
2. Probes with no round (`After EOY`, AY2022–AY2024): stay in `all_assessments`
   with null round and reach no reader. Pinned in Task 3 step 5 (null-round rows
   counted, absent downstream).
3. A probe expected by both methods: 1 row in `all_assessments`, 1 row per
   method in `int_assessments__dibels_pm_results_union`. Pinned in Task 3 step 5
   (uniqueness tests at both grains).
4. Tied probes (same day and score): the pick is deterministic
   (`probe_number desc` last). Pinned in Task 3 step 5 (tie re-run stability: 2
   builds, identical fingerprints).
5. AY2022–AY2024 API probes: aimline columns null, nothing downstream changes.
   Pinned in Task 1 step 4.

---

### Task 0: Baselines

**Files:** none changed. Ledger:
`/tmp/claude-1000/s/941819957583/scratchpad/pm-probe-grain-ledger.md`.

**Interfaces:** Produces the baseline fingerprints Tasks 2–4 compare against.

- [ ] **Step 1:** Build the pre-change expected-tests models in dev:
      `uv run dbt build --select int_assessments__dibels_internal_expected_tests int_assessments__dibels_aimline_expected_tests rpt_tableau__dibels_dashboard`.
      Expected: PASS (the dashboard's singular tests included).
- [ ] **Step 2:** Record `n` and `fp` for both expected-tests dev tables, plus
      the date, in the ledger.
- [ ] **Step 3:** Confirm the live baselines hold before any change: the dev
      dashboard equals prod `kipptaf_tableau.rpt_tableau__dibels_dashboard`
      (live compare). Expected: 0 / 0. If not 0, stop and report: the branch
      already differs from prod, and every later dashboard check needs a
      fingerprint baseline instead.

### Task 1: Merge the Amplify PM intermediates

**Files:**

- Modify:
  `src/dbt/kipptaf/models/amplify/mclass/intermediate/int_amplify__mclass__pm_student_summary.sql`
- Modify:
  `.../intermediate/properties/int_amplify__mclass__pm_student_summary.yml`
- Modify (disable):
  `.../intermediate/properties/int_amplify__mclass__pm_student_summary_aimline.yml`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__dibels_all_assessments.sql`
  (aimline branch ref only)

**Interfaces:** Produces 3 new columns on
`int_amplify__mclass__pm_student_summary`: `aimline_status` (string),
`aimline_value_by_date` (numeric), `aimline_season_student_goal` (the aimline
file's `goal`). Every existing column, its grain and its collision filter stay.

- [ ] **Step 1: Implement.** Left join
      `stg_amplify__mclass__sftp__pm_student_summary_aimline` on the raw id and
      the probe key, keeping `_aimline`'s collision guard
      (`n_aimline_collisions = 1`) and its coalesce comment. Coalesce
      `aimline_status` and `aimline_value_by_date` with the base file's own
      columns (null on API rows). Point the aimline branch of `all_assessments`
      at the merged model. Disable the `_aimline` model.
- [ ] **Step 2:**
      `uv run dbt build --select int_amplify__mclass__pm_student_summary+1` →
      PASS.
- [ ] **Step 3:** Live compare the dev merged model, minus the 3 new columns,
      with prod `int_amplify__mclass__pm_student_summary` → 0 / 0.
- [ ] **Step 4:** Compare the dev merged model on AY2025–AY2026 (probe key plus
      the 3 aimline columns) with prod `_aimline` → 0 / 0; and
      `countif(aimline_status is not null)` for AY2022–AY2024 → 0.
- [ ] **Step 5:** Live compare dev `all_assessments` with prod → 0 / 0.
- [ ] **Step 6:** Lint, then commit:
      `refactor(dbt): carry the aimline columns on the Amplify PM model`.

### Task 2: `int_assessments__dibels_pm_results_union` on today's rows

**Files:**

- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__dibels_pm_results_union.sql`
- Create:
  `.../intermediate/properties/int_assessments__dibels_pm_results_union.yml`
- Modify (disable): `int_assessments__dibels_pm_met_criteria.yml`,
  `int_assessments__dibels_pm_met_criteria_aimline.yml`
- Modify: both expected-tests `.sql` (the `pm` join only)

**Interfaces:**

- Consumes: `all_assessments` PM rows as they are today (`model_type`
  `'Internal'` / `'Aimline'`).
- Produces: `int_assessments__dibels_pm_results_union`, grain
  `academic_year, student_number, admin_season, round_number, measure_standard, model_type`;
  columns = the union of both met-criteria models' output columns plus
  `model_type`, in 1 order, nulls padded per S17. Each column's description says
  which method fills it.

- [ ] **Step 1: Write the test.** In the new yml,
      `dbt_utils.unique_combination_of_columns` on the grain above,
      `severity: error`; `accepted_values` on `model_type`:
      `['Internal', 'Aimline']`.
- [ ] **Step 2: Implement.** 2 branches, `union all`: the internal branch is
      `int_assessments__dibels_pm_met_criteria.sql`'s CTE chain verbatim, the
      aimline branch is `_aimline`'s verbatim, each ending in its own final CTE;
      window partitions unchanged. Point the expected-tests `pm` joins at the
      new model with `pm.model_type = 'Internal'` / `'Aimline'`. Disable both
      met-criteria models.
- [ ] **Step 3:**
      `uv run dbt build --select int_assessments__dibels_pm_results_union+` →
      PASS.
- [ ] **Step 4:** Live compare: new model `where model_type = 'Internal'`,
      projected to the internal model's columns, vs prod
      `int_assessments__dibels_pm_met_criteria` → 0 / 0; the same for aimline.
- [ ] **Step 5:** Fingerprint both expected-tests dev tables → equal to Task 0.
      Live compare the dev dashboard with prod → 0 / 0.
- [ ] **Step 6:** Lint, commit:
      `refactor(dbt): one DIBELS PM results model for both methods`.

### Task 3: PM half of `all_assessments` at probe grain, gates in every reader

**Files:**

- Modify: `int_assessments__dibels_all_assessments.sql` and its yml (grain test,
  `rn_highest` A5 `standard_exempt` hash, PM column descriptions)
- Modify: `int_assessments__dibels_pm_results_union.sql`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__dibels_participation_roster.sql`
- Modify: both expected-tests `.sql` (every `all_assessments` PM join,
  `stint_candidates` included)

**Interfaces:**

- Produces on `all_assessments` PM rows: `model_type = 'PM'`; `round_number`,
  `month_round`, `start_date`, `end_date` (null when no window); a new column
  `overall_aimline_composite_level` (null on Benchmark rows), beside
  `overall_probe_eligible`; `rn_highest` (int64, unfiltered) partitioned by
  `academic_year, student_number, period, assessment_grade_int, round_number, measure_standard`,
  ordered `measure_standard_score desc, client_date desc, probe_number desc`;
  `actual_row_count` null.
- The method gate, used verbatim in every reader (spec section 4):
  - internal: `rn_highest = 1`, `round_number is not null`,
    `overall_probe_eligible = 'Yes'`, inner join to the PM rows of
    `int_google_sheets__dibels_expected_assessments` (`assessment_include` and
    `pm_goal_include` null) on year, region, grade, season, round and measure.
  - aimline: `rn_highest = 1`, `round_number is not null`, inner join to
    `int_google_sheets__dibels__expected_assessments_by_levels` (same include
    filters) on year, region, grade, season, round, measure and
    `measure_standard_level = overall_aimline_composite_level`.

- [ ] **Step 1: Update the grain test.** The `all_assessments` uniqueness test
      covers Benchmark rows as today and PM rows at the Amplify probe key
      (student, school year, PM period, measure, probe number, device date,
      assessment grade). Keep `severity: error`.
- [ ] **Step 2: Implement `all_assessments`.** 1 PM branch from the merged
      Amplify model; left join the round windows (1 sheet's PM rows, `distinct`
      annotated per S12, or the by-levels sheet — the spec leaves the choice) on
      year, region, grade, season and
      `device_date between start_date and end_date`; left join
      `int_assessments__dibels_benchmark_student_summary` as today
      (`rn_pm_eligibility = 1`, grade match, `period != 'EOY'`, season); no
      `where` on PM rows. Re-pin the A5 hash the layer check prints.
- [ ] **Step 3: Implement the readers.** Each branch of the results union reads
      PM rows through its method gate; the aimline branch's
      `measure_standard_level` comes from `overall_aimline_composite_level`. The
      roster computes each method's `actual_row_count` per student and round
      from gated rows and keeps its `'Internal'` / `'Aimline'` / `'BM'` keys.
      Every expected-tests `all_assessments` PM join swaps `a.model_type = ...`
      for its method gate.
- [ ] **Step 4:**
      `uv run dbt build --select int_assessments__dibels_all_assessments+` →
      PASS (all 22 readers rebuild; Benchmark readers must pass untouched).
- [ ] **Step 5: Verify.**
  - Dev `all_assessments` Benchmark rows vs prod → 0 / 0.
  - Each method gate over dev PM rows, projected to prod's PM columns, vs prod
    PM rows `where model_type = <method>` → 0 / 0. If a tie moved the pick,
    rerun without `probe_number`, `total_number_of_probes`, `sync_date`, and
    record the row count in the ledger.
  - Dev PM rows with null `round_number`: count > 0 and recorded; none appear in
    the results union.
  - Results union per method vs prod met-criteria views → 0 / 0.
  - Roster vs prod → 0 / 0.
  - Expected-tests fingerprints equal Task 0; dashboard vs prod → 0 / 0.
  - Rebuild `int_assessments__dibels_all_assessments` once more and re-take its
    PM fingerprint → unchanged (pick determinism).
- [ ] **Step 6:** Lint, commit:
      `refactor(dbt): DIBELS PM rows at probe grain, expectations in each reader`.

### Task 4: Docs, sweep, final check

**Files:**

- Modify: yml descriptions that name the 2 met-criteria models or `_aimline`
  (`rg --hidden 'dibels_pm_met_criteria|pm_student_summary_aimline' --glob '*.{sql,yml,md}'`,
  excluding `docs/superpowers/` and the disabled topline models)
- Modify: `docs/models/dibels-dashboard-data-model.md`
- Modify: `.claude/skills/dibels-dashboard/references/model-architecture.md`,
  `diagnosing.md`, `aimline-method.md`, `goal-setting.md`

- [ ] **Step 1:** Rewrite each hit for the new shape: probe-grain PM rows,
      method gates in readers, `int_assessments__dibels_pm_results_union`.
      Record in `diagnosing.md`, dated 2026-12-07: probe and null-round counts
      per AY from Task 3, and the tie-group counts (88 in AY2025, 47 in AY2026).
- [ ] **Step 2:** `uv run dbt parse`, then from the worktree root
      `git diff -U0 origin/main...HEAD > <scratchpad>/pm.diff` and
      `uv run scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratchpad>/pm.diff`
      → no new violations; no `standard-baseline.tsv` line left for a disabled
      model.
- [ ] **Step 3:** Re-run Task 3 step 5 in full → all pass.
- [ ] **Step 4:** Lint, commit: `docs(dbt): describe DIBELS PM at probe grain`.
- [ ] **Step 5:** Stop and ask Charlie the skill's push question before any
      push.
