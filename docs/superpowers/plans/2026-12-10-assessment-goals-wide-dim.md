# One Home for Assessment Goals Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every assessment goal lives in `dim_assessment_goals` at the goal
sheets' grain, with the DDI module rule applied in dbt; `fct_assessment_goals`
and `dim_assessment_module_goal_rules` retire.

**Architecture:** A new domain `int_assessments__goals` builds 3 scopes of goal
rows (state, internal, DIBELS) from the existing goal intermediates and sheets.
`dim_assessment_goals` reads it and hashes the key through an extended
`assessment_goal_key` macro. The scores fact re-derives the same key by joining
the int on natural columns. Cube reads goal columns directly; the module-rule
join disappears.

**Tech Stack:** dbt (BigQuery), Cube 1.8.37 YAML, pytest (`tests/cube/`).

**Spec:** `docs/superpowers/specs/2026-12-09-assessment-goals-fact-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-goals-fact-widen`,
  branch `cbini/feat/claude-goals-fact-widen` (linked to #6627). Every path
  below is relative to it; use `git -C <worktree>`.
- `uv run` for every `dbt`/`python` call. Local builds follow the
  `dbt-local-dev` skill (`--target dev`, `--defer --favor-state`); no
  `--target staging` or `--target prod` writes.
- Retiring a model is `config: enabled: false`, never a delete.
- Marts tests are `severity: error`; a new error test lands only after it
  returns 0 rows on the dev build.
- Table marts carry no FK constraints: FK edges go in
  `columns[].config.meta.foreign_key` (`marts/CLAUDE.md`).
- Keys hash only through the macro (A7). The fact and dim must pass identical
  inputs (`marts/CLAUDE.md`, _Hash-change discipline_).
- Cube: cubes `public: false`; one-column member descriptions twin the dbt
  column description and register in `TWINS` in
  `tests/cube/test_cube_schema.py`. Run `npm ci` in `src/cube` once, then
  `uv run pytest tests/cube/`, and confirm nothing skipped.
- Before each push:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
  from inside the worktree; fix lint findings, leave formatting to the hook.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  Stage files by name.
- No PII values in commits, PR text or issue comments: report counts only.

## Decisions this plan makes (not in the spec)

- **3 scopes.** 501 sheet rows carry both a subject and a state test code. A
  state row (matched on state code) and an internal row (matched on subject and
  module type) are separate dim rows with a `goal_scope` discriminator: `state`,
  `internal`, `dibels`.
- **Key composition:**
  `assessment_goal_key(goal_scope, academic_year, school_id, state_assessment_code, grade_level, subject_area, module_type, administration_period)`:
  today's 5 inputs, plus scope, module type and period. Keeping
  `state_assessment_code` keeps the 14 2024 Early Literacy sheet rows (same
  school, year, grade and subject, different EOY/MOY code) unique, as today.
- **Module types** for internal rows: every distinct `module_type` in
  `int_assessments__assessments_members`, null included (32 values plus null). A
  score can only carry a module type from that set, so no score loses its goal
  for a missing module type. The null-module row gets the raw goal, as today.
- **High school null-grade rows** expand to grades 9-12 for the internal scope
  only, and only for grades with no explicit row for that school, year and
  subject (today's `gg`-before-`gs` priority). State rows are not expanded.
- **Kept columns:** `organization_goal`, `grade_band_goal` and
  `quarterly_assessment_goal` stay: `student_assessment_scores_view` exposes
  them.
- **Cube:** `student_assessment_goal_counts` stays as a second cube over
  `dim_assessment_goals` for the goals view (the cube-authoring rule for a
  second role on an already-joined mart), rather than merging it into
  `student_assessment_goals`. No diamond: the goals cube reached from scores
  keeps no `locations` join.
- **`location_key` on dibels rows only.** Academic rows have no reader for it
  (scores reach them by key), and the locations sheet is not unique on
  `powerschool_school_id`, so joining it would risk fan-out for no consumer.
- **`dim_assessment_goals` stays a table** on the scores fact's cron tick, as
  today, so the dim and the fact rehash together.
- The 3 `*_goal_differentiated` members stay on the scores cube, their `sql`
  becoming `{student_assessment_goals.<col>}`, so view paths and the `_max_*`
  helpers do not change.

## Review Focus

1. A 2024 Early Literacy internal score at a school with both EOY and MOY goal
   rows: the internal join fans out today and still does. The fact's `unique` on
   `assessment_score_key` must stay green; Task 7's per-row check proves no new
   fan-out.
2. A high school score in grade 9 whose school has an explicit grade 9 row and a
   null-grade row: it takes the grade 9 row's goal (Task 2 test
   `expands_hs_null_grade`).
3. An internal score with null `module_type`: it matches the null-module row and
   gets the raw goal as its differentiated goal (Task 2 test
   `applies_module_rule`).
4. A DIBELS region goal with no school row for that grade and period: it
   vanishes from the region sum. Task 7 counts these.
5. A school-scoped Cube viewer reading a region DIBELS goal: they now see it
   only through their own school's rows, never another region's (Task 6, goals
   view `ai_context` says so).

---

### Task 1: Amend the goal rule

**Files:**

- Modify: `.claude/rules/dbt-marts.md:58-65` (the goal bullet under _Grain_)
- Modify: `.claude/rules/dbt-architecture.md` (A6, 1 sentence)

- [ ] **Step 1:** Replace the goal bullet with the 3 bullets in the spec's _Rule
      amendment_ section, adapted to rule voice (no design rationale). Name
      `dim_assessment_goals` as the example where the old text named
      `fct_assessment_goals`.
- [ ] **Step 2:** Add to A6, after its first paragraph: "A goals dimension may
      carry a fixed list (goal levels, raw and differentiated variants) as
      columns; see _Grain_ in `.claude/rules/dbt-marts.md`."
- [ ] **Step 3:**
      `rg -n "goals fact|fct_assessment_goals" .claude CLAUDE.md docs/guides`
      and update every restatement (`claude-md-editing.md`).
- [ ] **Step 4:** Lint and commit:
      `docs(rules): goals live in a goals dimension keyed from the event`.

### Task 2: `int_assessments__goals`

**Files:**

- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__goals.sql`
- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__goals.yml`

**Interfaces:**

- Consumes: `int_assessments__academic_goals` (`academic_year`, `school_id`
  int64, `region` like `Newark`, `grade_level`, `state_assessment_code`,
  `illuminate_subject_area`, the 6 goal columns, `qa_goal`, `school_level`);
  `int_assessments__module_goal_rules` (`region`, `module_type`, `grade_min`,
  `grade_max`, `goal`, `goal_offset`, `illuminate_subject_area` null = every
  subject); `int_assessments__assessments_members.module_type`;
  `stg_google_sheets__dibels_bm_goals`;
  `int_google_sheets__dibels_bm_goals_region_rollup`;
  `stg_google_sheets__people__locations` (`abbreviation`,
  `powerschool_school_id`, `location_key`, `dagster_code_location`). Read
  `int_assessments__benchmark_goal_counts_unpivot.sql` for the DIBELS column
  names; this model replaces it.
- Produces, 1 row per `goal_scope` × `academic_year` × `school_id` ×
  `state_assessment_code` × `grade_level` × `illuminate_subject_area` ×
  `module_type` × `administration_period`: `goal_scope` string, `academic_year`
  int64, `school_id` int64, `location_key` string (dibels rows only),
  `_dbt_source_project` string, `region` string, `grade_level` int64,
  `illuminate_subject_area` string, `state_assessment_code` string,
  `module_type` string, `administration_period` string, `grade_goal`,
  `school_goal`, `region_goal`, `organization_goal`, `grade_band_goal`,
  `assessment_band_goal`, `quarterly_assessment_goal`,
  `grade_goal_differentiated`, `school_goal_differentiated`,
  `region_goal_differentiated` (numeric), `school_students_needed_count`,
  `school_students_needed_count_iep`, `school_students_needed_count_mll`,
  `region_students_needed_count`, `region_students_needed_count_iep`,
  `region_students_needed_count_mll` (int64).

- [ ] **Step 1: Write 3 unit tests** in the properties file (`format: sql` for
      any input the warehouse can't introspect; same columns in every `expect`
      row):
  - `unit_int_assessments__goals_applies_module_rule`: 1 academic row (2026,
    school 101, Newark, grade 5, `Math`, state code `MAT05`, grade/school/region
    goals 0.60/0.55/0.58, `qa_goal` 0.70); module types `QA`, `CMA`, null; 1
    rule (Newark, `CMA`, Math, grades 3-8, `goal_offset` 0.10). Expect 4 rows:
    `state` (module null; differentiated null), `internal`/`QA`
    (0.70/0.70/0.70), `internal`/`CMA` (0.70/0.65/0.68), `internal`/null
    (0.60/0.55/0.58).
  - `unit_int_assessments__goals_expands_hs_null_grade`: school 202, HS, 2026,
    `English`, null-grade row `grade_goal` 0.50 and grade-9 row 0.45, no state
    code; module type null only. Expect `internal` rows for grades 9 (0.45), 10,
    11, 12 (0.50), and no null-grade internal row.
  - `unit_int_assessments__goals_dibels_counts`: sheet row (2026, Newark, school
    `ABC`, grade 1, period `BOY`, counts 30 / 5 / null), rollup row (region
    counts 100 / 20 / null), location `ABC` → school 303. Expect 1 `dibels` row
    with those 6 counts and school_id 303.
- [ ] **Step 2: Run and see them fail:**
      `uv run dbt test --select "int_assessments__goals,test_type:unit" --project-dir src/dbt/kipptaf --target dev`
      → fails (model missing).
- [ ] **Step 3: Build the model** as a `union all` (S17) of 3 CTE branches:
  - `state`: academic rows with `state_assessment_code is not null`, raw goals,
    differentiated null.
  - `internal`: academic rows with `illuminate_subject_area is not null`, null
    grades expanded per _Decisions_ (anti-join on explicit grade rows),
    `cross join` the distinct module types, then 2 left joins to the rules
    (subject rule, every-subject rule, as in
    `fct_assessment_scores_enrollment_scoped.sql:470-496`, on `region`,
    `module_type`, grade between `grade_min` and `grade_max`). Differentiated =
    `coalesce(rule.goal, if(module_type in ('QA', 'CRQ', 'MQQ'), quarterly_assessment_goal, null), base_goal + coalesce(rule.goal_offset, 0))`
    per base goal, with the rule columns pre-coalesced across the 2 rule joins
    in an upstream CTE (S8).
  - `dibels`: sheet × locations (inner, as the unpivot does) × region rollup
    (left), no unpivot.
- [ ] **Step 4: Run the unit tests:** same command → 3 pass.
- [ ] **Step 5: Grain test:** model-level
      `dbt_utils.unique_combination_of_columns` on the 8 grain columns,
      `severity: error`. Build
      `uv run dbt build --select int_assessments__goals --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state <prod manifest per dbt-local-dev>`
      → PASS.
- [ ] **Step 6:** Descriptions on the model and every column; commit
      `feat(dbt): int_assessments__goals at the goal sheets' grain`.

### Task 3: Rebuild `dim_assessment_goals`

**Files:**

- Modify: `src/dbt/kipptaf/macros/entity_keys.sql:134-156`
- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_assessment_goals.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/properties/dim_assessment_goals.yml`

**Interfaces:**

- Produces: macro
  `assessment_goal_key(goal_scope, academic_year, school_id, state_assessment_code, grade_level, subject_area, module_type, administration_period, nullable=false)`,
  inputs hashed in that order.
- Produces: `dim_assessment_goals` columns `assessment_goal_key` (PK),
  `location_key` (FK `dim_locations`), `assessment_administration_key` (FK
  `dim_assessment_administrations`, dibels rows only), `goal_scope`,
  `academic_year`, `grade_level`, `academic_subject`, `state_assessment_code`,
  `module_type`, and every goal and count column from Task 2.

- [ ] **Step 1:** Extend the macro signature as above.
- [ ] **Step 2:** Rewrite the dim to read `int_assessments__goals`. Hash the key
      with all 8 inputs. `location_key` passes through from Task 2.
      `assessment_administration_key` on dibels rows through
      `assessment_administration_key("'dibels'", "'Composite'", "null", "academic_year", "_dbt_source_project", "administration_period", "null", "null", nullable=true)`
      (the current `fct_assessment_goals.sql` call), null elsewhere.
- [ ] **Step 3:** Properties: rewrite the model description (grain, the 3
      scopes, region values repeat on each school row). Keep
      `materialized: table` and the cron. FKs in `config.meta.foreign_key`.
      `unique` on the PK at `error`; `not_null` on `goal_scope` with
      `accepted_values` [state, internal, dibels]. `not_null` on `location_key`
      where `goal_scope = 'dibels'`. Contract column list matches the SQL.
- [ ] **Step 4:** `uv run dbt build --select dim_assessment_goals` (dev,
      deferred) → PASS. Then the FK population check from `marts/CLAUDE.md` on
      `location_key` and `assessment_administration_key` where
      `goal_scope = 'dibels'` (expect 0 null for both).
- [ ] **Step 5:** Commit
      `feat(dbt): dim_assessment_goals at the goal sheets' grain`.

### Task 4: Scores fact keys to the new grain

**Files:**

- Modify:
  `src/dbt/kipptaf/models/marts/facts/fct_assessment_scores_enrollment_scoped.sql`
  (CTEs at 338-375, internal select 424-427 and joins 459-496, state select
  547-549 and join 595-598, vendor select ~653)
- Modify:
  `src/dbt/kipptaf/models/marts/facts/properties/fct_assessment_scores_enrollment_scoped.yml`
  (column at 159-171; unit test at ~510-580)

**Interfaces:**

- Consumes: Task 2's grain columns; Task 3's macro.

- [ ] **Step 1: Update the unit test** that mocks
      `int_assessments__module_goal_rules` and `int_assessments__academic_goals`
      (~line 510): mock `int_assessments__goals` instead, and expect
      `assessment_goal_key` values built with the new macro for a QA and a
      null-module internal score. Drop every `assessment_module_goal_rule_key`
      from `expect`.
- [ ] **Step 2: Run it and see it fail:**
      `uv run dbt test --select "fct_assessment_scores_enrollment_scoped,test_type:unit"`
      (dev) → FAIL.
- [ ] **Step 3:** Replace the `academic_goals` and `module_goal_rules` CTEs with
      1 `goals` CTE over `int_assessments__goals` that hashes the key through
      the macro from its own columns. Internal branch: 1 left join on
      `school_id`, enrollment year, grade, subject, `goal_scope = 'internal'`
      and `ia.module_type is not distinct from g.module_type`; delete the `gs`,
      `mgs`, `mga` joins. State branch: same join shape as today on
      `goal_scope = 'state'`. Vendor branch: key stays null. Drop
      `assessment_module_goal_rule_key` from all 3 branches.
- [ ] **Step 4:** Remove the column from the properties file; update the
      `assessment_goal_key` description (inputs now include module type).
- [ ] **Step 5:** Unit test passes;
      `uv run dbt build --select fct_assessment_scores_enrollment_scoped` (dev,
      deferred) → PASS, `unique` on `assessment_score_key` green.
- [ ] **Step 6:** Commit
      `feat(dbt): score rows key to the goal at their module type`.

### Task 5: Retire the old goal marts

**Files:**

- Modify: `.../marts/facts/properties/fct_assessment_goals.yml`,
  `.../marts/dimensions/properties/dim_assessment_module_goal_rules.yml`,
  `.../assessments/intermediate/properties/int_assessments__benchmark_goal_counts_unpivot.yml`
  (`enabled: false`; its unit test too)
- Modify: `src/dbt/kipptaf/macros/entity_keys.sql:158-162` (delete
  `assessment_module_goal_rule_key`)
- Modify: `src/dbt/kipptaf/models/exposures/cube.yml:16,65` (drop both refs)

- [ ] **Step 1:** Disable the 3 models and the unpivot's unit test.
- [ ] **Step 2:** Delete the macro once
      `rg assessment_module_goal_rule_key src/dbt` returns nothing else.
- [ ] **Step 3:**
      `uv run dbt parse --no-partial-parse --project-dir src/dbt/kipptaf` → no
      errors;
      `rg -n "fct_assessment_goals| dim_assessment_module_goal_rules" src/dbt/kipptaf/tests`
      → no live test refs them (_Disabling a model_).
- [ ] **Step 4:** Commit
      `refactor(dbt): retire fct_assessment_goals and the module rules dim`.

### Task 6: Cube

**Files:**

- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_goals.yml`
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_scores.yml`
  (joins 41-50, members 371-444)
- Delete:
  `src/cube/model/cubes/student_assessments/student_assessment_module_goal_rules.yml`
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_goal_counts.yml`
- Modify:
  `src/cube/model/views/student_assessments/student_assessment_goals_view.yml`
- Modify: `tests/cube/test_cube_schema.py:700-765` (`TWINS`)

- [ ] **Step 1:** `student_assessment_goals`: add the 3 `*_goal_differentiated`
      dimensions (`type: number`, `format: percent`, `public: false`), twinned.
      Update the key description.
- [ ] **Step 2:** Scores cube: delete the module-rules join; each
      `*_goal_differentiated` member's `sql` becomes
      `"{student_assessment_goals.<same name>}"`; trim the comment at 371-374 to
      say dbt applies the rule.
- [ ] **Step 3:** Delete the module-rules cube file;
      `rg -n "module_goal_rules" src/cube` → nothing.
- [ ] **Step 4:** `student_assessment_goal_counts`:
      `sql_table: kipptaf_marts.dim_assessment_goals`; drop the `regions` join
      and its comment; drop `goal_level`, `student_group`, `goal_type`,
      `sum_students_needed`; add `sum_school_students_needed`, `_iep`, `_mll`
      (`type: sum`) and, for each region count, a `_max_*` helper (`type: max`,
      `public: false`) plus a `sum_region_students_needed*` measure:
      `multi_stage: true`, `type: sum`,
      `add_group_by: [regions.region_key, grade_level, student_assessment_administrations.assessment_administration_key]`.
- [ ] **Step 5:** Goals view: swap the members; `region_name` through
      `student_assessment_goal_counts.locations.regions`; the access policy
      keeps only the `abbreviation` filter; rewrite `ai_context` (a region goal
      is read through the viewer's own schools; never add school counts to
      region counts; the IEP and MLL members are blank until the sheet fills
      them).
- [ ] **Step 6:** `TWINS`: drop the module-rules and `fct_assessment_goals`
      entries; add the new columns against `dim_assessment_goals`.
- [ ] **Step 7:** `cd src/cube && npm ci`, then `uv run pytest tests/cube/` →
      PASS with 0 skipped.
- [ ] **Step 8:** Local compile against the dev build: copy `src/cube/model` to
      the session scratchpad, redirect `dim_assessment_goals` and
      `fct_assessment_scores_enrollment_scoped` to `zz_<user>_kipptaf_marts`
      there, and run the server per `cube-ops` (relative `CUBEJS_SCHEMA_PATH`,
      `CUBEJS_REFRESH_WORKER=false`, stop with `fuser -k 4000/tcp`). `/sql`
      compiles `sum_region_students_needed` grouped by `regions.region_name`,
      and `grade_goal_distance` grouped by school. Nothing is redirected in the
      repo tree (`rg zz_ src/cube` → nothing).
- [ ] **Step 9:** Commit `feat(cube): read goals from the rebuilt goals dim`.

### Task 7: Same numbers

No files. Queries through the BigQuery MCP, prod (`kipptaf_marts`) vs the dev
build (`zz_<user>_kipptaf_marts`). Record counts in the PR body, never rows.

- [ ] **Step 1: Per score row.** Join prod scores (old key → prod
      `dim_assessment_goals` + prod `dim_assessment_module_goal_rules`,
      differentiated computed with the Cube formula) to dev scores (new key →
      dev dim) on `assessment_score_key`. Expect 0 rows where any of the 7 raw
      goals or 3 differentiated goals differ (null-safe), and equal non-null
      counts per column.
- [ ] **Step 2: DIBELS.** Prod `fct_assessment_goals` school rows, pivoted by
      `student_group`, vs dev dim dibels rows on location, grade and
      administration: 0 differences. Prod region rows vs dev
      `max(region_students_needed_count*)` per region, grade and administration:
      0 differences, and 0 prod region rows with no dev school row (Review Focus
      4).
- [ ] **Step 3:** If any step shows a difference, stop and report it with
      counts; do not adjust the logic to match without the owner.

### Task 8: Docs and references

**Files:**

- Modify: `docs/models/dibels-dashboard-data-model.md` (lines 444, 581, 692-693,
  831, 871), `docs/models/ddi-stack-data-model.md` (module-rule lineage),
  `.claude/skills/dibels-dashboard/references/model-architecture.md:790`,
  `.claude/skills/dibels-dashboard/references/goal-setting.md:220,304`
- Regenerate: `docs/reference/marts-data-models.md` with the script
  `marts/CLAUDE.md` names (`generate_marts_reference.py`)

- [ ] **Step 1:** Replace each `fct_assessment_goals` /
      `dim_assessment_module_goal_rules` reference with the new home; no
      retirement notes (`claude-md-editing.md`).
- [ ] **Step 2:** Regenerate the marts reference; `git diff --stat` shows only
      the goal edges changing.
- [ ] **Step 3:**
      `uv run --group docs mkdocs build --site-dir /tmp/claude-1000/s/734207975498/scratchpad/site`
      → PASS; lint; commit `docs: goals live in dim_assessment_goals`.

### Finish

- [ ] Run the `marts/CLAUDE.md` pre-merge checklist; open the PR from
      `.github/pull_request_template.md` with `Closes #6627`, `Closes #6563`,
      `Closes #6628`, `Refs #6626`; post-merge note: `dim_assessment_goals` and
      the scores fact share a cron tick, so keys stay in step.
