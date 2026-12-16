# Merge the wide enrollment model into the stint model: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Delete `int_students__student_enrollments`, give the stint grain to
`int_students__enrollment_stints`, move report joins into
`int_extracts__student_enrollments`, and clear every A12 baseline row, with no
change to any reported value.

**Architecture:** Grow the stint model first while the wide model still exists,
so every commit builds. Then move the wide joins into the extract, repoint each
reader to the model that owns its columns, and delete the wide model last. Each
task proves "no change" by comparing the dev build with prod.

**Tech Stack:** dbt (BigQuery), Cube YAML, `scripts/check_dbt_standard.py`.

**Spec:**
`docs/superpowers/specs/2026-12-16-merge-student-enrollments-into-stints-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/refactor/claude-merge-student-enrollments-into-stints`.
  Run every `git` as `git -C <worktree>` and every `uv run` from the worktree.
- Invoke the `dbt-local-dev` skill before the first build. All builds use
  `uv run dbt build --project-dir src/dbt/kipptaf --select <models>` against the
  dev target, in the foreground.
- Rules A1 to A12 (`.claude/rules/dbt-architecture.md`) and S1 to S20
  (`.claude/rules/dbt-sql.md`) apply to every line added or changed.
- Mart readers (Cube, `rpt_`) see no renamed or removed column except
  `dim_student_enrollments.is_sipps` (Task 4).
- `is_504` and `is_tutoring` keep today's logic.
- No PII values in commits, PR text or comments.
- Stage with explicit paths; commit messages use conventional commits and end
  with the Co-Authored-By line.

## The comparison check

Every task that changes a model's SQL proves "no change" with the same 3 queries
(BigQuery MCP, `execute_sql_readonly`), where `dev` is the dev-built relation
and `prod` is `teamster-332318.<prod dataset>.<model>`:

1. Columns: names, order and data types in `INFORMATION_SCHEMA.COLUMNS` are
   equal (skip for intermediates whose column list the task changes on purpose;
   compare the shared columns instead).
2. `select count(*) from (select * from dev except distinct select * from prod)`
   returns 0.
3. The same query with `dev` and `prod` swapped returns 0.

Expected deltas are listed in the task. Any other delta stops the task: find the
cause, do not explain it away. Prod moves during the day; rerun once before
treating a small delta as real.

## Review Focus

1. **Graduate placeholders (`grade_level = 99`, null `entrydate`).** They must
   survive every join that moves; `is not distinct from` on `schoolid` and
   `entrydate` exactly as today. Pinned by the comparison check in Tasks 1, 2
   and 3.
2. **Miami (Focus) rows**, which have null PowerSchool ids (`studentid`,
   `students_dcid`). A moved join keyed on a PowerSchool id must stay a
   `left join`. Pinned by the comparison check in Tasks 2, 3 and 5, filtered to
   `region = 'Miami'` as an extra pass.
3. **Students with 2 stints in a year.** `is_504`, `is_tutoring` and the
   windowed year flags must repeat on both stints, as today. Pinned in Task 3 by
   comparing `dim_student_enrollments` rows for students with `count(*) > 1` per
   `academic_year`.
4. **Column order of the extract.** `select *` readers break silently. Pinned by
   check 1 in Task 2.
5. **Cube queries without `is_sipps`.** They must not pay for the new subquery.
   Pinned in Task 4 by inspecting compiled SQL for a query without the member.

---

### Task 1: The stint model absorbs the stint logic

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__enrollment_stints.sql`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__enrollment_stints.yml`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__student_enrollments.sql`

**Interfaces:**

- Produces: `int_students__enrollment_stints` at today's grain
  (`student_number, academic_year, schoolid, entrydate`) with every column the
  wide model computes from the 2 enrollment sources, plus
  `districtcoderesident_stint` (re-enrollment copy when `reenrollments_dcid` is
  set, else the student record; `stg_powerschool__s_nj_ren_x` /
  `stg_powerschool__s_nj_stu_x`). The column list is the wide model's
  `with_region` list, plus `is_enrolled_oct01_stint`, `is_enrolled_oct15_stint`,
  `is_enrolled_mar15_stint`, `rn_school_level`, `is_enrolled_oct01`,
  `is_enrolled_oct15`, `is_enrolled_mar15`, `has_enrolled_day`, `code_location`,
  `pearson_local_student_identifier`, and the existing window columns. It
  excludes student attributes, which describe the student rather than the stint:
  `enroll_status`, `first_name`, `middle_name`, `last_name`, `lastfirst`, `dob`,
  `gender`, `ethnicity`, `fedethnicity`, `state_studentnumber`, `fleid`,
  `street`, `city`, `state`, `zip`, and the Focus status inputs (`spedlep`,
  `lep_status`, `lunchstatus`, `homeless_code`,
  `homeless_primary_nighttime_residence_code`, `is_homeless`,
  `gifted_and_talented`, `is_504`). It also excludes every column from the wide
  model's final-select joins. Readers on a mart path that need `enroll_status`
  join `int_students__students` (`student_number`, `_dbt_source_project`) for
  it.
- Later tasks rely on these names exactly as the wide model spells them today.

- [ ] **Step 1:** Move the CTEs `focus_school_year_end`, `focus_year_grain`,
      `focus_students`, `focus_conformed`, `focus_windowed`, `focus_final`,
      `powerschool_conformed`, `with_region` (without the address join) and
      `stint_flags` into the stint model; join `school_year_bounds` as today;
      add the window columns, `has_enrolled_day`, the year flags and
      `districtcoderesident_stint`.
- [ ] **Step 2:** Rewrite the wide model to read these columns from the stint
      model and keep only its final-select joins, the address join and the
      student attributes the Focus branch supplied (`first_name`, `middle_name`,
      `last_name`, `lastfirst`, `dob`, `gender`, `ethnicity`, `fedethnicity`,
      `state_studentnumber`, `fleid` and the Focus status inputs). Its output
      must not change.
- [ ] **Step 3:** Move the column entries, descriptions, tests and the
      uniqueness test for the moved columns into the stint model's yml. Keep a
      `dbt_utils.equal_rowcount` from the wide model to the stint model.
- [ ] **Step 4:** Build
      `int_students__enrollment_stints int_students__student_enrollments` and
      their tests. Expected: all pass.
- [ ] **Step 5:** Run the comparison check on
      `int_students__student_enrollments` against prod (`kipptaf_students`).
      Expected: 0 and 0, columns equal.
- [ ] **Step 6:** Commit:
      `refactor(dbt): move stint logic into int_students__enrollment_stints`.

### Task 2: The extract takes over the wide joins

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_extracts__student_enrollments.sql`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_extracts__student_enrollments.yml`

**Interfaces:**

- Consumes: Task 1's stint model.
- Produces: `int_extracts__student_enrollments` with today's columns, in today's
  order, with today's types, now read from the stint model,
  `int_students__students` and the joins listed in spec §2. Its final select
  lists every column explicitly.

- [ ] **Step 1:** Record prod's column list:
      `select column_name, data_type from teamster-332318.kipptaf_students.INFORMATION_SCHEMA.COLUMNS where table_name = 'int_extracts__student_enrollments' order by ordinal_position`.
- [ ] **Step 2:** Replace the `enrollments` CTE's read of the wide model with
      the stint model plus every join and derived column from the wide model's
      final select (unchanged expressions), and the student attributes and
      address from `int_students__students`. Write the final select as an
      explicit list in Step 1's order.
- [ ] **Step 3:** Build `int_extracts__student_enrollments` and its tests.
      Expected: pass.
- [ ] **Step 4:** Run the comparison check, plus the Miami-only pass. Expected:
      columns identical to Step 1; 0 and 0.
- [ ] **Step 5:** Commit:
      `refactor(dbt): move report joins into int_extracts__student_enrollments`.

### Task 3: 504 and tutoring flags, and the enrollment dimension

**Files:**

- Create:
  `src/dbt/kipptaf/models/students/intermediate/int_students__enrollment_program_flags.sql`
- Create:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__enrollment_program_flags.yml`
- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollments.sql`

**Interfaces:**

- Consumes: Task 1's stint model.
- Produces: `int_students__enrollment_program_flags`, 1 row per stint, keyed
  `student_number, _dbt_source_project, academic_year, entrydate, schoolid`,
  columns `is_504` (bool, null for Miami when unset) and `is_tutoring` (bool),
  logic copied from the wide model's final select.

- [ ] **Step 1:** Write the flags model and its yml with a
      `unique_combination_of_columns` test on the key and an `equal_rowcount` to
      the stint model.
- [ ] **Step 2:** Point `dim_student_enrollments` at the stint model and the
      flags model (`is not distinct from` on `entrydate` and `schoolid`);
      `resident_district` reads `districtcoderesident_stint`. Keep `is_sipps`
      from the wide model for now.
- [ ] **Step 3:** Build both models. Run the comparison check on
      `dim_student_enrollments` (prod `kipptaf_marts`), plus the 2-stint pass
      from Review Focus 3. Expected: 0 and 0.
- [ ] **Step 4:** Commit:
      `refactor(dbt): source dim_student_enrollments from the stint model`.

### Task 4: `is_sipps` moves to courses

**Files:**

- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_courses.sql` and its
  properties yml
- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_student_enrollments.sql`
  and its properties yml
- Modify: `src/cube/model/cubes/students/student_section_enrollments.yml` (or
  the cube that reads `dim_student_section_enrollments`; find it with
  `rg -l dim_student_section_enrollments src/cube/model`)
- Modify: `src/cube/model/cubes/students/student_school_enrollments.yml`,
  `student_latest_enrollments.yml`,
  `student_latest_middle_school_enrollments.yml`

**Interfaces:**

- Produces: `dim_courses.is_sipps` (bool, true for `course_code = 'SEM01099G1'`,
  with a comment naming the literal as the SIPPS course code). Cube measure
  `_n_sipps_sections` on the section enrollments cube: count of rows where the
  course `is_sipps` and not `is_dropped_section`. Each enrollment cube's
  `is_sipps` dimension becomes `sub_query: true` over that measure, as
  `{_n_sipps_sections} > 0`, same member name and description meaning.

- [ ] **Step 1:** Add `is_sipps` to `dim_courses`; drop it from
      `dim_student_enrollments` and its yml. Build both.
- [ ] **Step 2:** Query: count of `dim_student_enrollments` keys that have an
      undropped section of a course with `is_sipps`. Expected: 280 (prod value
      at spec time; recompute today's prod count of `is_sipps` and match it).
- [ ] **Step 3:** Change the Cube members. Use the Cube `sql` tool (or the
      `cube-ops` skill for local compile) on 2 queries against
      `student_assessment_scores_view`: one with `is_sipps`, one without.
      Expected: only the first contains the section subquery.
- [ ] **Step 4:** Run
      `uv run pytest tests/cube/test_cube_dry_run.py --cube-marts-dataset zz_<user>_kipptaf_marts --cube-marts-tables dim_courses,dim_student_enrollments`.
      Expected: pass.
- [ ] **Step 5:** Commit:
      `refactor(dbt,cube): move is_sipps to the course grain`.

### Task 5: Plumbing moves to its readers

**Files:**

- Modify: `src/dbt/kipptaf/models/marts/facts/fct_survey_submissions.sql`
- Modify: `src/dbt/kipptaf/models/marts/bridges/bridge_survey_expectations.sql`
- Modify:
  `src/dbt/kipptaf/models/marts/facts/fct_student_subject_status_annual.sql`
- Modify:
  `src/dbt/kipptaf/models/assessments/intermediate/int_assessments__fast_previous_year.sql`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__enrollment_daily.sql`
- Modify: unit-test fixtures in the matching properties yml files

**Interfaces:**

- Consumes: Task 1's stint model; `int_students__students`
  (`state_studentnumber`, `florida_education_identifier`);
  `stg_people__student_logins.google_email`; `int_fldoe__fte_pivot`;
  `stg_powerschool__s_nj_stu_x` (`is_graduation_iep_exempt_ela`, `_math`,
  current year only, as today).

- [ ] **Step 1:** Repoint each file per spec §3 and §6. Survey models read the
      stint model; the fact joins logins for the email. `enrollment_daily` reads
      the stint model. Where a file reads `enroll_status`, join
      `int_students__students` for it.
- [ ] **Step 2:** Update unit-test `given` inputs that mock the old refs.
- [ ] **Step 3:** Build the 5 models plus
      `fct_student_attendance_enrollment_daily`,
      `fct_student_attendance_enrollment_periods` and their tests.
- [ ] **Step 4:** Comparison check on `fct_survey_submissions`,
      `bridge_survey_expectations`, `fct_student_subject_status_annual`,
      `fct_student_attendance_enrollment_daily` (current academic year only;
      full table if cost allows). Expected: 0 and 0.
- [ ] **Step 5:** Commit:
      `refactor(dbt): marts read stints and owners, not extracts`.

### Task 6: College enrollments read the contact

**Files:**

- Modify: `src/dbt/kipptaf/models/marts/dimensions/dim_college_enrollments.sql`

- [ ] **Step 1:** Replace the `int_kippadb__roster` join with
      `stg_kippadb__contact` (`id` = `contact_id`, `school_specific_id` as
      `student_number`).
- [ ] **Step 2:** Build; comparison check against prod. Expected: 0 and 0. If
      not, add the roster's population rule (require a matching stint in
      `int_students__enrollment_stints`) and recheck until 0 and 0.
- [ ] **Step 3:** Commit:
      `refactor(dbt): dim_college_enrollments reads the Salesforce contact`.

### Task 7: Repoint the rest and delete the wide model

**Files:**

- Modify, to read `int_students__enrollment_stints`:
  `int_assessments__benchmark_expected_tests`,
  `int_assessments__course_enrollments`,
  `int_assessments__dibels_benchmark_student_summary`,
  `int_assessments__dibels_pm_expected`, `int_assessments__scaffold`,
  `int_assessments__state_expected_tests`, `int_students__attendance_daily`,
  `int_students__dibels_participation_roster`, `int_students__school_directory`,
  `dim_student_504_status`, `fct_behavioral_consequences`,
  `fct_behavioral_incidents`, `fct_family_communications`,
  `fct_grades_assignments`, `fct_grades_gpa`,
  `fct_student_attendance_interventions`, `fct_student_attendance_streaks`,
  `tests/dim_student_section_enrollments__no_multi_stint_overlap.sql`,
  `tests/int_students__calendar_day__zero_enrollment_in_session_days.sql`.
- Modify, to read `int_extracts__student_enrollments`: `int_kippadb__roster`,
  `int_reporting__promotional_status`,
  `int_students__promotional_status_metrics`,
  `base_powerschool__student_enrollments`,
  `int_topline__school_community_diagnostic`, `rpt_gsheets__award_ceremony_gpa`,
  `rpt_gsheets__gpa_flags_report`, `rpt_gsheets__kippfwd_miami_roster`,
  `rpt_littlesis__enrollments`,
  `tests/test_incorrect_student_number_pearson.sql`, the 4 files under
  `src/dbt/kipptaf/analyses/` that ref the wide model.
- Modify: `int_tableau__miami_fte_surveys_unpivot` (state id from
  `int_students__students`).
- Modify: every properties yml and doc that names the wide model (find with
  `rg -l int_students__student_enrollments src docs --glob '*.{sql,yml,md}'`).
- Delete: `int_students__student_enrollments.sql` and its properties yml.
- Modify: `src/dbt/kipptaf/standard-baseline.tsv` (remove the 6 A12 rows and any
  row naming the deleted model).

- [ ] **Step 1:** For each stint reader, compile it and confirm every column it
      reads exists on the stint model. A reader that needs a wide column reads
      the column's owner; `enroll_status` and other student attributes come from
      `int_students__students`. Stop and report if a mart-path reader needs a
      column outside spec §3 and its 2026-12-16 revision.
- [ ] **Step 2:** Repoint all readers and unit-test fixtures; delete the wide
      model.
- [ ] **Step 3:** Run `uv run dbt parse --project-dir src/dbt/kipptaf`.
      Expected: no error. Run
      `uv run scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf`.
      Expected: no A12 rows, no stale baseline rows.
- [ ] **Step 4:** Build every changed model, `--select` the list above plus `+`
      on the marts. Comparison check on each changed mart. Expected: 0 and 0.
- [ ] **Step 5:** Commit:
      `refactor(dbt): delete int_students__student_enrollments`.

### Task 8: Attendance comm log on marts

**Files:**

- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__attendance_comm_log.sql`
  and its properties yml
- Delete: `int_topline__attendance_contacts`,
  `int_topline__attendance_contacts_weekly` (sql and yml)

- [ ] **Step 1:** Rebuild the report on
      `fct_student_attendance_enrollment_daily` (`is_absent`, not
      `is_suspended`, `membership_value = 1`), `fct_family_communications`
      (attendance calls, completed, latest per student per day),
      `dim_student_enrollments`, `dim_students` (`enrollment_status` as
      `enroll_status`), `dim_student_section_enrollments`
      (`is_current_homeroom`) for `team`, `dim_locations` for school.
      `absences_unexcused_year` is the year's total of `1 - attendance_value`
      over membership days. Same output columns, current academic year.
- [ ] **Step 2:** Build; comparison check against prod `kipptaf_extracts`.
      Expected: 0 and 0, or a list of differing rows with their cause, for the
      user.
- [ ] **Step 3:** Confirm nothing enabled reads the 2 topline models; delete
      them.
- [ ] **Step 4:** Commit:
      `refactor(dbt): rebuild the attendance comm log on marts`.

### Task 9: Retire the school metrics extract

**Files:**

- Delete: `rpt_gsheets__school_metrics_extract`,
  `int_topline__ada_running_weekly`, `int_topline__gpa_term_weekly`,
  `int_topline__student_metrics`, `int_topline__dashboard_aggregations` (sql and
  yml)
- Modify: `src/dbt/kipptaf/models/exposures/google-sheets.yml` (remove
  `school_metrics_extract`)

- [ ] **Step 1:** `rg` each name across `src/` and `docs/`; confirm only the
      deleted set reads each.
- [ ] **Step 2:** Delete; run `uv run dbt parse`. Expected: no error.
- [ ] **Step 3:** Commit: `chore(dbt): retire the school metrics extract`.

### Task 10: Branch verification

- [ ] **Step 1:**
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed sql, yml, md>`.
      Expected: no lint findings.
- [ ] **Step 2:** Cube dry run over every mart rebuilt in the branch. Expected:
      pass.
- [ ] **Step 3:** Run the marts pre-merge checklist in
      `src/dbt/kipptaf/models/marts/CLAUDE.md`.
- [ ] **Step 4:** In the PR body's reviewer notes, flag that
      `fct_student_subject_status_annual.is_graduation_iep_exempt` has no reader
      in Cube or the `rpt_` layer (spec §3).
