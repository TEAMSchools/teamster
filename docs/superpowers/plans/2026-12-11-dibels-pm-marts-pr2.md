# DIBELS PM marts, PR 2: administrations, expectations and goals

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put DIBELS PM rounds, PM expectations and PM goals into the existing
assessment marts, with no PM score rows yet (those are PR 3).

**Architecture:** PM rounds become `dim_assessment_administrations` rows with
`test_type = 'Progress Monitoring'`. A `dibels_pm` branch in
`int_assessments__expected_tests_union` feeds both expectation bridges at round
and measure-standard level, with 2 method flags. PM goal rows join
`dim_assessment_goals` through a new `dibels_pm` branch in
`int_assessments__goals`, and the goal key gains `response_type_code`.

**Tech Stack:** dbt (BigQuery), Cube YAML, pytest for Cube schema tests.

**Spec:** `docs/superpowers/specs/2026-12-11-dibels-pm-marts-design.md`
(sections _Administrations_, _Expectations_, _Goals_, _Breaking changes_,
_Decisions_, _Verification_ PR 2). PR 1 plan:
`docs/superpowers/plans/2026-12-11-dibels-pm-marts-pr1.md`.

## Global Constraints

- Nothing in a commit, PR or issue names a student. Counts under 10 read `<10`.
- The PR body says `Refs #6625`, never `Closes`.
- Every hash change ships with every consumer and its Cube update in this PR
  (`marts/CLAUDE.md`, _Hash-change discipline_).
- Apply the A, S and R rules to changed lines only.
- Build with `uv run dbt build --project-dir src/dbt/kipptaf --select <models>`
  from the worktree; drop `--favor-state` once the dev build exists (PR 1
  ruling).
- Before pushing, ask the `dibels-dashboard` skill's question about the skill
  and the reference document (Task 1 changes a T&L-visible row set).

## Decisions taken in this plan (confirm before Task 1)

- **D1. PM expectations keep only rows that resolve a section** (data model
  owner, 2026-12-11). 90 student-rounds (prod, 2026-12-11) resolve no
  `dibels_pm` section: 50 have no section that year, and 40 left their last
  section before the round's last day. They do not fall to the student-scoped
  bridge, so the `dibels_pm` branch inner-joins the resolver and
  `bridge_assessment_expectations_student_scoped` keeps no PM rows and does not
  change.
- **D2. The Internal branch of `int_assessments__dibels_pm_expected` filters
  `assessment_include`.** Its Aimline branch already does. This removes 16,965
  AY2024 Internal rows from the model and from `rpt_tableau__dibels_dashboard`.
  None of them has a score.
- **D3. The PM round label is `format('%s: R%d', admin_season, round_number)`**
  (for example `BOY->MOY: R2`), the value
  `int_assessments__dibels_pm_expected.expected_round_label` and the section
  resolver already use. The spec's `BOY->MOY R2` was shorthand.

## Review Focus

1. Benchmark counts after PM rows arrive: every
   `student_assessment_expectations` measure is labeled "DIBELS Benchmark only"
   but filters only `assessment_type = 'dibels'`, which PM rounds share.
   Benchmark numbers must not move (Task 5 test).
2. A PM measure standard both methods expect is 1 bridge row with both flags
   true, not 2 rows (Task 4 unit test).
3. Goal keys of every existing family rehash, and both the dimension and the
   union hash them identically: 0 orphan goal keys on either bridge (Task 3
   check).
4. A PM goal row reaches only Internal measure-standard expectations of its own
   round; round rows and Aimline-only rows carry no goal key (Task 4 unit test).
5. A PM round with expectations in a region but no PM goal row still gets an
   administration and bridge rows (Task 2 check).

---

### Task 1: Switch-off flag reaches PM expectations (D2)

**Files:**

- Modify:
  `src/dbt/kipptaf/models/google/sheets/intermediate/int_google_sheets__dibels_pm_expectations.sql`
  and its properties yml
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__dibels_pm_expected.sql`
  (Internal branch join, near line 939)

**Interfaces:** Produces `assessment_include` (string, null when live) on
`int_google_sheets__dibels_pm_expectations`, beside `pm_goal_include`.

- [ ] **Step 1:** Select `e.assessment_include` from
      `int_google_sheets__dibels_expected_assessments`; add the yml column with
      the same description as `int_google_sheets__dibels_expected_assessments`.
- [ ] **Step 2:** Add `and e.assessment_include is null` to the Internal branch
      join in `int_assessments__dibels_pm_expected`.
- [ ] **Step 3:** Build both models and their tests. Expected: pass.
- [ ] **Step 4:** Check: Internal rows by academic year, dev against prod.
      Expected: AY2024 16,965 → 0; AY2025 and AY2026 unchanged (54,203; 45,051
      at 2026-12-11, or prod's current value).
- [ ] **Step 5:** Commit
      `feat(dbt): drop switched-off rounds from Internal PM expectations`.

### Task 2: PM administrations and the PM assessment

**Files:**

- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/dim_assessment_administrations.sql`
  (new `dibels_pm_administrations` CTE in `all_administrations`), its yml
- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_assessments.sql` (new
  `dibels_pm_assessments` CTE), its yml

**Interfaces:** Produces 1 administration per `academic_year`,
`_dbt_source_project` and round label, keyed
`assessment_administration_key('dibels', 'Composite', null, academic_year, _dbt_source_project, <round label>, null, 'Progress Monitoring')`.
Every later task hashes PM administrations with exactly these inputs.

- [ ] **Step 1:** `dibels_pm_administrations`: from
      `int_assessments__dibels_pm_expected`, group by `academic_year`,
      `_dbt_source_project`, `expected_round_label`;
      `administration_period = expected_round_label`,
      `window_start_date = min(expected_start_date)`,
      `window_end_date = max(expected_end_date)`; every other column as the
      Benchmark CTE, with `'Progress Monitoring' as test_type` and the same
      key-input comment.
- [ ] **Step 2:** `dibels_pm_assessments`: the Benchmark CTE's constant row with
      `'Progress Monitoring' as test_type`, 1 row.
- [ ] **Step 3:** Update the `test_type` descriptions (both dims and the Cube
      `student_assessment_administrations.test_type` twin) to name Progress
      Monitoring for DIBELS PM rounds. Run `uv run pytest tests/cube/`.
- [ ] **Step 4:** Build both dims. Expected: unique and not_null pass.
- [ ] **Step 5:** Check: PM administrations per region and year equal the
      distinct `(academic_year, _dbt_source_project, expected_round_label)` in
      `int_assessments__dibels_pm_expected`; no AY2024 row; every PM
      administration has window dates. Every `dibels_pm` row of
      `int_assessments__resolved_section_enrollments` hashes to an existing
      administration (0 orphans).
- [ ] **Step 6:** Commit `feat(dbt): add DIBELS PM rounds as administrations`.

### Task 3: PM goal rows and the wider goal key

**Files:**

- Modify: `src/dbt/kipptaf/macros/entity_keys.sql` (`assessment_goal_key` gains
  `response_type_code` after `administration_period`)
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__goals.sql`
  and yml
- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_assessment_goals.sql` and
  yml
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__expected_tests_union.sql`
  (`goals` CTE passes `response_type_code`)

**Interfaces:**

- `int_assessments__goals` gains `response_type_code` (measure standard on
  `dibels_pm` rows, null elsewhere), `test_type` (`'Benchmark'` on `dibels`,
  `'Progress Monitoring'` on `dibels_pm`, null elsewhere), and
  `starting_score_goal`, `round_growth_goal`, `cumulative_growth_goal`,
  `benchmark_goal`, `benchmark_goal_padded` (from the PM goals sheet's
  `starting_words`, `round_growth_words_goal`, `cumulative_growth_words`,
  `benchmark_goal`, `benchmark_goal_padded`, same data types; null elsewhere).
- `goal_scope = 'dibels_pm'` rows: 1 per school, academic year, grade, round
  label and measure standard. Schools come from `int_students__school_directory`
  (`ps_schoolid`, by `region`, `academic_year`, `grade_level`, filtered as
  `int_google_sheets__dibels_pm_expectations` filters it); `location_key` and
  `code_location` from `stg_google_sheets__people__locations` as the `dibels`
  branch reads them. `administration_period` is the D3 label.
- `dim_assessment_goals` hashes `assessment_administration_key` with
  `"test_type"` in place of the `'Benchmark'` literal.

- [ ] **Step 1: Failing unit test** on `int_assessments__goals`: 1 PM goals
      sheet row (region, AY2026, grade 1, `BOY->MOY`, round 2, `ORF`) and 2
      directory schools in that region and grade give 2 `dibels_pm` rows with
      `administration_period = 'BOY->MOY: R2'`, `response_type_code = 'ORF'`,
      `test_type = 'Progress Monitoring'` and the sheet's 5 values; a row with
      `pm_goal_include` set gives none. Follow the sibling unit tests'
      `rows: []` form for unused inputs. Run it. Expected: FAIL on the missing
      columns.
- [ ] **Step 2:** Implement the branch and the new columns; pad the other
      branches with typed nulls (S17).
- [ ] **Step 3:** Widen the macro and pass `response_type_code` in
      `dim_assessment_goals` and the union's `goals` CTE in the same commit. Add
      the 7 columns to the dim (contract) with descriptions.
- [ ] **Step 4:** Run the unit test (PASS) and build `int_assessments__goals+`,
      both bridges and the union. Expected: pass.
- [ ] **Step 5:** Check: 0 bridge `assessment_goal_key` values missing from the
      dim, on both bridges; non-PM goal rows dev = prod in count; PM goal
      administration keys all exist in `dim_assessment_administrations`.
- [ ] **Step 6:** Commit
      `feat(dbt): add DIBELS PM goals and the level to the goal key`.

### Task 4: PM expectations in the union and the enrollment-scoped bridge (D1)

**Files:**

- Modify: `int_assessments__expected_tests_union.sql` and yml (new `dibels_pm`
  branch; `is_internal_expected`, `is_aimline_expected` on every branch, null
  outside `dibels_pm`)
- Modify: `bridge_assessment_expectations_enrollment_scoped` model and yml
  (select the 2 flags). The student-scoped bridge is unchanged; update its unit
  fixture only if it lists the union's columns.

**Interfaces:** The branch reads `int_assessments__dibels_pm_expected`:

- measure rows grouped by student, `_dbt_source_project`, region,
  `academic_year`, `expected_round_label`, `expected_measure_standard`
  (`response_type_code`); round rows the same without the measure
  (`response_type_code` null);
- flags `logical_or(model_type = 'Internal')`,
  `logical_or(model_type = 'Aimline')`;
- admin inputs as Task 2; sections from an **inner** join to
  `int_assessments__resolved_section_enrollments` with
  `source_type = 'dibels_pm'` and `administration_period` = the round label, so
  a row with no section is dropped (D1);
- `assessment_goal_key` from `goals` (`goal_scope = 'dibels_pm'`, round label,
  school, grade, measure standard) only on measure rows with
  `is_internal_expected`.

- [ ] **Step 1: Failing unit test** on the union: 1 student, 1 round, ORF
      expected by both methods and NWF by Aimline only. Expect 3 `dibels_pm`
      rows: ORF (both flags true, goal key set), NWF (Internal false, Aimline
      true, goal key null), round (both flags true, goal key null). Run it.
      Expected: FAIL.
- [ ] **Step 2:** Implement the branch and the flags. Update both bridge unit
      fixtures for the new columns.
- [ ] **Step 3:** Run the union and bridge unit tests. Expected: PASS.
- [ ] **Step 4:** Build the union and both bridges. Expected: every unique test
      passes.
- [ ] **Step 5:** Check (spec, _Verification_ PR 2): PM expectation rows per
      region, year, round and method equal the live rows of
      `int_assessments__dibels_pm_expected`, less the student-rounds with no
      section (90 at 2026-12-11); no AY2024 row; the student-scoped bridge has 0
      PM rows; Benchmark, internal and state bridge row counts dev = prod.
- [ ] **Step 6:** Commit
      `feat(dbt): add DIBELS PM expectations to the expectation bridges`.

### Task 5: Cube

**Files:**

- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_expectations.yml`
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_goals.yml`
- Modify: the 2 views that include them; `tests/cube/test_cube_schema.py`
  (`TWINS`)

- [ ] **Step 1:** Add
      `{student_assessment_administrations.test_type} = 'Benchmark'` to each
      Benchmark-only measure on `student_assessment_expectations`
      (`count_expected`, `count_tested`, `count_round_incomplete`,
      `count_not_tested`; `pct_tested` follows).
- [ ] **Step 2:** Expose `response_type_code` and the 2 flags on expectations,
      and `response_type_code` and the 5 PM goal values on goals; twin each
      one-column member with its dbt description. Add them to the views.
- [ ] **Step 3:** `uv run pytest tests/cube/`. Expected: all pass, none skipped.
- [ ] **Step 4:** Check: Benchmark `count_expected` / `count_tested` /
      `count_not_tested` by region, year and window, reproduced in SQL against
      dev and prod with the new filter. Expected: equal.
- [ ] **Step 5:** Commit
      `feat(cube): scope DIBELS counts to Benchmark and add PM expectation and goal members`.

### Task 6: Docs

- [ ] **Step 1:** Update `docs/models/dibels-dashboard-data-model.md` (_The
      DIBELS marts_: PM administrations, expectations, goals, D1-D3) and the
      `dibels-dashboard` skill (`references/model-architecture.md`,
      `references/diagnosing.md` key reproduction for PM).
- [ ] **Step 2:** `trunk check --force --no-fix` on every changed file. Fix
      findings.
- [ ] **Step 3:** Commit
      `docs(dbt): document DIBELS PM administrations, expectations and goals`.
