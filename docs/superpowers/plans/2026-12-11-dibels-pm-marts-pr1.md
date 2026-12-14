# DIBELS PM marts, PR 1: expectation grain and Benchmark relabel

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prepare the assessment marts for PM rows without adding any: put the
expectation level (`response_type_code`) in the enrollment-scoped bridge grain,
give every DIBELS administration a `test_type`, and move DIBELS Benchmark
measure standards from `group` to `standard`.

**Architecture:** dbt changes in `src/dbt/kipptaf` (1 intermediate union, 1
scores intermediate, 2 dims, 2 bridges, 1 fact) plus the Cube joins between
scores and expectations. Every key change ships with its consumers in this PR.
No PM data lands here; PRs 2 and 3 get their own plans.

**Tech Stack:** dbt (BigQuery), Cube YAML, pytest for Cube schema tests.

**Spec:** `docs/superpowers/specs/2026-12-11-dibels-pm-marts-design.md`

## Global Constraints

- Branch: `cbini/feat/claude-dibels-pm-expectation-grain`, cut from the head of
  `cbini/feat/claude-dibels-pm-marts` (so the spec and this plan land with PR
  1), PR base `main`, body says `Refs #6625`. Never `Closes`.
- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-dibels-pm-expectation-grain`.
  Use `git -C <worktree>` and absolute paths on every call.
- `test_type` values: `'Benchmark'` on every DIBELS Benchmark row. Literal,
  capitalized as written.
- `response_type_code` on the bridge: null on every row in this PR.
- Keys hash only through their macro (A7): `assessment_administration_key(...)`,
  `assessment_key(...)`.
- Mart and `rpt_` tests are `severity: error`. No `relationships` tests on
  marts.
- No student values in commits, PR text or comments. Counts under 10 read `<10`.
- Local builds: `uv run dbt ... --project-dir <worktree>/src/dbt/kipptaf`,
  `--target dev --defer --favor-state --state <abs prod manifest dir>`; invoke
  the `dbt-local-dev` skill before the first build.

## Review Focus

1. A DIBELS administration key hashed in one model but not another: every score,
   bridge and goal row must still find its `dim_assessment_administrations` row
   (Task 1, Step 5 query).
2. The expectations cube's `round_status`, `count_tested`,
   `count_round_incomplete` and `count_not_tested`: they count every score row
   of a test through the reverse join, so a test-level expectation must keep
   reaching measure-standard scores (Task 3, Step 4 and Task 4).
3. DDI goal measures on slices that include `overall` rows must not move (Task
   4).
4. A DIBELS score row whose key or `response_type_code` changes would duplicate
   or orphan; `assessment_score_key` does not hash `response_type`, so the
   relabel must leave it unchanged (Task 2, Step 4).
5. Contract-enforced consumers of the changed models: the bridge's contract and
   any `select *` reader (Task 3, Step 2 grep).

---

### Task 0: Branch and worktree

- [ ] **Step 1: Create the branch and worktree**

```bash
git -C /workspaces/teamster/.claude/worktrees/cbini/feat/claude-dibels-pm-marts fetch -q origin
git -C /workspaces/teamster worktree add -b cbini/feat/claude-dibels-pm-expectation-grain \
  /workspaces/teamster/.claude/worktrees/cbini/feat/claude-dibels-pm-expectation-grain \
  cbini/feat/claude-dibels-pm-marts
git -C /workspaces/teamster/.claude/worktrees/cbini/feat/claude-dibels-pm-expectation-grain branch --unset-upstream
```

- [ ] **Step 2: Install dbt packages**

Run:
`uv run dbt deps --project-dir /workspaces/teamster/.claude/worktrees/cbini/feat/claude-dibels-pm-expectation-grain/src/dbt/kipptaf`
Expected: packages installed, exit 0.

### Task 1: `test_type = 'Benchmark'` on DIBELS administrations

All paths below are under `src/dbt/kipptaf/models/`.

**Files:**

- Modify: `marts/dimensions/dim_assessment_administrations.sql` (the
  `dibels_administrations` CTE, `cast(null as string) as test_type`)
- Modify: `marts/dimensions/dim_assessments.sql` (the `dibels_assessments` CTE,
  `cast(null as string) as test_type`)
- Modify: `assessments/intermediate/int_assessments__benchmark_scores.sql` (add
  a `test_type` column to all 3 branches and the final select)
- Modify: `marts/facts/fct_assessment_scores_enrollment_scoped.sql` (carry
  `test_type` through `benchmark_scores`, `star_scores`, `iready_domain_scores`
  and `vendor_all`; the vendor branch's administration key)
- Modify: `assessments/intermediate/int_assessments__expected_tests_union.sql`
  and its properties yml (new `admin_test_type` column)
- Modify: `marts/bridges/bridge_assessment_expectations_enrollment_scoped.sql`,
  `marts/bridges/bridge_assessment_expectations_student_scoped.sql` (8th macro
  argument)
- Modify: `marts/dimensions/dim_assessment_goals.sql` (8th argument of the
  administration key)
- Modify: the properties yml of each changed intermediate (new column entries)

**Interfaces:**

- Produces: `int_assessments__benchmark_scores.test_type` (string; `'Benchmark'`
  on `score_source = 'dibels'`, null otherwise).
- Produces: `int_assessments__expected_tests_union.admin_test_type` (string;
  `'Benchmark'` on the `dibels` branch, null on `internal` and `state`). It
  replaces "the 8th always null" in the model description: the admin columns are
  now all 8 macro inputs.

- [ ] **Step 1: Set the literals.** `'Benchmark' as test_type` in
      `dibels_administrations` and `dibels_assessments`; `'Benchmark'` as the
      8th argument in `dim_assessment_goals`' `assessment_administration_key`
      call.

- [ ] **Step 2: Carry `test_type` through the scores.** Add `test_type` to
      `int_assessments__benchmark_scores` (`'Benchmark'` in the DIBELS branch,
      `cast(null as string)` in iReady and STAR), and through the fact's vendor
      CTEs. Replace the vendor branch's hand-rolled
      `dbt_utils.generate_surrogate_key([...])` administration key with
      `assessment_administration_key("va.score_source", "va.module_code", "null", "va.academic_year", "va._dbt_source_project", "va.administration_period", "null", "va.test_type")`.
      The macro hashes the same 8 inputs in the same order, so iReady and STAR
      keys do not move.

- [ ] **Step 3: Carry it through the union and bridges.** Add `admin_test_type`
      after `admin_source_assessment_id` in all 3 union branches, and to the
      union's uniqueness test column list. Both bridges pass `"admin_test_type"`
      instead of `"null"` as the 8th argument.

- [ ] **Step 4: Build.**

Run:
`uv run dbt build --select int_assessments__benchmark_scores int_assessments__expected_tests_union dim_assessment_administrations dim_assessments dim_assessment_goals bridge_assessment_expectations_enrollment_scoped bridge_assessment_expectations_student_scoped fct_assessment_scores_enrollment_scoped --project-dir <worktree>/src/dbt/kipptaf --target dev --defer --favor-state --state <abs prod manifest dir> 2>&1 | tail -n 30`
Expected: all models and tests PASS, including every unit test.

- [ ] **Step 5: Prove no key orphaned.** Against the dev schema, count DIBELS
      rows whose administration key has no `dim_assessment_administrations` row,
      in the fact, both bridges and the goals dim.

```sql
select 'fct' as src, count(*) as n_orphan
from <dev>.fct_assessment_scores_enrollment_scoped as f
left join <dev>.dim_assessment_administrations as d
  using (assessment_administration_key)
where d.assessment_administration_key is null
union all
select 'bridge_enr', count(*)
from <dev>.bridge_assessment_expectations_enrollment_scoped as b
left join <dev>.dim_assessment_administrations as d
  using (assessment_administration_key)
where d.assessment_administration_key is null
-- repeat for bridge_assessment_expectations_student_scoped and
-- dim_assessment_goals (non-null keys only)
```

Expected: each count equals prod's count for the same query (orphans that
predate this PR stay; none are added). Also: every DIBELS row of
`dim_assessment_administrations` has `test_type = 'Benchmark'`.

- [ ] **Step 6: Commit**
      `feat(dbt): give DIBELS administrations a Benchmark test type` with
      `Refs #6625`.

### Task 2: DIBELS Benchmark measure standards move to `standard`

**Files:**

- Modify: `assessments/intermediate/int_assessments__benchmark_scores.sql`
  (`if(measure_standard = 'Composite', 'overall', 'group')` becomes
  `'standard'`)
- Modify:
  `assessments/intermediate/properties/int_assessments__benchmark_scores.yml`
  (unit test; `response_type` description)
- Modify: `marts/facts/fct_assessment_scores_enrollment_scoped.sql` (the comment
  above `benchmark_scores`)
- Modify: `marts/facts/properties/fct_assessment_scores_enrollment_scoped.yml`
  (`response_type`, `response_type_code`, `response_type_description`
  descriptions that say DIBELS rows are `group`)
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_scores.yml`
  (descriptions that say "DIBELS group rows", around lines 216, 242, 260, 276)
  and their `TWINS` entries in `tests/cube/test_cube_schema.py`

- [ ] **Step 1: Write the failing unit test** on
      `int_assessments__benchmark_scores`,
      `int_assessments__benchmark_scores__dibels_measure_standard_is_standard`:
      a DIBELS Composite row and a DIBELS `Reading Fluency (ORF)` row in, and
      expect `response_type` `overall` and `standard`, `response_type_code` null
      and `Reading Fluency (ORF)`. Mock the iReady and STAR inputs empty
      (`format: sql`, `where false`).

- [ ] **Step 2: Run it, expect FAIL** (`group` returned).

Run:
`uv run dbt test --select int_assessments__benchmark_scores,test_type:unit --project-dir <worktree>/src/dbt/kipptaf --target dev --defer --favor-state --state <abs prod manifest dir>`

- [ ] **Step 3: Change the literal and every description** that names DIBELS
      `group` rows. Cube descriptions that twin a dbt column change on both
      sides.

- [ ] **Step 4: Build and check the relabel.**

Run: the Task 1 build command plus the unit test. Expected: PASS. Then on dev vs
prod: DIBELS fact rows by `response_type` show the prod `group` count now under
`standard`, the same `overall` count, and the same total and the same set of
`assessment_score_key` values.

- [ ] **Step 5: Cube schema tests.**

Run: `npm ci --prefix <worktree>/src/cube` (once), then
`uv run pytest <worktree>/tests/cube/test_cube_schema.py -q 2>&1 | tail -n 15`
Expected: pass, 0 skipped.

- [ ] **Step 6: Commit**
      `feat(dbt): report DIBELS Benchmark measure standards as standard rows`
      with `Refs #6625`.

### Task 3: `response_type_code` in the expectation bridge grain

**Files:**

- Modify: `assessments/intermediate/int_assessments__expected_tests_union.sql`
  and properties yml (`cast(null as string) as response_type_code` in all 3
  branches; add to the uniqueness test; description)
- Modify: `marts/bridges/bridge_assessment_expectations_enrollment_scoped.sql`
  and properties yml (select `response_type_code`; hash it into
  `assessment_expectation_key`; contract column; unit test fixture and expect;
  model and key descriptions)
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_scores.yml` (the
  `student_assessment_expectations` join)
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_expectations.yml`
  (the `student_assessment_scores` join; `assessment_expectation_key`
  description)

**Interfaces:**

- Produces:
  `bridge_assessment_expectations_enrollment_scoped.response_type_code` (string,
  null = the expectation covers the whole test).
- Produces: `assessment_expectation_key` =
  `generate_surrogate_key(["student_section_enrollment_key", "assessment_administration_key", "response_type_code"])`.

- [ ] **Step 1: Update the bridge unit test first.** Add
      `cast(null as string) as response_type_code` to the fixture and assert
      `response_type_code: null` on both expected rows. Run it; expect FAIL
      (column missing).

- [ ] **Step 2: Add the column** to the union and the bridge, and the key input.
      Before building, grep for contract-enforced `select *` readers of either
      model
      (`rg -n "bridge_assessment_expectations_enrollment_scoped|int_assessments__expected_tests_union" src/dbt`);
      expect none outside the marts.

- [ ] **Step 3: Change the scores-to-expectations join** in
      `student_assessment_scores.yml`. Add, to the existing 2 key predicates:

```yaml
AND {student_assessment_expectations}.response_type_code IS NOT DISTINCT FROM
{CUBE}.response_type_code
```

Keep `relationship: many_to_one`. Update the join's comment: a score row reaches
the expectation set at its own level, and a row whose level has no expectation
reaches none.

- [ ] **Step 4: Change the expectations-to-scores join** in
      `student_assessment_expectations.yml`. A whole-test expectation keeps
      reaching every score of the test, so `round_status` and its counts do not
      move:

```yaml
AND ({CUBE}.response_type_code IS NULL OR {CUBE}.response_type_code =
{student_assessment_scores}.response_type_code)
```

Keep `relationship: one_to_many`. Update `assessment_expectation_key`'s
description to name the 3 inputs; twin it if it is registered.

- [ ] **Step 5: Build and test.**

Run: the Task 1 build command, then the Cube schema tests from Task 2, Step 5.
Expected: PASS; the bridge's row count and `unique` hold; every
`response_type_code` is null.

- [ ] **Step 6: Commit**
      `feat(dbt): add the expectation level to the expectation bridge grain`
      with `Refs #6625`.

### Task 4: Prove the anti-goals

No code. Queries against prod (before) and the dev build (after), saved with
results to the session scratchpad, aggregate counts only.

- [ ] **Step 1: DIBELS expectation counts.** Per region, academic year and
      window, for the current and prior year: expected, tested (a Composite
      score), round incomplete (a score but no Composite) and not tested,
      computed the way the expectations cube does (bridge joined to scores on
      section and administration, with the Task 3 Step 4 predicate on the after
      side). Expected: identical.

- [ ] **Step 2: Goals reached from `overall` rows.** Per family, count score
      rows with `response_type = 'overall'` whose expectation (Task 3 Step 3
      predicate) carries a non-null `assessment_goal_key`, and the distinct goal
      values reached (`grade_goal_differentiated`, `school_goal`, DIBELS
      students-needed counts). Expected: identical.

- [ ] **Step 3: List what stops reaching a goal.** Per family and
      `response_type`, count non-`overall` score rows that reached a goal key
      before and reach none after. Then grep `src/cube/model` for any member or
      view filter that limits goal measures to `standard` or `group` rows, and
      list the Literacy Dashboard and DDI Suite sheets on Cube that do (ask
      Cristina in the PR if unsure). Expected: the counts are the intended
      change; no listed member returns a different value on a slice that
      includes `overall` rows.

- [ ] **Step 4: Record the numbers** in the PR body's verification section
      (aggregates only).

### Task 5: Docs, skill, lint, PR

**Files:**

- Modify: `docs/models/dibels-dashboard-data-model.md` (_The DIBELS marts_:
  Benchmark measure standards are `standard` rows; DIBELS administrations carry
  `test_type`; the bridge grain names the expectation level)
- Modify: `.claude/skills/dibels-dashboard/` (only where it states the old
  `group` label or the old bridge grain;
  `rg -n "group|test_type|bridge_assessment_expectations" .claude/skills/dibels-dashboard`)

- [ ] **Step 1: Update both documents.** Per the skill's rule, ask before the
      push: "We need to update the skill and ref doc — do you authorize the
      update checks?" only if a T&L decision changed; this PR changes structure
      only, so keep both accurate and push.

- [ ] **Step 2: Lint changed SQL, YAML and markdown.**

Run:
`/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed files> </dev/null`
with cwd in the worktree. Expected: no lint findings (formatting is the hook's).

- [ ] **Step 3: Commit, push, open the PR** against `main` from
      `.github/pull_request_template.md`, `Refs #6625`, listing the 3 breaking
      changes (bridge key, DIBELS administration and assessment keys, the
      `group` to `standard` relabel) and Task 4's numbers.

- [ ] **Step 4: Watch CI and process `claude-review`** per `pr-ci-review`.
