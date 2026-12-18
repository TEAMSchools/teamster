# Recruitment demos-vs-goal view Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build dbt models that count completed demos per school per live week
against the weekly goal, plus a meeting-level model for the organizer filter and
the "Needs a school" table, for the Recruitment Dashboard.

**Architecture:** 2 new Google Sheets external sources feed 2 staging models. 2
domain intermediates in `models/people/intermediate/` hold the logic, and 2 thin
`rpt_tableau__` models expose them to the `recruitment_dashboard` exposure.

**Tech Stack:** dbt (BigQuery), kipptaf project, dbt unit tests.

**Spec:**
`docs/superpowers/specs/2026-12-18-recruitment-demos-vs-goal-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-recruitment-demos-vs-goal`
  (`WT` below). Every `git` call uses `git -C $WT`; every path is absolute.
- dbt runs as `uv run dbt ... --project-dir $WT/src/dbt/kipptaf`. Invoke the
  `dbt-local-dev` skill before the first build. Use `--target dev` only.
  `--target staging` and `--target prod` writes are the user's.
- Sheet:
  `https://docs.google.com/spreadsheets/d/1JPMDSGcdil-ineSk3BZJRnqyms-XXXp2s7vNJeyQp7Q`,
  tabs `interview_events` and `weekly_goals`.
- `start_time` parses with `safe.parse_datetime('%Y-%m-%d %H:%M', ...)`. It
  handles single-digit hours, and there is no time zone conversion.
- `week_start` = `date_trunc(date(start_time), week(monday))`.
- Count only `counts_as_demo` = true rows. Add no other filter.
- Biweekly: completed = this row's own week count + the previous `weekly_goals`
  row's OWN week count for the same school, ordered by `week_start_date`. A dead
  week has no row. Weekly: completed = own count.
- `is_goal_met` = `demos_completed >= goal_completed`, null when
  `goal_completed` is null.
- `is_missing_school` = `school is null and event_type != 'Phone Interview'`.
- PII: `config.meta.contains_pii: true` on `event_id`, `candidate_name`,
  `candidate_key`, `subject`, `organizer`, `logged_by` in every model that
  carries them. No applicant or staff names in commits, PR text, or issue
  comments.
- Unit test fixtures use school names `Alpha` and `Beta`, never real data.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and
  reference `Refs #6948`. Stage with `git -C $WT add <paths>`.

## Review Focus

1. A school name in `interview_events` that does not match `weekly_goals` (alias
   drift) silently drops demos from the count. Expect a warn test that lists the
   unmatched names (Task 1).
2. A `start_time` value that does not parse leaves `week_start` null, and the
   meeting is never counted. Expect a warn `not_null` test on `start_time` (Task
   1).
3. The biweekly sum must add the previous row's OWN count, not its already
   summed count, or a long biweekly run snowballs. The unit test pins it with 3
   biweekly rows (Task 2).
4. A demo in a dead week is in no window and never counts. The unit test pins
   that it does not leak into the next live week's own count (Task 2).
5. Google Sheets returns its full grid, so empty rows land as null-key rows. The
   staging `where` filters drop them, and the uniqueness tests catch a
   regression (Task 1).

---

### Task 1: Sources and staging models

**Files:**

- Modify: `$WT/src/dbt/kipptaf/models/google/sheets/sources-external.yml` (add 2
  entries after `src_google_sheets__recruitment__school_projections`)
- Create:
  `$WT/src/dbt/kipptaf/models/google/sheets/staging/stg_google_sheets__recruitment__interview_events.sql`
- Create:
  `$WT/src/dbt/kipptaf/models/google/sheets/staging/stg_google_sheets__recruitment__weekly_goals.sql`
- Create: the 2 matching `properties/*.yml` files in the same folder

**Interfaces:**

- Produces `stg_google_sheets__recruitment__interview_events`, 1 row per
  `event_id`. Columns: every sheet column, with `start_time`, `end_time`,
  `canceled_at`, `created_at`, `last_modified_at`, `logged_at` as `datetime`,
  `is_canceled` and `counts_as_demo` as `bool`, plus `week_start` (`date`).
- Produces `stg_google_sheets__recruitment__weekly_goals`, 1 row per `school`
  and `week_start_date`. Columns: `week_start_date` (`date`), `event_type`,
  `school`, `region`, `seats` (`int64`), `goal_completed` (`int64`), `notes`,
  `cadence`.

- [ ] **Step 1: Add the 2 sources.** Copy the `school_projections` entry's
      shape: same URI, `skip_leading_rows: 1`, `sheet_range` set to the tab
      name, Dagster `asset_key` `[kipptaf, google, sheets, recruitment, <tab>]`.
      Declare `columns:` at the source level, parallel to `external:`. All
      columns are `STRING` except `is_canceled` and `counts_as_demo` (`BOOL`),
      and `seats` and `goal_completed` (`INT64`).
- [ ] **Step 2: Write both staging models.** Use `select * replace (...)` for
      the parses. Filter `where event_id is not null` and
      `where week_start_date is not null`. `week_start_date` parses with
      `parse_date('%Y-%m-%d', ...)`.
- [ ] **Step 3: Write both properties files.** Every column gets `data_type` and
      `description`, and PII columns get the tag from Global Constraints. Every
      test sets `config: severity` explicitly:
  - `interview_events`: `unique` on `event_id` (error); `not_null` on
    `start_time` (warn, description: the recruitment skill wrote a `start_time`
    that does not match `YYYY-MM-DD H:MM`, so fix the skill); `relationships`
    from `school` to `ref("stg_google_sheets__recruitment__weekly_goals")` field
    `school`, `config.where: school is not null` (warn, description: the school
    short name does not match `weekly_goals`, so fix `school_aliases` or the
    goals tab).
  - `weekly_goals`: `dbt_utils.unique_combination_of_columns` on `school` and
    `week_start_date` (error).
- [ ] **Step 4: Stage and build in dev.** Run
      `uv run dbt run-operation stage_external_sources --args "select: google_sheets.src_google_sheets__recruitment__interview_events google_sheets.src_google_sheets__recruitment__weekly_goals" --target dev --project-dir $WT/src/dbt/kipptaf`,
      then build both staging models into dev per `dbt-local-dev`. Expected:
      both build, the error tests pass, and the warn tests report 0 or list
      rows.
- [ ] **Step 5: Spot-check with BigQuery.** Query the dev
      `stg_google_sheets__recruitment__interview_events`. Expected: no null
      `start_time`; `week_start` is a Monday on every row; `counts_as_demo` is a
      `bool`.
- [ ] **Step 6: Lint and commit.** Run
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
      from `$WT`, fix the lint findings, then commit:
      `feat(google-sheets): stage recruitment interview_events and weekly_goals`.

### Task 2: Domain intermediates with the biweekly logic

**Files:**

- Create:
  `$WT/src/dbt/kipptaf/models/people/intermediate/int_people__recruitment_interview_events.sql`
- Create:
  `$WT/src/dbt/kipptaf/models/people/intermediate/int_people__recruitment_demo_goals.sql`
- Create: the 2 matching files in `models/people/intermediate/properties/`

**Interfaces:**

- Consumes: both Task 1 staging models.
- Produces `int_people__recruitment_interview_events`: every staging column plus
  `is_missing_school` (`bool`). Unique on `event_id`.
- Produces `int_people__recruitment_demo_goals`, 1 row per `school` and
  `week_start_date`: `week_start_date`, `school`, `region`, `event_type`,
  `cadence`, `seats`, `goal_completed`, `notes`, `demos_completed_in_week`
  (`int64`, the row's own count, 0 when none), `demos_completed` (`int64`, after
  the biweekly sum), `is_goal_met` (`bool`). It reads
  `int_people__recruitment_interview_events`, not the events staging model.

- [ ] **Step 1: Write the failing unit test**
      `test_int_people__recruitment_demo_goals_cadence` in the demo goals
      properties file. Both `given` inputs use `format: sql`, because the
      upstream relations do not exist in the warehouse yet. Fixtures:
  - `weekly_goals`: `Alpha` weekly, 2027-01-11 goal 1 and 2027-01-18 goal 1.
    `Beta` biweekly, 2027-02-08 goal 1, 2027-02-22 goal 0, 2027-03-01 goal null.
    There is no `Beta` row for 2027-02-15, so that is a dead week.
  - `interview_events`: `Alpha` 2 rows `counts_as_demo` true with `week_start`
    2027-01-11, and 1 row false with `week_start` 2027-01-18. `Beta` 1 row true
    with `week_start` 2027-02-08, and 1 row true with `week_start` 2027-02-15.
  - `expect` (`school`, `week_start_date`, `demos_completed_in_week`,
    `demos_completed`, `is_goal_met`):

    | school | week_start_date | in week | completed | met   |
    | ------ | --------------- | ------- | --------- | ----- |
    | Alpha  | 2027-01-11      | 2       | 2         | true  |
    | Alpha  | 2027-01-18      | 0       | 0         | false |
    | Beta   | 2027-02-08      | 1       | 1         | true  |
    | Beta   | 2027-02-22      | 0       | 1         | true  |
    | Beta   | 2027-03-01      | 0       | 0         | null  |

- [ ] **Step 2: Run it and watch it fail.** Run
      `uv run dbt test --select test_int_people__recruitment_demo_goals_cadence --target dev --project-dir $WT/src/dbt/kipptaf`.
      Expected: FAIL, because the model does not exist.
- [ ] **Step 3: Write `int_people__recruitment_interview_events`.** It
      enumerates the staging columns and adds `is_missing_school`.
- [ ] **Step 4: Write `int_people__recruitment_demo_goals`.** Use 1 CTE to count
      by `school` and `week_start` where `counts_as_demo`, 1 CTE to left join
      from goals with `coalesce(..., 0)` as `demos_completed_in_week` and add
      `lag(demos_completed_in_week) over (partition by school order by     week_start_date)`,
      and a final select for `demos_completed` (S15: `if` on
      `cadence = 'biweekly'`, with `coalesce` on the lag) and `is_goal_met`.
      Precompute the lag as a named column so no expression nests more than 1
      level (S8).
- [ ] **Step 5: Write both properties files.** Add descriptions on every column,
      PII tags on the events model, and grain tests at `severity: error`:
      `unique` on `event_id`, and `unique_combination_of_columns` on `school`
      and `week_start_date`.
- [ ] **Step 6: Run the unit test and the builds.** Run the unit test from Step
      2 (expected: PASS), then build both intermediates into dev (expected:
      grain tests pass).
- [ ] **Step 7: Check the acceptance counts.** Query the dev
      `int_people__recruitment_interview_events` for `counts_as_demo` rows,
      grouped by `school` and `week_start`. Expected: week of 2026-11-30 Rise 1;
      2026-12-07 Rise 1, TEAM 1; 2026-12-14 LSM 1, Seek 1, TEAM 1. The data can
      grow as more recruiters sync, so the counts must be at least these.
- [ ] **Step 8: Lint and commit.**
      `feat(people): add recruitment demo goals intermediates`.

### Task 3: Tableau extracts and exposure

**Files:**

- Create:
  `$WT/src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__recruitment_demo_goals.sql`
- Create:
  `$WT/src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__recruitment_interview_events.sql`
- Create: the 2 matching files in `models/extracts/tableau/properties/`
- Modify: `$WT/src/dbt/kipptaf/models/exposures/tableau.yml` (the
  `recruitment_dashboard` `depends_on` list)

**Interfaces:**

- Consumes: both Task 2 intermediates.
- Produces 2 contracted views that list every intermediate column explicitly
  (A9), with no logic.

- [ ] **Step 1: Write both `rpt_` models** as explicit column lists over their
      intermediate.
- [ ] **Step 2: Write both properties files.** Use full contracts (`data_type`
      on every column) plus descriptions and PII tags. Grain tests at
      `severity: error`: `unique` on `event_id`, and
      `unique_combination_of_columns` on `school` and `week_start_date`.
- [ ] **Step 3: Add both models** to `recruitment_dashboard.depends_on`, keeping
      the 2 existing refs.
- [ ] **Step 4: Build `+` the 2 intermediates into dev.** Expected: both `rpt_`
      models build, the contracts pass, and the grain tests pass. Then run
      `uv run python $WT/scripts/check_dbt_standard.py` per its `--help`.
      Expected: no new violations for the 6 new models.
- [ ] **Step 5: Lint, commit, push.**
      `feat(tableau): add recruitment demo goals extracts`, then
      `git -C $WT push`.
- [ ] **Step 6: Stage the new sources for CI.** dbt Cloud CI cannot read the 2
      new externals until they exist in `zz_stg_kipptaf_google_sheets`. That
      write touches shared datasets, so ask the user for the go-ahead first.
      Then, in its own Bash call, run
      `uv run dbt run-operation stage_external_sources --args "select: google_sheets.src_google_sheets__recruitment__interview_events google_sheets.src_google_sheets__recruitment__weekly_goals" --target staging --project-dir $WT/src/dbt/kipptaf`.
