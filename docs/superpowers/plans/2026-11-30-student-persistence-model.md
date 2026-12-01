# Student Persistence Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `rpt_tableau__student_persistence`, one row per student per
October 1 cohort year for every year in the enrollment history, so a Tableau
workbook can replace the function of the Ops Dashboard's 2 attrition tabs.

**Architecture:** 2 domain intermediate tables (`int_students__persistence`,
`int_students__persistence_exits`) feed 1 reporting view. Finalsite withdrawal
answers arrive through a new package model and a kipptaf candidate model. A
2-part Google Sheet crosswalk and a daily snapshot supply codes and the
first-recorded date.

**Tech Stack:** dbt on BigQuery, Dagster, Google Sheets external tables,
Tableau.

**Spec:**
`docs/superpowers/specs/2026-10-30-student-persistence-model-design.md`. The
"Revision 2026-11-30" section overrides later sections where they disagree. Refs
#6195 and #6529.

## Global Constraints

- Work in the worktree
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-student-persistence-model`.
  Use absolute paths and `git -C <worktree>`. Always `uv run`.
- Before any dbt command, invoke the `dbt-local-dev` skill. From a worktree,
  `--state` is absolute: `/workspaces/teamster/src/dbt/<project>/target/prod`.
- Read every file under `src/dbt/` with the Read tool so the path rules load.
  Follow `.claude/rules/dbt-sql.md` (no `qualify`, no import CTEs, no
  `group by all`, S6 select order), `dbt-yaml.md`, and `dbt-architecture.md`.
- The intermediates read `int_students__student_enrollments`, never
  `int_extracts__student_enrollments` (A12).
- Join unioned regional models on `_dbt_source_project` (A10).
- No dedup in a domain `int_` (A5). A pick that is the business rule declares
  `config.meta.standard_exempt: {A5: <reason>}`.
- No seeds. Lookup data lives in a Google Sheet.
- `rpt_tableau__student_persistence` is a view with an enforced contract, no
  `select *`, and only `error` tests.
- Tag PII columns `config.meta.contains_pii: true` per
  `.claude/rules/ferpa-pii.md`: student name, student number, demographics,
  free-text comments, new-school fields, and student-level outcomes.
- The SIS exit code counts as a reason only in cohort years before 2026. Hold
  2026 in one place, with a comment naming it (S20).
- Never commit student-level values. Acceptance output is aggregates only.
- Commit messages follow conventional commits and end with the co-author line.
  Stage with `git add -u` plus named new files.

## Review Focus

1. A student leaves in December and returns in March of the same cohort year:
   one row, "Active". Test in Task 4.
2. A 2026-27 leaver has an SIS exit code and no Finalsite reason:
   `exit_reason_source` is `None` and the `sis_exit_` columns are filled. Test
   in Task 6.
3. A Finalsite reason has a prefix the model does not know: `exit_category` is
   "Unmapped" and `is_exit_reason_unmapped` is true; the row is kept. Test in
   Task 6.
4. One student number matches 2 Finalsite contacts: the cohort row stays unique,
   and the pick is the same on every run. Test in Task 5.
5. An open cohort before the SIS holds next year's grade list: the terminal
   grade comes from the current year's list, and a Finalsite-only grade row is
   ignored. Test in Task 4.

---

## Prerequisites (a person must do these)

- [x] **P1 to P3: The crosswalk sheet exists and is filled** from the Ops
      workbook, as the spec's "Revision 2026-12-01" records. Spreadsheet id
      `1uQIq6ZT9uWNKIWTqrLJyzPEJ3otc8ILV-tz1Hwtxpx4`. Its 2 tabs are named for
      their sources, so each `sheet_range` is the tab name.
- [ ] **P4: Share the sheet** with the service account the pipeline reads Google
      Sheets with. Task 3 cannot build until this is done.
- [ ] **P5: Skim the Finalsite tab's codes.** They were matched to the R, N, and
      U codes by wording, and 2 reasons are blank.

Tasks 1, 2, 4, and 5 do not depend on the prerequisites. Tasks 3 and 6 need P4.

---

## PR 1: Finalsite package (its own branch from `origin/main`)

Ask the user for a worktree or branch switch before creating
`anthonygwalters/feat/claude-finalsite-withdrawal-fields`. PR 1 must merge and
materialize in prod for all 4 regions before Task 2 starts.

### Task 1: School-year withdrawal values in the Finalsite package

**Files:**

- Create:
  `src/dbt/finalsite/models/api/intermediate/int_finalsite__contacts__track_attributes.sql`
- Create:
  `src/dbt/finalsite/models/api/intermediate/properties/int_finalsite__contacts__track_attributes.yml`
- Modify:
  `src/dbt/finalsite/models/api/intermediate/int_finalsite__contact_custom_attributes.sql`
  (add `withdrawal_reason_notes_txt` beside `withdraw_reason_notes_txt` in both
  the select list near line 222 and the pivot list near line 480)
- Modify: its properties yml (add the column, `data_type: string`)
- Modify: `src/dbt/finalsite/CLAUDE.md` (add the new model to the list)

**Interfaces:**

- Produces `int_finalsite__contacts__track_attributes`, one row per
  `finalsite_enrollment_id`, `school_year_start` (int64), `field_name`:
  `finalsite_enrollment_id` string, `school_year_start` int64, `field_name`
  string, `value_string` string, `value_boolean` bool. Rows with a null
  `school_year.start_year` are dropped. All fields are kept, not only withdrawal
  fields, so a new form field needs no package change.
- Produces `withdrawal_reason_notes_txt` (string) on
  `int_finalsite__contact_custom_attributes`.
- Leaves `int_finalsite__contact_track_attributes` unchanged.

- [ ] **Step 1: Write the uniqueness test.** In the new yml,
      `dbt_utils.unique_combination_of_columns` on
      `[finalsite_enrollment_id, school_year_start, field_name]` with
      `severity: error`, and `not_null` on all 3.
- [ ] **Step 2: Write the model.** Unnest `track_attributes` from
      `stg_finalsite__contacts`, alias `a.value.string_value as value_string`
      (AL09 trap), `a.school_year.start_year as school_year_start`.
- [ ] **Step 3: Add the notes field to the custom-attributes pivot.**
- [ ] **Step 4: Build through one district and check.** Run:
      `uv run dbt build --select int_finalsite__contacts__track_attributes int_finalsite__contact_custom_attributes --project-dir src/dbt/kippnewark --target dev --defer --state /workspaces/teamster/src/dbt/kippnewark/target/prod`
      Expected: both models and all tests pass. If the uniqueness test fails, a
      contact repeats a field within a year: report the count and stop.
- [ ] **Step 5: Lint, commit, push, open PR 1** with `Refs #6195`.

---

## PR 2: kipptaf (this branch)

### Task 2: kipptaf sources and union wrappers

**Files:**

- Modify: `src/dbt/kipptaf/models/finalsite/sources-kippnewark.yml`,
  `sources-kippcamden.yml`, `sources-kipppaterson.yml`, `sources-kippmiami.yml`
  (add `int_finalsite__contacts__track_attributes` to all 4; add
  `int_finalsite__contact_custom_attributes` to the 3 New Jersey files; copy the
  existing table entry pattern with `group: finalsite`)
- Create:
  `src/dbt/kipptaf/models/finalsite/intermediate/int_finalsite__contacts__track_attributes.sql`
  and its properties yml
- Modify:
  `src/dbt/kipptaf/models/finalsite/intermediate/int_finalsite__contact_custom_attributes.sql`
  (union all 4 regions; update the header comment)

**Interfaces:**

- Consumes PR 1's 2 package models, materialized in prod.
- Produces kipptaf `int_finalsite__contacts__track_attributes` and a 4-region
  `int_finalsite__contact_custom_attributes`, each with `_dbt_source_project`.

- [ ] **Step 1: Confirm the 3 Focus consumers still filter to Miami.** Read
      `rpt_focus__demographics.sql`, `rpt_focus__student_enrollment.sql`, and
      `rpt_focus__contacts.sql` in `models/extracts/focus/`. Each must inner
      join `int_finalsite__contact_id_attributes` with
      `focus_student_id_prefixed is not null`. If one does not, stop.
- [ ] **Step 2: Add the source entries and wrappers.** Copy
      `int_finalsite__contact_id_attributes.sql` for the 4-region
      `union_relations` shape. Wrapper yml: `unique_combination_of_columns` on
      the Task 1 grain for the new wrapper; keep `unique` and `not_null` on
      `finalsite_enrollment_id` for the widened one.
- [ ] **Step 3: Compile against staging.** Run:
      `uv run dbt compile --select int_finalsite__contacts__track_attributes int_finalsite__contact_custom_attributes --project-dir src/dbt/kipptaf --target staging`
      Expected: compiled SQL lists real columns for every region. The `zz_stg_`
      copies are stale until refreshed; refreshing them is a shared write, so
      ask the user before running the `dbt clone` in
      `.claude/rules/dbt-models.md`.
- [ ] **Step 4: Build and test in dev, then commit.** Expected: uniqueness on
      `finalsite_enrollment_id` holds across 4 regions, and the 3 `rpt_focus__*`
      row counts match prod.

### Task 3: Crosswalk sources and staging

**Files:**

- Modify: `src/dbt/kipptaf/models/google/sheets/sources-external.yml` (2
  entries, modeled on `src_google_sheets__finalsite__status_crosswalk`, with
  source-level `columns:`)
- Create:
  `models/google/sheets/staging/stg_google_sheets__finalsite__exit_reason_crosswalk.sql`
  and `stg_google_sheets__students__sis_exit_codes.sql`, with properties ymls

**Interfaces:**

- Produces `stg_google_sheets__finalsite__exit_reason_crosswalk`:
  `finalsite_exit_reason` string, `valid_from` date, `exit_reason_code` string,
  `is_controllable` bool, `regions_used` string.
- Produces `stg_google_sheets__students__sis_exit_codes`: `code_field` string
  (`exit_code_ts`, `exit_code_kf`, or `exitcode`), `code` string,
  `sis_exit_code_label` string, `sis_exit_group` string, `sis_exit_code_type`
  string, `is_controllable` bool, `sis_exit_timing` string, `ops_timing_group`
  string.
- Declare every sheet column as a string at the source level, and cast in
  staging. `code` must stay a string so "01" does not become 1.

- [ ] **Step 1: Write the tests.** Uniqueness at `severity: error` on
      `[finalsite_exit_reason, valid_from]` and on `[code_field, code]`.
      `not_null` on `sis_exit_code_label` where `code_field = 'exit_code_ts'`.
      `accepted_values` on `code_field` (the 3 values), on `sis_exit_timing`
      (`Mid-year`, `End of year`, `Summer`, or null), and on
      `sis_exit_code_type` (`Controllable`, `Non Controllable`, `Unknown`,
      `Legacy Code`, or null).
- [ ] **Step 2: Write both staging models.** Filter phantom rows with
      `where finalsite_exit_reason is not null` and `where code is not null`.
- [ ] **Step 3: Stage the externals and build.** Run
      `uv run dbt run-operation stage_external_sources --project-dir src/dbt/kipptaf --target dev --args "select: google_sheets.src_google_sheets__finalsite__exit_reason_crosswalk google_sheets.src_google_sheets__students__sis_exit_codes"`,
      then build both models. Expected: tests pass with the sheet's rows.
- [ ] **Step 4: Commit.**

### Task 4: `int_students__persistence`

**Files:**

- Create:
  `src/dbt/kipptaf/models/students/intermediate/int_students__persistence.sql`
- Create: `.../properties/int_students__persistence.yml` (config
  `materialized: table`; uniqueness, value tests, unit tests)

**Interfaces:**

- Consumes `int_students__student_enrollments` (`student_number`,
  `academic_year`, `_dbt_source_project`, `region`, `schoolid`, `school_name`,
  `school_abbreviation`, `grade_level`, `entrydate`, `exitdate`, `exitcode`,
  `exit_code_kf`, `exit_code_ts`, `exitcomment`, `is_enrolled_oct01`,
  `is_enrolled_oct15`, `is_enrolled_oct01_stint`, `rn_year`, `lastfirst`,
  `gender`, `spedlep`, `lep_status`, `year_in_network`),
  `int_students__calendar_day` (`insession = 1`, per `schoolid`,
  `_dbt_source_project`, `academic_year`), and `int_students__school_directory`
  (`school_source = 'sis'` rows only).
- Produces one row per `academic_year`, `student_number`:
  - Placement: `academic_year`, `academic_year_display`, `_dbt_source_project`,
    `region`, `schoolid`, `school_name`, `school_abbreviation`, `grade_level`,
    `oct01_region`, `oct01_schoolid`, `oct01_school_name`,
    `oct01_school_abbreviation`, `oct01_grade_level`.
  - Student: `student_number`, `student_name` (from `lastfirst`), `gender`,
    `iep_status`, `spedlep`, `ml_status`, `year_in_network`,
    `years_at_kipp_group`.
  - Enrollment: `entrydate` (first of the year), `exitdate` (last enrollment),
    `is_enrolled_oct01`, `is_enrolled_oct15`, `is_late_joiner`,
    `counts_toward_oct01_persistence`.
  - Outcome: `persistence_status`, `is_attrition`, `is_outcome_final`,
    `is_terminal_grade`, `data_through_date`.
  - For Task 6: `school_last_day`, `next_year_first_day`, `last_exitcode`,
    `last_exit_code_kf`, `last_exit_code_ts`, `last_exitcomment`,
    `next_year_exitdate`, `next_year_exitcode`, `next_year_exitcomment`.
- "Today" is `current_date('{{ var("local_timezone") }}')`, replaced by
  `date('{{ var("persistence_as_of_date") }}')` when that var is set. The var
  exists only so unit tests can fix the date; do not add it to
  `dbt_project.yml`.
- Rules, all from the spec: cohort years are those with October 1 on or before
  today. A cohort is final when today is on or after October 1 of the next year.
  `data_through_date` is today minus 1 day when open, and September 30 of the
  next year when final. Status rules are the table in _Population and outcome_.
  `school_last_day` falls back to June 1 of `academic_year + 1` when the
  calendar has no rows. `iep_status` is "Has IEP" when `spedlep like 'SPED%'`,
  else "No IEP"; `ml_status` is "ML" when `lep_status`, else "Not ML".
  `years_at_kipp_group` is "1st year" for 1, "2-3 years" for 2 and 3, "4+ years"
  for 4 and up.

- [ ] **Step 1: Write the data tests.** Uniqueness on
      `[academic_year, student_number]` at `severity: error`. `accepted_values`
      on `persistence_status`: `Persisted`, `Completed terminal grade`, `Left`,
      `Active`. `expression_is_true`:
      `is_attrition = (persistence_status = 'Left')`;
      `not (is_outcome_final and persistence_status = 'Active')`;
      `data_through_date is not null`.
- [ ] **Step 2: Write the unit tests** (each sets `persistence_as_of_date` and
      `current_academic_year` through `overrides.vars`):
  - `test_persistence_oct01_roll`: as of 2027-09-30 the 2027 cohort has no row;
    as of 2027-10-01 it does, and 2026 turns final.
  - `test_persistence_open_cohort_statuses`: as of 2026-12-15, a student
    enrolled today is "Active"; a student who withdrew 2026-11-10 with no
    current enrollment is "Left".
  - `test_persistence_leave_and_return_same_year` (Review Focus 1): stints
    2026-09-01 to 2026-12-10 and 2027-03-01 to 2027-06-20, as of 2027-04-01: one
    row, "Active", `exitdate` 2027-06-20.
  - `test_persistence_final_cohort_statuses`: as of 2026-11-01 for cohort 2025:
    enrolled on 2026-10-01 is "Persisted"; a grade 8 student in a region whose
    2026 SIS list stops at 8, exited on the last day, is "Completed terminal
    grade"; otherwise "Left".
  - `test_persistence_terminal_grade_ignores_finalsite_rows` (Review Focus 5):
    open cohort 2026; the directory holds 2027 rows only with
    `school_source = 'finalsite'` for grades K to 3; a grade 4 student in a
    region whose 2026 SIS list runs K to 8 has `is_terminal_grade` false.
  - `test_persistence_late_joiner`: first enrollment 2026-10-05:
    `is_late_joiner` true, `counts_toward_oct01_persistence` false, `oct01_`
    columns null.
- [ ] **Step 3: Run the unit tests and see them fail.** Run:
      `uv run dbt test --select "int_students__persistence,test_type:unit" --project-dir src/dbt/kipptaf --target dev`
      Expected: FAIL, model not found.
- [ ] **Step 4: Write the model.** Port the population logic from the
      `student_year` and `last_stint` CTEs of
      `teamster-332318.ldesimon_dev.student_persistence_2627_interim` (read the
      SQL from `INFORMATION_SCHEMA.VIEWS`), replacing its hard-coded year and
      `qualify` with the rules above.
- [ ] **Step 5: Run unit tests, then build.** Unit tests PASS. Then
      `uv run dbt build --select int_students__persistence --project-dir src/dbt/kipptaf --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`.
      If uniqueness fails, a student number repeats across regions in a year:
      report the counts by year and stop, because the grain decision is the
      user's.
- [ ] **Step 6: Check 2 numbers through the BigQuery MCP** (aggregates only):
      cohort 2026 `counts_toward_oct01_persistence` count and "Left" count equal
      the same-day values from `ldesimon_dev.student_persistence_2627_interim`;
      cohort 2025 persisted is 8,491 within late SIS edits.
- [ ] **Step 7: Commit.**

### Task 5: `int_finalsite__contact_withdrawals` (candidate answers)

**Files:**

- Create:
  `src/dbt/kipptaf/models/finalsite/intermediate/int_finalsite__contact_withdrawals.sql`
  and its properties yml (config `materialized: table`)

**Interfaces:**

- Consumes Task 2's 2 wrappers, kipptaf `int_finalsite__contact_id_attributes`
  (`powerschool_student_number`, `focus_student_id_prefixed`), and
  `stg_finalsite__status_report` (latest of the 6 withdrawal status timestamps
  per `finalsite_enrollment_id`, as in the interim view's `finalsite_status`
  CTE).
- Produces one row per `_dbt_source_project`, `student_number`,
  `school_year_start`, where `school_year_start` is the value's school year, or
  -1 for the contact-level value: `student_number` int64, `region`,
  `finalsite_enrollment_id`, `is_contact_level` bool, `reason`, `category`,
  `notes`, `transfer_type`, `fl_state_withdraw_code`, `new_school_name`,
  `new_school_city`, `new_school_state`, `last_attended_date` date, `form_date`
  date (status timestamp date, else `last_attended_date`).
- Field names: `withdrawal_reason_ss`, `categories_withdraw_reasons_ss`,
  `withdrawal_reason_notes_txt` or `withdraw_reason_notes_txt`,
  `withdrawal_transfer_type_ss`, `fl_state_withdraw_codes_ss`,
  `withdrawal_school_txt`, `withdrawal_school_address_city`,
  `withdrawal_school_address_state`, `withdrawal_last_attended_date`.
- A row exists only when at least 1 withdrawal field is filled.
- When 2 contacts share a student number in a region, keep the one with a
  reason, then with notes, then the lowest `finalsite_enrollment_id`. This is a
  business pick: declare the A5 exemption.

- [ ] **Step 1: Write tests.** Uniqueness on
      `[_dbt_source_project, student_number, school_year_start]` at
      `severity: error`. Unit test
      `test_contact_withdrawals_two_contacts_one_student` (Review Focus 4): 2
      contacts, same student number and school year, one with a reason and one
      without: 1 row, the one with the reason; with both blank on reason and
      notes, the lower `finalsite_enrollment_id`.
- [ ] **Step 2: Run the unit test and see it fail.**
- [ ] **Step 3: Write the model.** Pivot the long wrapper once with a
      multi-aggregate `pivot`; do not write a subquery per field.
- [ ] **Step 4: Run tests, build, commit.**

### Task 6: `int_students__persistence_exits` and the snapshot

**Files:**

- Create: `src/dbt/kipptaf/snapshots/` entry `snapshot_students__persistence` in
  `students.yml`
- Create:
  `src/dbt/kipptaf/models/students/intermediate/int_students__persistence_exits.sql`
  and its properties yml (config `materialized: table`)

**Interfaces:**

- Snapshot: `relation: ref("int_students__persistence")`, `strategy: check`,
  `unique_key: [academic_year, student_number]`,
  `check_cols: [persistence_status]`, `dbt_valid_to_current: "'9999-12-31'"`,
  `cron_schedule: 0 6 * * *`, uniqueness test where
  `dbt_valid_to = '9999-12-31'`. Copy the shape of
  `snapshot_students__attendance_interventions_rollup`.
- Consumes Task 4's model, the snapshot, Task 5's candidates, Task 3's 2
  crosswalks, and `int_students__attendance_daily` for cohort years from 2025
  only.
- Produces one row per `academic_year`, `student_number` (every row of Task 4):
  `has_nonreturn_notice`, `withdrawal_date`, `withdrawal_date_source`,
  `exit_timing`, `withdrawal_week_start`, `withdrawal_month`,
  `cohort_month_number`, `is_withdrawal_in_latest_week`,
  `is_withdrawal_in_latest_month`, `first_recorded_left_date`,
  `exit_reason_source`, `exit_reason`, `exit_reason_code`, `exit_category`,
  `is_controllable`, `is_exit_reason_unmapped`, `is_exit_reason_follow_up`,
  `exit_comments`, `sis_exit_code`, `sis_exit_code_field`,
  `sis_exit_code_label`, `sis_exit_group`, `sis_exit_code_type`,
  `sis_exit_timing`, `finalsite_exit_reason`, `finalsite_exit_category`,
  `fl_state_withdraw_code`, `finalsite_transfer_type`, `new_school_name`,
  `new_school_city`, `new_school_state`, `finalsite_last_attended_date`,
  `is_finalsite_form_before_oct01`.
- Every exit column is null unless `persistence_status = 'Left'`, except
  `has_nonreturn_notice`.
- Rules, all from the spec's revision: candidate pick (4 rules), reason source
  order (4 rules, with the 2026 cutover), the shared-column table, the 6
  withdrawal-date rules and `exit_timing` buckets with the 3-step fallback, and
  prefix-to-category mapping copied from the `exit_category` `case` in the
  interim view. `cohort_month_number` is 1 for October through 12 for September.
  The 2 `is_withdrawal_in_latest_` flags compare against the week (Monday) and
  month of `data_through_date`, and are false for a final cohort.
  `first_recorded_left_date` is the earliest snapshot `dbt_valid_from` date with
  status "Left"; when that equals the snapshot's first run date, use
  `withdrawal_date`.
- SIS code rules, from the spec's "Revision 2026-12-01": `sis_exit_code` is
  `exit_code_ts` when filled, else the raw `exitcode`, each taken from the
  record that supplied the withdrawal date; `sis_exit_code_field` names which.
  Join the crosswalk on `code_field` and `code`. `sis_exit_code_label` falls
  back to the code itself. `sis_exit_timing` comes from the crosswalk row for
  that record's `exit_code_kf`. When the code starts with R, N, or U,
  `exit_category` comes from the label's prefix by the same mapping as a
  Finalsite reason, with "ACADEMIC:" read as "Academics"; otherwise it is null.

- [ ] **Step 1: Write the data tests.** Uniqueness at `severity: error`.
      `accepted_values` on `exit_timing` (`Mid-year`, `End of year`, `Summer`,
      `Start of next year`, `Unknown`) and `exit_reason_source` (the 4 values).
      A warn test listing Finalsite reasons and SIS codes with no crosswalk row.
- [ ] **Step 2: Write the unit tests:**
  - `test_exits_reason_source_order`: cohort 2025 with a Finalsite reason reads
    `Finalsite form`; with only `exit_code_ts` `N03`, `SIS code` with
    `exit_reason` "MOVE: Moving to a different city", `exit_category`
    "Family/Move", and `is_controllable` false; with only `exit_code_ts` `K1`,
    `SIS code` with `exit_category` null and `sis_exit_group` filled; with a
    form but no reason and no code, `Finalsite form, no reason`; with nothing,
    `None`.
  - `test_exits_sis_code_field`: `exit_code_ts` `R05` and `exitcode` `T4` gives
    `sis_exit_code` `R05` and `sis_exit_code_field` `exit_code_ts`; a Miami row
    with only `exitcode` `W02` gives `sis_exit_code` `W02`, field `exitcode`,
    and label `W02`.
  - `test_exits_sis_code_ignored_from_2026` (Review Focus 2): cohort 2026,
    `exit_code_ts` `N05`, no Finalsite answers: source `None`, `exit_reason`
    null, `sis_exit_code` `N05`, `sis_exit_code_label` filled.
  - `test_exits_unknown_prefix` (Review Focus 3): reason `NEWTHING: something`:
    `exit_category` "Unmapped", `is_exit_reason_unmapped` true, row present.
  - `test_exits_candidate_pick`: for cohort 2025, a school-year 2026 value with
    last attended 2026-07-15 beats a school-year 2025 value with no date; a
    school-year 2026 value with last attended 2026-11-03 is not used.
  - `test_exits_timing_buckets`: one leaver per bucket, including the fallback
    to `sis_exit_timing` and then "Summer".
  - `test_exits_blank_unless_left`: an "Active" row has every exit column null.
- [ ] **Step 3: Run unit tests and see them fail.**
- [ ] **Step 4: Add the snapshot and run it once in dev.**
      `uv run dbt snapshot --select snapshot_students__persistence --project-dir src/dbt/kipptaf --target dev`
- [ ] **Step 5: Write the model.** Port the withdrawal-date logic from
      `ldesimon_dev.student_persistence_exit_reasons_audit` (read its SQL from
      `INFORMATION_SCHEMA.VIEWS`). Drop its PowerSchool rollover copy and its
      rule that blanks answers for re-enrolled students.
- [ ] **Step 6: Run unit tests, build, and check aggregates.** Cohort 2025:
      sources near Finalsite 1,669, SIS code 380, none 96; timing near 570, 664,
      459, 452. Cohort 2026: no row reads `SIS code`. Report any bucket that
      differs by more than 2%, with the count.
- [ ] **Step 7: Record in the model description which withdrawal-date rules fire
      in which years. Commit.**

### Task 7: `rpt_tableau__student_persistence`

**Files:**

- Create:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__student_persistence.sql`
- Create: `.../properties/rpt_tableau__student_persistence.yml`

**Interfaces:**

- Consumes Tasks 4 and 6, joined on `academic_year`, `student_number`, and
  `_dbt_source_project`.
- Produces every column in the spec's _Output columns_ table plus the revision's
  _Columns added to the view_ table, explicitly listed, each with `data_type`
  and a description. Task 4's "For Task 6" helper columns and
  `_dbt_source_project` are not exposed.

- [ ] **Step 1: Write the yml.** Enforced contract, uniqueness on
      `[academic_year, student_number]`, `not_null` on `persistence_status`, and
      `expression_is_true` that `exit_reason_source` is null unless
      `persistence_status = 'Left'`. PII tags per Global Constraints.
- [ ] **Step 2: Write the view and build it.** Expected: contract and tests
      pass.
- [ ] **Step 3: Commit.**

### Task 8: Exposure, docs, and the layer check

**Files:**

- Modify: `src/dbt/kipptaf/models/exposures/tableau.yml` (add
  `student_persistence_dashboard`, modeled on `gpa_goals_dashboard`: no LSID and
  no `cron_schedule` until the workbook exists)
- Create: `docs/models/student-persistence-data-model.md` (headings as in
  `docs/models/athletic-eligibility-data-model.md`)
- Modify: `mkdocs.yml` (`Models` nav entry)

- [ ] **Step 1: Add the exposure and the docs page.** Write the page in plain
      language. Include the reason-source rules, the 2026 cutover, and the
      crosswalk sheet's upkeep.
- [ ] **Step 2: Run the layer check.**

```bash
uv run dbt parse --project-dir src/dbt/kipptaf --profiles-dir src/dbt/kipptaf
git diff -U0 --no-renames origin/main...HEAD > <scratchpad>/pr.diff
uv run python scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <scratchpad>/pr.diff
```

Expected: no error. The new A2 edge is covered by #6529.

- [ ] **Step 3: Lint every changed file** with
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
      and fix findings.
- [ ] **Step 4: Commit.**

### Task 9: Acceptance and PR 2

- [ ] **Step 1: Run the spec's revised acceptance table** through the BigQuery
      MCP against the dev build, one aggregate query per row. For past years,
      compare attrition by cohort year and region with
      `kipptaf_tableau.rpt_tableau__ops_dashboard`, applying the Ops attrition
      rule in the spec's "Revision 2026-12-01" (enrolled on October 1, not
      enrolled on the next October 1, and `next_schoolid` is not 999999), after
      removing students this model reads as "Completed terminal grade". Compare
      past-year reasons on `coalesce(next_exit_code_ts, exit_code_ts)`.
- [ ] **Step 2: Write the results** into the PR body as a table of check, pass
      or fail, and counts. A failed check is reported, not hidden.
- [ ] **Step 3: Push and open PR 2** from `.github/pull_request_template.md`,
      with `Refs #6195` and `Refs #6529`. Offer to watch CI and answer the
      review.

---

## After merge (not part of this plan's code)

- Build the Tableau workbook from the mockup, add its LSID to the exposure, and
  set row security.
- Hide the 2 Ops tabs, retire the interim Claude dashboard, its sheet, and the
  `ldesimon_dev` views, and repoint the launch page entry.
