# Bound the staff work history dates join: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Make every Cube query on staff work history read a bounded dates
input, so it costs ~18.6k slot-ms instead of ~8.5M, with unchanged results and
member names.

**Architecture:** A new private cube extends `dates` and replaces its SQL with a
bounded select of `dim_dates`. `staff_work_history` joins that cube under the
alias `dates`, so view paths and `dates_*` names stay. A dbt test guards the
2021-01-01 floor.

**Tech Stack:** Cube YAML (Tesseract, `@cubejs-backend` ^1.8.44), dbt
(BigQuery), pytest.

**Spec:**
`docs/superpowers/specs/2026-12-17-staff-work-history-dates-bound-design.md`

Worktree:
`/workspaces/teamster/.claude/worktrees/cbini/fix/claude-staff-work-history-dates-bound`.
Use absolute paths and `git -C <worktree>` on every call.

## Global Constraints

- Bound:
  `date_key BETWEEN DATE '2021-01-01' AND DATE_ADD(CURRENT_DATE('America/New_York'), INTERVAL 2 YEAR)`.
- No change to `dim_dates`, `src/cube/model/cubes/conformed/dates.yml`, or any
  other mart.
- No new dbt model.
- The cube's `sql:` reads 1 model with an explicit column list: no join,
  subquery, CTE, or `*` (`.claude/rules/cube-authoring.md`).
- Every `staff_directory` and `staff_pii` member keeps its current name.
- The 2021-01-01 floor comes from `int_people__staff_roster_history.sql:97-114`,
  which clamps work-history starts to that date.

## Review Focus

1. Inherited `dates` dimensions that read a column the bounded SELECT omits
   (`is_current_academic_year`, `school_week_*`, `date_timestamp`) must still
   compile and run. Task 1's test compiles every `dates_*` member both views
   expose.
2. `staff_pii` reaches dates through the same join, so it must keep its
   `dates_*` names too. Task 1's test covers both views.
3. A non-UTC query timezone must not shift the join. The ON clause must still
   compare `date_key` to DATE columns, never `date_day`. Task 1's test asserts
   this.
4. A query with no `dates_*` member must not join dates at all. That's Cube's
   default behavior and needs no test, but check one compiled query by eye in
   Task 1 Step 4.
5. Work history dated before 2021-01-01 would silently drop out of Cube. Task 2
   guards it.

---

### Task 1: Bounded dates cube and aliased join

**Files:**

- Create: `src/cube/model/cubes/staff/staff_work_history_dates.yml`
- Modify: `src/cube/model/cubes/staff/staff_work_history.yml` (the `dates` join
  and its comment, lines 15-34)
- Test: `tests/cube/test_cube_dry_run.py`

**Interfaces:**

- Produces: cube `staff_work_history_dates` (`public: false`, `extends: dates`).
  Join on `staff_work_history`: `name: staff_work_history_dates`,
  `alias: dates`, `relationship: one_to_many`, ON
  `{dates.date_key} BETWEEN {CUBE}.effective_start_date AND {CUBE}.effective_end_date`.

- [ ] **Step 1: Write the failing test**
      `test_staff_work_history_dates_are_bounded` in
      `tests/cube/test_cube_dry_run.py`. Parametrize over `staff_directory` and
      `staff_pii`. For each view, read its `dates_*` members from
      `view_member_names()` and compile one query with `count_employees` (on
      `staff_directory`) or no measure (on `staff_pii`), every `dates_*` member
      as a dimension, a filter `dates_academic_year equals 2025`, and
      `"timezone": "America/New_York"`. Security context:
      `{"groups": ["staff-directory"]}` for `staff_directory`; for `staff_pii`,
      the `staff-pii-all_in_scope` group with `allowed_abbreviations` and
      `allowed_department_groups` set to 1 value each. Assert: -
      `"1 = 0" not in sql` - `"DATE '2021-01-01'" in sql` -
      `"INTERVAL 2 YEAR" in sql` - the ON clause matches
      `` `dates`.date_key BETWEEN `staff_work_history`.effective_start_date ``
      and contains no `date_day`

- [ ] **Step 2: Run it and confirm it fails**

  Run:
  `cd <worktree> && uv run pytest tests/cube/test_cube_dry_run.py -k staff_work_history_dates -v`

  Expected: FAIL on `DATE '2021-01-01'`. If it fails on `1 = 0`, fix the
  security context first.

- [ ] **Step 3: Implement**

  New cube: `extends: dates`, `sql:` selecting exactly the `dim_dates` columns
  the `dates` dimensions read (`date_key`, `date_timestamp`, `academic_year`,
  `fiscal_year`, `is_current_academic_year`, `year_number`, `quarter_number`,
  `month_number`, `month_name`, `day_of_week`, `day_of_week_name`, `is_weekday`,
  `school_week_start_date`, `school_week_end_date`, `calendar_week_start_date`,
  `calendar_week_end_date`) with the bound from _Global Constraints_. Re-derive
  the list from `dates.yml` before writing. Add a YAML comment: why the bound
  sits in the input (BigQuery does not push an ON-clause bound into a LEFT range
  join), where the floor comes from, and that the cube carries no members of its
  own, so its `contains_pii` tags come from `dates`.

  Join: replace the `dates` join as in _Interfaces_. Rewrite its comment block:
  keep the #4298 raw-DATE-key reason, and replace the false "BigQuery filters
  dim_dates before the join" sentence with a pointer to
  `staff_work_history_dates`.

  Fallback, if `alias: dates` fails to compile or clashes with the `dates` cube:
  join `staff_work_history_dates` with no alias, and in both staff views change
  the `join_path` to `staff_work_history.staff_work_history_dates`, set
  `prefix: false`, and give each include `alias: dates_<member>`. The test is
  unchanged.

- [ ] **Step 4: Run the Cube suite**

  Run: `cd <worktree>/src/cube && npm ci` (once), then
  `cd <worktree> && uv run pytest tests/cube/ -v 2>&1 | tail -n 30`

  Expected: all pass and none skip. A skipped compile test means `node_modules`
  is missing. Print the compiled SQL for one `staff_directory` query with no
  `dates_*` member and confirm it has no dates join.

- [ ] **Step 5: Measure against BigQuery**

  Compile the #6898 query (`count_employees` by `dates_academic_year` and
  `position_title`, years 2023-2025, `position_title contains Teacher`) with
  `compile_sql`, then run it with the BigQuery MCP (`execute_sql_readonly`,
  project `teamster-332318`). Do the same for year 2025 alone.

  Expected: 25 rows for 3 years, matching main's result (rows are aggregates;
  compare counts only, post none). `totalSlotMs` under 60,000 for both, and the
  1-year query within 2x of the 3-year one.

- [ ] **Step 6: Lint and commit**

  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed files> </dev/null`
  from the worktree, then commit
  `fix(cube): bound the dates input of the staff work history join` with
  `Refs #6898`.

### Task 2: Guard the 2021-01-01 floor in dbt

**Files:**

- Modify:
  `src/dbt/kipptaf/models/marts/dimensions/properties/dim_staff_work_history.yml`

- [ ] **Step 1: Add the test**

  A model-level `dbt_utils.expression_is_true` with
  `expression: "effective_start_date >= '2021-01-01'"`, following the shape in
  `dim_work_assignment_primary.yml`. Severity error. Its description says Cube's
  `staff_work_history_dates` floors dates at 2021-01-01, so earlier periods
  would drop out of every staff query.

- [ ] **Step 2: Run it**

  `uv run dbt deps --project-dir <worktree>/src/dbt/kipptaf` (own Bash call),
  then
  `uv run dbt test --select dim_staff_work_history --project-dir <worktree>/src/dbt/kipptaf 2>&1 | tail -n 20`
  (invoke `dbt-local-dev` first for the defer flags).

  Expected: PASS. Prod's minimum `effective_start_date` is 2021-01-01.

- [ ] **Step 3: Lint and commit**

  Trunk check the YAML, then commit
  `test(dbt): guard the staff work history start-date floor` with `Refs #6898`.

### Task 3: Branch check in Cube Cloud and PR

- [ ] **Step 1:** Push, open the PR from `.github/pull_request_template.md` with
      `Closes #6898`, and run the measurements from Task 1 Step 5 in the PR
      body.
- [ ] **Step 2:** Ask the user to add the branch in Cube Cloud Dev Mode (Claude
      cannot) and to run the #6898 query there. Expected: it succeeds and
      returns the Step 5 counts.
