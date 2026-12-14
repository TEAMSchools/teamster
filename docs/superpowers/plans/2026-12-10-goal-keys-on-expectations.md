# Goal Keys on the Expectations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every assessment goal key lives on the expectation bridges, state test
expectations exist for every state test, and the bridges hold 1 row per test.

**Architecture:** A new state expectations model and the existing DDI and DIBELS
expectation models feed 1 union model, which conforms their columns and (PR 3)
attaches the goal key. Both expectation bridges read only the union. Cube
reaches goals from scores through the expectation.

**Tech Stack:** dbt (BigQuery) in `src/dbt/kipptaf`, Cube YAML in `src/cube`.

**Spec:**
`docs/superpowers/specs/2026-12-10-goal-keys-on-expectations-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-goal-keys-on-expectations`.
  Every `git` call uses `git -C <worktree>`; every dbt call runs `uv run dbt`
  with `--project-dir <worktree>/src/dbt/kipptaf`.
- Invoke the `dbt-local-dev` skill before the first local build; invoke
  `cube-ops` before the first Cube check.
- Read `src/dbt/kipptaf/models/marts/CLAUDE.md` before editing a mart, and the
  nearest CLAUDE.md before any other file.
- 3 PRs, in order. PR 1 and PR 2 say `Refs #6730`; PR 3 says `Closes #6730`.
  Each PR is a branch off the previous one's merge into `main`; PR 1 is this
  branch.
- No PII in commits, PR text or test fixtures: use `Student A`-style values.
  Counts under 10 read `<10`.
- Anti-goals (spec): no DDI Suite, State Testing Analysis Tool or DIBELS goal
  measure changes for the current or prior academic year; no score that matches
  a goal today loses it.
- Every new rule literal gets a 1-line SQL comment (S20). No `qualify`, no
  `group by all`, no `select *` in a mart's final select.
- Every new or changed column gets a properties entry; PII columns are tagged
  `contains_pii: true` (`.claude/rules/ferpa-pii.md`).

## Review Focus

1. **Multipart tests:** a student with 2 parts of 1 canonical test gets 1 bridge
   row, not 2. Pinned in Task 3 (`test_internal_collapses_parts`) and Task 4
   (bridge `unique`).
2. **A state student who never tested** still gets an expectation, a section
   where the resolver finds one, and lands on the student-scoped bridge when it
   does not. Pinned in Task 1 (`test_untested_student_expected`) and Task 2.
3. **Grade 8 Algebra:** a grade 8 student in Algebra I MS owes ALG01, not MAT08.
   Pinned in Task 1 (`test_grade8_algebra_owes_alg01_not_mat08`).
4. **A student who left before the test window** is not expected. Pinned in Task
   1 (`test_left_before_window_not_expected`).
5. **Administration keys drift:** a bridge row whose
   `assessment_administration_key` is not in `dim_assessment_administrations`.
   Pinned in Task 4, Step 4 (FK population query, 0 orphans).

---

## PR 1: State expectations and the 1-row-per-test grain

### Task 1: `int_assessments__state_expected_tests`

**Files:**

- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__state_expected_tests.sql`
- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__state_expected_tests.yml`

**Interfaces:**

- Consumes: `int_assessments__state_scores` (administrations and their first
  test date), `int_students__student_enrollments` (stint, grade),
  `int_students__course_enrollments` (course subject), the NJGPA rows of
  `int_assessments__state_scores` (prior passes).
- Produces, 1 row per `student_number`, `_dbt_source_project`, `academic_year`,
  `assessment_type`, `module_code`, `administration_period`: `student_number`,
  `_dbt_source_project`, `region`, `academic_year`, `assessment_type`,
  `module_code`, `administration_period`, `illuminate_subject` (the resolver's
  subject, as `int_assessments__state_scores` derives it), `window_start_date`
  (the administration's first `test_date`), `grade_level` (the stint's grade on
  `window_start_date`).

Rules (spec, _State expectations_), each with a 1-line comment:

| Codes                                 | Owed by                                                            |
| ------------------------------------- | ------------------------------------------------------------------ |
| ELA03-ELA08, MAT03-MAT07, SCI05/08/11 | Enrolled grade = the code's last 2 digits                          |
| ELA10, ELA11 (PARCC, past years only) | Enrolled grade = the code's last 2 digits                          |
| ELA09                                 | Grade 9 only                                                       |
| MAT08                                 | Grade 8, not enrolled in `Algebra I MS` or `Algebra I`             |
| ALG01 (NJ and FL EOC)                 | Enrolled in `Algebra I` or `Algebra I MS`                          |
| ALG02                                 | Enrolled in `Algebra II` or `Algebra II Honors`                    |
| GEO01                                 | Enrolled in `Geometry` or `Geometry Honors`                        |
| SOC08 (FL civics EOC)                 | Grade 7 in a `Social Studies` course (Miami has no Civics subject) |
| ELAGP, MATGP                          | Grade 11; grade 12 with no prior proficient NJGPA in that subject  |

SOC08's rule is the plan's call: the spec names it a course test, but Miami
files civics under the broad `Social Studies` subject, and scores show
`test_grade` 7. It goes on Anthony's list.

- The administrations a student can owe: those present in
  `int_assessments__state_scores` for their region and year, every window (FAST
  PM1, PM2, PM3 alike).
- The stint: the one whose `entrydate`-`last_enrolled_date` covers
  `window_start_date` (S13 `between`).
- Course enrollment: any course in the subject active on `window_start_date`.

- [ ] **Step 1: Write the failing unit tests** in the properties yml, mocking
      the 3 inputs with `Student A`-style ids:
  - `test_grade_code_owed_by_enrolled_grade`: a grade 5 student, region with
    ELA05 and MAT05 → 2 rows, ELA05 and MAT05.
  - `test_grade8_algebra_owes_alg01_not_mat08`: grade 8 in `Algebra I MS` →
    ALG01 row, no MAT08 row; grade 8 not in Algebra → MAT08 row only.
  - `test_untested_student_expected`: enrolled grade 3, no score → ELA03 row.
  - `test_left_before_window_not_expected`: `last_enrolled_date` 1 day before
    `window_start_date` → no row.
  - `test_njgpa_grade12_only_if_not_passed`: grade 12 with a prior proficient
    MATGP → no MATGP row; grade 12 without → MATGP row.
  - `test_fast_every_window`: FAST MAT04 at PM1, PM2, PM3 → 3 rows.
- [ ] **Step 2: Run them to verify they fail.** Run:
      `uv run dbt test --select int_assessments__state_expected_tests,test_type:unit --project-dir <worktree>/src/dbt/kipptaf`
      Expected: FAIL (model does not exist).
- [ ] **Step 3: Implement the model** with the rules above. Add a
      `dbt_utils.unique_combination_of_columns` test on the 6 grain columns.
- [ ] **Step 4: Run the unit tests and a build.** Run:
      `uv run dbt build --select int_assessments__state_expected_tests --project-dir <worktree>/src/dbt/kipptaf`
      Expected: PASS, uniqueness PASS.
- [ ] **Step 5: Check coverage against scores** (BigQuery MCP, dev schema): per
      region, year and `module_code`, count scored students with no expectation
      and expectations with no score. Record the table in the PR body, `<10` for
      small cells. Every scored-no-expectation group is explained before the
      commit.
- [ ] **Step 6: Commit** the 2 files:
      `feat(assessments): state test expectations from SIS and the test code`.

### Task 2: State expectations anchor the section resolver

**Files:**

- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__score_anchors.sql`
  (add a branch beside the `int_assessments__benchmark_expected_tests` one)
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__score_anchors.yml`

**Interfaces:**

- Consumes: Task 1's model.
- Produces: resolver rows with `source_type` `state_nj` or `state_fl` for
  expected students who have no score, anchored on `window_start_date`, at the
  same grain columns the state score branch uses (subject =
  `illuminate_subject`). A scored student keeps 1 anchor row: the score branch
  wins, as the DIBELS expectation branch does today.

- [ ] **Step 1: Write the failing unit test**
      `test_state_expectation_anchors_untested_student`: an expected student
      with no state score → 1 anchor row dated `window_start_date`; an expected
      student with a score → 1 row, dated on the score's `test_date`.
- [ ] **Step 2: Run it to verify it fails.**
- [ ] **Step 3: Add the branch.**
- [ ] **Step 4: Build** `int_assessments__score_anchors+1` and run its tests.
      Expected: PASS, existing unit tests PASS, resolver uniqueness PASS.
- [ ] **Step 5: Commit**:
      `feat(assessments): anchor untested state expectations in the resolver`.

### Task 3: `int_assessments__expected_tests_union`

**Files:**

- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__expected_tests_union.sql`
- Create:
  `src/dbt/kipptaf/models/assessments/intermediate/properties/int_assessments__expected_tests_union.yml`

**Interfaces:**

- Consumes: `int_assessments__scaffold` (+
  `int_assessments__assessments_members`,
  `int_assessments__assessments_canonical`, as the bridges join them today),
  `int_assessments__benchmark_expected_tests` (`rn_student_window = 1`), Task
  1's model, `int_assessments__resolved_section_enrollments`.
- Produces, 1 row per student, administration and section (null section
  allowed), with these columns, used by Task 4 and Task 7:
  - `expectation_family` (`internal`, `dibels`, `state`)
  - `student_number`, `_dbt_source_project`, `region`, `academic_year`
  - the 8 `assessment_administration_key` macro inputs, conformed per family
    exactly as today's bridges and the fact pass them: `admin_source`,
    `admin_module_code`, `admin_administered_date`, `admin_academic_year`,
    `admin_source_project`, `admin_period`, `admin_source_assessment_id` (8th
    input is always `null`). State uses the fact's state inputs
    (`assessment_type`, `module_code`, null, year, project,
    `administration_period`, null, null).
  - `section_enrollment_id`, `section_enrollment_source_project`: internal from
    the scaffold's `cc_dcid`/`cc_source_project` (today's rule); DIBELS and
    state from the resolver. Null when none.
  - `powerschool_school_id`, `grade_level`, `enrollment_academic_year`,
    `subject_area`: from the resolver (goal-match inputs).
  - `module_type` (internal), `administered_at` (term lookup on the student
    bridge), `is_replacement` (internal; false elsewhere).

Internal collapses parts to 1 row per student, section and
`canonical_assessment_id` (spec, _Bridges_). Before writing that collapse, query
the scaffold: confirm every column the union keeps is constant within that key;
if one varies, stop and report it.

- [ ] **Step 1: Write the failing unit tests:** `test_internal_collapses_parts`
      (2 parts, 1 canonical → 1 row); `test_state_row_without_section` (state
      expectation, no resolver row → 1 row, null section);
      `test_dibels_uses_resolver_section`.
- [ ] **Step 2: Run them to verify they fail.**
- [ ] **Step 3: Implement** as a `union all` of 3 branches (S17: same columns,
      same order, `cast(null as <type>)` padding). Materialization: view. Add a
      uniqueness test on `expectation_family`, `student_number`,
      `_dbt_source_project`, the 7 admin inputs and `section_enrollment_id`.
- [ ] **Step 4: Build** `int_assessments__expected_tests_union`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat(assessments): union the expectation families`.

### Task 4: Both bridges read the union, 1 row per test

**Files:**

- Modify:
  `src/dbt/kipptaf/models/marts/bridges/bridge_assessment_expectations_enrollment_scoped.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/bridges/bridge_assessment_expectations_student_scoped.sql`
- Modify: both files' properties yml under `marts/bridges/properties/`

**Interfaces:**

- Consumes: Task 3's union.
- Produces (columns unchanged in name):
  - Enrollment-scoped: rows with a section and `not is_replacement`.
    `assessment_expectation_key = generate_surrogate_key([student_section_enrollment_key, assessment_administration_key])`;
    `student_section_enrollment_key` through the
    `student_section_enrollment_key` macro; `assessment_administration_key`
    through its macro from the 8 inputs.
  - Student-scoped: rows with no section, or `is_replacement`.
    `assessment_expectation_key = generate_surrogate_key([student_key, assessment_administration_key])`;
    `student_key`, `assessment_administration_key`, `term_key` as today.

- [ ] **Step 1: Snapshot today's counts** (BigQuery MCP, prod): bridge rows and
      distinct `(student_section_enrollment_key, assessment_administration_key)`
      pairs by `expectation_family`-equivalent and academic year. Save to the
      session scratchpad.
- [ ] **Step 2: Rewrite both bridges** to select from the union. Update the
      descriptions: grain is 1 row per test; state rows included.
- [ ] **Step 3: Build**
      `bridge_assessment_expectations_enrollment_scoped bridge_assessment_expectations_student_scoped`.
      Expected: `unique` on each key PASS.
- [ ] **Step 4: FK population** on both bridges: count rows whose
      `assessment_administration_key` is not in
      `dim_assessment_administrations`, and whose
      `student_section_enrollment_key` is not in
      `dim_student_section_enrollments`. Expected: 0 and 0.
- [ ] **Step 5: Compare with Step 1.** Pairs for internal and DIBELS match
      today's distinct pairs exactly; the row drop equals the multipart
      duplicates (345,236 duplicate pairs in prod on 2026-12-10, rows 3,123,267
      → pairs 2,700,119); every added row is `state`.
- [ ] **Step 6: Commit**:
      `feat(marts)!: expectation bridges at 1 row per test, with state tests`.

### Task 5: Cube expectations at the new grain, then PR 1

**Files:**

- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_expectations.yml`
  (descriptions only, unless a check below fails)
- Modify:
  `src/cube/model/views/student_assessments/student_assessment_expectations_view.yml`
  (only if needed)

- [ ] **Step 1: Before/after numbers** for `count_expected`, `count_tested`,
      `count_not_tested`, `count_round_incomplete`, `pct_tested` by region,
      assessment family and academic year (current and prior), from prod and
      from the dev build. Every difference traces to a multipart test or a new
      state row; list the rest for Anthony.
- [ ] **Step 2: Update descriptions** that state the grain (1 row per test;
      state tests included).
- [ ] **Step 3: Validate the Cube model** per `cube-ops`.
- [ ] **Step 4: Lint** every changed SQL, YAML and markdown file with
      `trunk check --force --no-fix` (root CLAUDE.md, _Linting_).
- [ ] **Step 5: Commit, push, open PR 1** from
      `.github/pull_request_template.md`, `Refs #6730`. Reviewer Notes list the
      Task 1 coverage table, the Task 5 deltas, and the 4 open questions for
      Anthony.

---

## PR 2: DDI scores with no expectation

### Task 6: Explain the 510

**Files:** depend on the cause; the investigation decides.

- [ ] **Step 1: Re-run the count** on the PR 1 build: scored internal
      student-administrations with a goal key and no enrollment-bridge row, by
      year, region and module type.
- [ ] **Step 2: Test the first hypothesis:** the score's section comes from the
      resolver and the expectation's from the scaffold's `cc_dcid`. Count the
      misses where a bridge row exists for the same student and administration
      under another section.
- [ ] **Step 3: For each cause:** a code cause is fixed in the union (for
      example, internal rows take the resolver's section, with the Task 5
      before/after rerun); a source-data cause goes to 1 Asana task per source
      in the TEAMster project (Type `Ad Hoc`); anything left is named in the PR
      for Anthony.
- [ ] **Step 4: Verify** the Step 1 count is 0 or every remaining row is named.
- [ ] **Step 5: Commit, lint, open PR 2**, `Refs #6730`.

---

## PR 3: Move the goal key

### Task 7: The union attaches the goal key; the bridges expose it

**Files:**

- Modify: Task 3's union model and properties.
- Modify: both bridges and their properties (add `assessment_goal_key`, FK to
  `dim_assessment_goals` in `config.meta.foreign_key` or a constraint, per the
  bridge's materialization).

**Interfaces:**

- Produces: `assessment_goal_key` on the union and both bridges, through the
  `assessment_goal_key` macro, matched on the resolver's values:
  - internal: `module_type` (null-safe: `is not distinct from`),
    `powerschool_school_id`, `enrollment_academic_year`, `grade_level`,
    `subject_area`, `goal_scope = 'internal'`;
  - state: `powerschool_school_id`, `enrollment_academic_year`,
    `admin_module_code = state_assessment_code`, `goal_scope = 'state'`;
  - DIBELS: `powerschool_school_id`, `grade_level`, `academic_year`,
    `admin_period = administration_period`, `goal_scope = 'dibels'`. Null when
    no goal row matches.

- [ ] **Step 1: Write the failing unit test** `test_goal_key_per_family`: 1
      internal, 1 state, 1 DIBELS expectation, each with 1 matching goal row,
      and 1 internal expectation with no goal row → 3 keys and 1 null.
- [ ] **Step 2: Run it to verify it fails.**
- [ ] **Step 3: Implement** the 3 left joins in the union.
- [ ] **Step 4: Parity check** (the spec's blocking check): every scored row
      with a goal key on `main` reaches an enrollment-bridge row with the same
      goal key, joined on `student_section_enrollment_key` and
      `assessment_administration_key`. Expected: 0 misses, or every miss named
      in PR 2.
- [ ] **Step 5: Commit**: `feat(marts): goal keys on the expectation bridges`.

### Task 8: The fact drops the key; Cube reads goals through the expectation

**Files:**

- Modify:
  `src/dbt/kipptaf/models/marts/facts/fct_assessment_scores_enrollment_scoped.sql`
  (drop `assessment_goal_key`, the `goals` CTE and both goal joins)
- Modify: its properties yml
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_scores.yml`
  (replace the `student_assessment_goals` join with a many-to-one join to
  `student_assessment_expectations` on `student_section_enrollment_key` and
  `assessment_administration_key`)
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_expectations.yml`
  (add a many-to-one join to `student_assessment_goals` on
  `assessment_goal_key`)
- Modify: the views that expose goal members, so each routes 1 path
- Leave unchanged: `student_assessment_goal_counts.yml`,
  `student_assessment_goals_view`

- [ ] **Step 1: Snapshot before numbers** for the current and prior year: every
      DDI Suite `*_goal_differentiated`, `*_goal_distance`, `*_goal_status`
      measure, the State Testing Analysis Tool goal members (#6577), and the
      DIBELS goal measures, by region, grade and subject.
- [ ] **Step 2: Make the dbt and Cube changes.** Grep `src/cube/model/` for
      `assessment_goal_key` and every `student_assessment_goals.` member reached
      from scores; each must resolve through expectations.
- [ ] **Step 3: Build** the fact and both bridges; validate Cube per `cube-ops`,
      including that the 2 opposite joins between scores and expectations
      resolve with no diamond in any view.
- [ ] **Step 4: After numbers** equal the Step 1 numbers exactly.
- [ ] **Step 5: Check** the replacement claim: no scored row with
      `is_replacement` carries a goal key on `main`.
- [ ] **Step 6: Regenerate the marts reference** if
      `generate_marts_reference.py` output changes (`docs/`), lint, commit, open
      PR 3 with `Closes #6730`.
