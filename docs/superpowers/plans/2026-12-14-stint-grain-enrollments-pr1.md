# Stint Flags onto `dim_student_enrollments` (PR 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Move the 5 stint-level flags from `dim_student_enrollment_status` to
`dim_student_enrollments` so the default `pct_students_at_level` query no longer
joins the status dim and BigQuery can plan it.

**Architecture:** `dim_student_enrollments` already reads
`int_students__student_enrollments`, the flags' source, so it takes them over
directly. The status dim drops them. Cube moves the 5 members to the
`student_school_enrollments` cube and points `is_in_reporting_scope` there;
every view keeps the same public member names. The 3 Tableau enrollment models
read the flags from the stint dim.

**Tech Stack:** dbt (BigQuery), Cube YAML, pytest Cube schema tests.

**Spec:** `docs/superpowers/specs/2026-12-14-stint-grain-enrollments-design.md`
(PR 1 section).

**Worktree:**
`/workspaces/teamster/.claude/worktrees/cbini/fix/claude-stint-grain-enrollments`
(branch `cbini/fix/claude-stint-grain-enrollments`). Run every command from it;
use `git -C <worktree>` and `uv run`.

## Global Constraints

- The 5 moved columns: `is_out_of_district`, `is_504`, `is_sipps`,
  `is_tutoring`, `is_self_contained`. Homeroom (`homeroom_name`,
  `homeroom_section_number`) stays on the status dim in this PR.
- Values must not change. Today the status dim applies `coalesce(..., false)` to
  `is_504` and `is_out_of_district` only; the other 3 pass through, and Miami's
  `is_self_contained` stays null.
- No surrogate key changes. No materialization changes.
- Cube public member names in every view stay the same.
- Each moved dbt column keeps its description text and `contains_pii: true`;
  each Cube member keeps its description, `ai_context` and `contains_pii`. The
  dbt and Cube descriptions stay identical (TWINS in
  `tests/cube/test_cube_schema.py`).
- Invoke the `dbt-local-dev` skill before the first dbt command; the commands
  below assume its `--defer --favor-state` setup and absolute `--state` path.
- Commit messages and PR body say `Refs #6723`, never `Closes`: #6723 stays open
  for PR 2.

## Review Focus

1. Miami stints: `is_self_contained` must read null on
   `dim_student_enrollments`, not false (a filter on false would drop Miami).
   Pinned in Task 1's unit test.
2. A roster row with null `is_504` or `is_out_of_district` must read false, as
   the status dim does today. Pinned in Task 1's unit test.
3. NJ graduate placeholder rows (`grade_level = 99`, null `entrydate`) keep
   getting flags, as they did through the status dim. Pinned in Task 1's unit
   test.
4. A score with no stint (left join miss) stays in reporting scope, because
   `is_in_reporting_scope` coalesces a null `is_out_of_district`. Checked in
   Task 4's dry run and parity query.
5. Every view's folder lists and includes still resolve after the moves. Pinned
   by Task 3's Cube compile test.

---

### Task 1: Flags onto `dim_student_enrollments`, off the status dim

**Files:**

- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollments.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/properties/dim_student_enrollments.yml`
- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollment_status.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/properties/dim_student_enrollment_status.yml`

**Interfaces:**

- Produces: `dim_student_enrollments` columns `is_504`, `is_out_of_district`
  (bool, never null), `is_sipps`, `is_tutoring`, `is_self_contained` (bool,
  nullable). Tasks 2 and 3 read these names.
- Removes: the same 5 columns from `dim_student_enrollment_status`.

- [ ] **Step 1: Write the failing unit test**
      `test_student_enrollments_stint_flags` in `dim_student_enrollments.yml`,
      `format: sql` given for `ref('int_students__student_enrollments')` (same
      column set as the existing `test_student_enrollments_latest_flags` fixture
      plus the 5 flags), and `ref('int_students__schools')` with `rows: []`.
      Rows and expectations:

  | student_number | project    | year | entrydate  | grade | 504   | sipps | tutoring | self_contained | out_of_district | expect 504 | expect ood |
  | -------------- | ---------- | ---- | ---------- | ----- | ----- | ----- | -------- | -------------- | --------------- | ---------- | ---------- |
  | 1001           | kippnewark | 2026 | 2026-09-02 | 5     | false | true  | true     | true           | false           | false      | false      |
  | 1001           | kippmiami  | 2026 | 2026-09-02 | 5     | false | false | false    | null           | true            | false      | true       |
  | 1002           | kippnewark | 2026 | 2026-09-02 | 6     | null  | false | false    | false          | null            | false      | false      |
  | 1002           | kippnewark | 2026 | 2027-01-10 | 6     | true  | false | false    | false          | true            | true       | true       |
  | 1003           | kippnewark | 2027 | null       | 99    | null  | null  | null     | null           | null            | false      | false      |

  `expect` lists `academic_year`, `grade_level`, and all 5 flags on every row;
  `is_sipps`, `is_tutoring`, `is_self_contained` expect the input value
  unchanged (row 2's `is_self_contained` is null).

- [ ] **Step 2: Add the 5 flag columns to the existing
      `test_student_enrollments_latest_flags` fixture** as
      `cast(null as bool) as <flag>` on the first row and `null` on the rest, so
      its `format: sql` given still parses once the model reads them.

- [ ] **Step 3: Run the unit tests and confirm the new one fails**

  Run:
  `uv run dbt test --select "dim_student_enrollments,test_type:unit" --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`
  Expected: `test_student_enrollments_stint_flags` FAIL (columns missing);
  `test_student_enrollments_latest_flags` PASS.

- [ ] **Step 4: Add the columns to `dim_student_enrollments.sql`**:
      `enr.is_sipps`, `enr.is_tutoring`, `enr.is_self_contained` with the other
      plain `enr.` columns; `coalesce(enr.is_504, false) as is_504` and
      `coalesce(enr.is_out_of_district, false) as is_out_of_district` with the
      `coalesce` group (S6 order).

- [ ] **Step 5: Add the 5 column entries to `dim_student_enrollments.yml`**:
      `data_type: boolean`, the description copied verbatim from the status
      dim's entry, `contains_pii: true`, and the same `source_column` meta.

- [ ] **Step 6: Remove the 5 columns from the status dim**: from the
      `stint_flags` CTE and the final select of
      `dim_student_enrollment_status.sql` (keep `advisory_name`,
      `advisory_section_number`); from its properties file; from both unit
      tests' `int_students__student_enrollments` fixtures; and from the `expect`
      rows of `unit_dim_student_enrollment_status_student_flags`, which now
      asserts homeroom only. Rename that test
      `unit_dim_student_enrollment_status_homeroom` and cut its description to
      the homeroom cases.

- [ ] **Step 7: Run unit tests for both models**

  Run:
  `uv run dbt test --select "dim_student_enrollments dim_student_enrollment_status,test_type:unit" --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`
  Expected: all PASS.

- [ ] **Step 8: Commit**

  ```bash
  git -C <worktree> add src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollments.sql src/dbt/kipptaf/models/marts/dimensions/properties/dim_student_enrollments.yml src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollment_status.sql src/dbt/kipptaf/models/marts/dimensions/properties/dim_student_enrollment_status.yml
  git -C <worktree> commit -m "fix(dbt): move stint flags to dim_student_enrollments" -m "Refs #6723"
  ```

### Task 2: Tableau enrollment models read the flags from the stint dim

**Files:**

- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_all_year.sql`
- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_roster.sql`
- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_ade_daily.sql`

**Interfaces:**

- Consumes: Task 1's `dim_student_enrollments` flag columns.

- [ ] **Step 1: Repoint each moved flag** to the model's
      `dim_student_enrollments` alias (`e` in all_year and roster, `se` in
      ade_daily): `is_self_contained`, `is_504` and `is_out_of_district`
      wherever they are read from the status dim alias (`s`, `ss`, `ses`). Leave
      every other status column and the joins as they are.

- [ ] **Step 2: Build the 3 models and their tests**

  Run:
  `uv run dbt build --select rpt_tableau__enrollment_all_year rpt_tableau__enrollment_roster rpt_tableau__enrollment_ade_daily dim_student_enrollments dim_student_enrollment_status --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`
  Expected: all models and tests PASS.

- [ ] **Step 3: Commit**

  ```bash
  git -C <worktree> add src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_all_year.sql src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_roster.sql src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__enrollment_ade_daily.sql
  git -C <worktree> commit -m "fix(dbt): read enrollment flags from dim_student_enrollments in Tableau models" -m "Refs #6723"
  ```

### Task 3: Cube members move to `student_school_enrollments`

**Files:**

- Modify: `src/cube/model/cubes/students/student_school_enrollments.yml`
- Modify: `src/cube/model/cubes/students/student_enrollment_status.yml`
- Modify:
  `src/cube/model/cubes/student_assessments/student_assessment_scores.yml`
- Modify:
  `src/cube/model/views/student_assessments/student_assessment_scores_view.yml`
- Modify:
  `src/cube/model/views/student_assessments/student_assessment_expectations_view.yml`
- Modify:
  `src/cube/model/views/students/student_attendance_enrollment_daily_view.yml`
- Modify:
  `src/cube/model/views/students/student_attendance_enrollment_periods_view.yml`
- Modify: `tests/cube/test_cube_schema.py`

**Interfaces:**

- Consumes: Task 1's `dim_student_enrollments` flag columns.
- Produces: members
  `student_school_enrollments.{is_504, is_sipps, is_tutoring, is_self_contained, is_out_of_district}`.

- [ ] **Step 1: Update TWINS in `tests/cube/test_cube_schema.py`** (the test
      that fails first): the `("student_enrollment_status", "is_504")` entry and
      the 4 non-homeroom names in the `student_enrollment_status` comprehension
      at lines ~704-739 become
      `("student_school_enrollments", c): ("dim_student_enrollments", c)`.
      Homeroom entries stay.

- [ ] **Step 2: Install Cube packages and confirm the test fails**

  Run:
  `npm ci --prefix src/cube 2>&1 | tail -n 3 && uv run --with ruamel.yaml pytest tests/cube/test_cube_schema.py -q -rs 2>&1 | tail -n 15`
  Expected: TWINS failures for the 5 members; no skips.

- [ ] **Step 3: Move the 5 dimension blocks** verbatim (description,
      `ai_context`, `meta.contains_pii`, `public: true`) from
      `student_enrollment_status.yml` to `student_school_enrollments.yml`. Move
      the YAML comment above `is_out_of_district` with it.

- [ ] **Step 4: Repoint the scope filter**: in `student_assessment_scores.yml`,
      `is_in_reporting_scope` reads
      `{student_school_enrollments.is_out_of_district}`. Update the YAML comment
      above the member if it names the status cube.

- [ ] **Step 5: Move include names in each view** from the
      `...student_enrollment_status` include list to the
      `...student_school_enrollments` list on the same path (both lists are
      unprefixed in all 4 views; folder lists name members bare, so they stay):
  - scores view: `is_504`, `is_sipps`, `is_tutoring`, `is_self_contained`,
    `is_out_of_district`
  - expectations view: `is_504`, `is_sipps`, `is_tutoring`
  - attendance daily and periods views: `is_504`

- [ ] **Step 6: Clear stale references**

  Run:
  `rg -n "student_enrollment_status\.(is_504|is_sipps|is_tutoring|is_self_contained|is_out_of_district)" src/cube`
  Expected: no output.

- [ ] **Step 7: Run the Cube checks**

  Run:
  `uv run --with ruamel.yaml pytest tests/cube/test_cube_schema.py tests/cube/test_cube_pii_tags.py tests/test_sync_cube_descriptions.py -q -rs 2>&1 | tail -n 15 && uv run --with ruamel.yaml scripts/sync_cube_descriptions.py --check`
  Expected: all PASS, no skips, no drift.

- [ ] **Step 8: Commit** the 8 files by name, message
      `fix(cube): read stint flags from student_school_enrollments` and
      `Refs #6723`.

### Task 4: Verify the fix and open PR 1

**Files:** none changed (verification and PR).

- [ ] **Step 1: Value parity.** Build into dev (Task 2's command), then query
      with BigQuery MCP: join dev `dim_student_enrollments` to prod
      `kipptaf_marts.dim_student_enrollment_status` on `student_enrollment_key`
      and count rows where any of the 5 flags differs (`is distinct from`).
      Expected: 0, and the dev row count equals prod's `dim_student_enrollments`
      row count.

- [ ] **Step 2: Planning dry run.** Take Cube's SQL for `pct_students_at_level`
      by `mastery_level` (`mcp__claude_ai_Cube__sql`), drop the
      `student_enrollment_status` join, read `is_out_of_district` from the dev
      `dim_student_enrollments`, and dry-run it with `execute_sql_readonly`
      (`dryRun: true`). Expected: plans with no "query is too complex" error.

- [ ] **Step 3: Lint changed SQL, YAML and markdown**

  Run:
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed files> </dev/null 2>&1 | tail -n 20`
  Expected: no lint findings (formatting is left to the commit hook).

- [ ] **Step 4: Push and open the PR** from `.github/pull_request_template.md`,
      `Refs #6723` in the body, the attribution footer last. Reviewer Notes
      name: the Cube members' public names are unchanged; homeroom moves in PR
      2; post-merge Cube load of the measure is the done check.

- [ ] **Step 5: Watch CI and process `claude-review`** per `pr-ci-review`.
