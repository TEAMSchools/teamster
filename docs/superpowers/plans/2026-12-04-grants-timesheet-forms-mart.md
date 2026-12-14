# Grants Timesheet Forms Mart Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `fct_grants_timesheet_forms` and rebuild
`rpt_tableau__grants_timesheets` on marts, with each form's work context pinned
to its send date.

**Architecture:** The domain int resolves signer identity (employee numbers) and
the send date. The new view fact hashes keys and picks the staff member's
primary `dim_staff_work_history` row valid on the send date. The rpt joins only
marts by key: history, `dim_staff`, `dim_locations`.

**Tech Stack:** dbt (BigQuery), kipptaf project, dbt unit tests, BigQuery MCP
for validation.

**Spec:**
`docs/superpowers/specs/2026-12-04-grants-timesheet-forms-mart-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-docusign-status-feed`,
  branch `cristinabaldor/feat/claude-docusign-status-feed`, PR #6586. Paths
  below are relative to `src/dbt/kipptaf/` in that worktree unless they start
  with `docs/`.
- Dev build command, run from the worktree's `src/dbt/kipptaf`:
  `uv run dbt build --select <selection> --exclude exposure:* --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod --threads 4 2>&1 | tail -n 30`
- Unit tests only:
  `uv run dbt test --select "test_type:unit,<model>" --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`
- Any fixture for `int_people__grants_timesheet_forms` uses `format: sql`: the
  int gains columns in this PR, so dict fixtures fail introspection in CI.
- Staff keys hash only through `{{ staff_key(<col>, nullable=true) }}`
  (`macros/entity_keys.sql`). In a SQL fixture, a staff key for employee 101 is
  `to_hex(md5('101'))`.
- Mart FKs use the repo's `config.meta.foreign_key` form (`to: ref('...')`,
  `to_columns: [...]`), as every fact under `models/marts/facts/properties/`
  does. The PK carries
  `constraints: [{type: primary_key, warn_unsupported: false}]`.
- Mart and `rpt_` tests resolve to `error` from `dbt_project.yml`; do not set
  `warn` on any of them.
- Descriptions say what a value means, never lineage or history
  (`.claude/rules/comments.md`, `models/marts/CLAUDE.md`).
- PII tags (`config.meta.contains_pii: true`) on every email, name, and account
  column.
- No PII values in commits, PR comments, or the PR body: report counts and
  column names only.
- Stage with `git add -u` plus explicit new paths. Commit messages end with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A form sent in the evening Eastern time lands on the next UTC day. Expect
   `sent_date` to be the Eastern date. Pinned in Task 2's int unit test.
2. A form sent on the first or last day of a history window. Expect exactly 1
   row picked (windows never share a date). Pinned in Task 2's fact unit test.
3. A staff member whose only covering row is non-primary. Expect a null
   `staff_work_history_key` and the form still present. Pinned in Task 2.
4. A matched staff member with no manager, or a location `dim_locations`
   excludes. Expect the form present with null `reports_to_*` or null location.
   Pinned in Task 3's rpt unit test.
5. Staff unmatched but approver matched. Expect approver columns filled, staff
   display name = signer email, `is_staff_matched` false. Pinned in Task 3.

The workbook's row id changes from `envelope_id` to `grants_timesheet_form_key`.
The workbook owner swaps the data source per the parent plan, so the PR body
says so (Task 4).

---

### Task 1: Add `job_function` to `dim_staff_work_history`

**Files:**

- Modify: `models/marts/dimensions/dim_staff_work_history.sql`
- Modify: `models/marts/dimensions/properties/dim_staff_work_history.yml`

**Interfaces:**

- Produces: `dim_staff_work_history.job_function` (string), the job function
  label of the window's job row.

- [ ] **Step 1: Add the column.** In the `work_history` CTE select
      `wj.job_function_description as job_function` next to `wj.job_code`; add
      `job_function` after `job_code` in the final select. Add the YAML column
      (`data_type: string`) after `job_code` with a one-line meaning.
- [ ] **Step 2: Build and check grain.** Run the dev build with
      `--select dim_staff_work_history`. Expected: model and its tests pass
      (prod had 0 duplicate keys at plan time). Then via BigQuery MCP compare
      `count(*)` of the dev relation (`zz_<user>_marts.dim_staff_work_history`)
      with `kipptaf_marts.dim_staff_work_history`. Expected: equal counts, and
      `countif(job_function is null)` near 0.
- [ ] **Step 3: Commit** `feat(dbt): add job function to staff work history`.

### Task 2: Int identity columns and `fct_grants_timesheet_forms`

**Files:**

- Modify: `models/people/intermediate/int_people__grants_timesheet_forms.sql`
- Modify:
  `models/people/intermediate/properties/int_people__grants_timesheet_forms.yml`
- Create: `models/marts/facts/fct_grants_timesheet_forms.sql`
- Create: `models/marts/facts/properties/fct_grants_timesheet_forms.yml`
- Modify: `models/exposures/cube.yml`

**Interfaces:**

- Consumes: `dim_staff_work_history` (`staff_work_history_key`, `staff_key`,
  `is_primary_position`, `effective_start_date`, `effective_end_date`).
- Produces on the int (added; existing columns stay until Task 3):
  `staff_employee_number` int64, `approver_employee_number` int64, `sent_date`
  date.
- Produces the fact columns, in this order: `grants_timesheet_form_key`,
  `staff_work_history_key`, `approver_staff_key`, `sent_date_key`,
  `sent_timestamp`, `form_title`, `envelope_status`, `staff_signer_status`,
  `approver_signer_status`, `is_completed`, `is_voided_or_declined`,
  `pending_with`, `staff_signer_email`, `approver_signer_email`.

- [ ] **Step 1: Extend the int unit test.** In
      `int_people__grants_timesheet_forms__pending_with`: add
      `employee_number: 101` to the `s1@kippnj.org` roster row and
      `employee_number: 201` to `a1@kippnj.org`. Change `p_staff`'s timestamp to
      `timestamp '2025-11-01 03:00:00'`. Add `staff_employee_number`,
      `approver_employee_number`, and `sent_date` to every expect row: -
      `p_staff`: 101, 201, `2025-10-31` (03:00 UTC is Oct 31 Eastern). -
      `p_single`: 101, null, `2025-11-01`. - `p_blank`: null, null,
      `2025-11-01`. - `p_unknown`: null, 201, `2025-11-01`. - every other row:
      101, 201, `2025-11-01`.
- [ ] **Step 2: Run it.** Unit-test command for
      `int_people__grants_timesheet_forms`. Expected: FAIL, columns missing.
- [ ] **Step 3: Implement the int columns.** Select
      `sr.employee_number as staff_employee_number` and
      `ar.employee_number as approver_employee_number` with their roster blocks,
      and `date(sf.sent_timestamp, '{{ var("local_timezone") }}') as sent_date`
      with the simple functions. Add the 3 YAML columns; the employee numbers
      are PII.
- [ ] **Step 4: Run it.** Expected: PASS.
- [ ] **Step 5: Write the fact unit test**
      `fct_grants_timesheet_forms__as_of_work_history` in the new properties
      file. Both inputs `format: sql`.

      Int rows (`envelope_id`, `form_title`, `staff_employee_number`,
      `approver_employee_number`, `sent_date`), plus the remaining int columns
      with any values:
      - `e_end`, `End`, 101, 201, `2025-08-31`
      - `e_start`, `Start`, 101, 201, `2025-09-01`
      - `e_nonprimary`, `Nonprimary`, 102, 201, `2025-10-15`
      - `e_unmatched`, `Unmatched`, null, null, `2025-10-15`

      History rows (`staff_work_history_key`, `staff_key`,
      `is_primary_position`, `effective_start_date`, `effective_end_date`):
      - `h1`, `to_hex(md5('101'))`, true, `2025-07-01`, `2025-08-31`
      - `h2`, `to_hex(md5('101'))`, true, `2025-09-01`, `9999-12-31`
      - `h3`, `to_hex(md5('102'))`, false, `2025-01-01`, `9999-12-31`
      - `h4`, `to_hex(md5('102'))`, true, `2024-01-01`, `2024-12-31`

      Expect (`form_title`, `staff_work_history_key`, `approver_staff_key`,
      `sent_date_key`):
      - `End`, `h1`, `757b505cfd34c64c85ca5b5690ee5293`, `2025-08-31`
      - `Start`, `h2`, `757b505cfd34c64c85ca5b5690ee5293`, `2025-09-01`
      - `Nonprimary`, null, `757b505cfd34c64c85ca5b5690ee5293`, `2025-10-15`
      - `Unmatched`, null, null, `2025-10-15`

- [ ] **Step 6: Run it.** Expected: FAIL, model does not exist.
- [ ] **Step 7: Implement the fact.** A `forms` CTE over the int computes
      `staff_key(staff_employee_number,     nullable=true) as staff_key` and the
      approver equivalent. The final select left joins `dim_staff_work_history`
      on `staff_key`, `is_primary_position`, and
      `sent_date between effective_start_date and     effective_end_date` (plain
      comparisons only, S10). PK: `generate_surrogate_key(["envelope_id"])`.
      Rename `staff_email` / `approver_email` to `staff_signer_email` /
      `approver_signer_email`; do not select `envelope_id`. Properties: model
      description (grain: 1 row per DocuSign form; work context as of the send
      date), PK constraint and `unique` test, FK meta on
      `staff_work_history_key` → `dim_staff_work_history`, `approver_staff_key`
      → `dim_staff`, `sent_date_key` → `dim_dates` (`to_columns: [date_key]`),
      PII on both signer emails. Add `ref("fct_grants_timesheet_forms")` to
      `cube_semantic_layer` `depends_on` in `models/exposures/cube.yml`, in
      alphabetical order.
- [ ] **Step 8: Run unit tests and build.** Unit-test command for
      `fct_grants_timesheet_forms`, expected PASS. Then dev build
      `--select int_people__grants_timesheet_forms+ fct_grants_timesheet_forms`.
      Expected: all pass.
- [ ] **Step 9: Check population** via BigQuery MCP on the dev fact: `count(*)`
      = 870 (or the current staging count),
      `countif(staff_work_history_key is not null)` = the count of int rows with
      a non-null `staff_employee_number` (811 at spec time),
      `countif(approver_staff_key is not null)` > 0. A mismatch on the history
      key means the as-of join is wrong: stop and report.
- [ ] **Step 10: Commit** `feat(dbt): add the grants timesheet forms fact`.

### Task 3: Rebuild the rpt on marts, then slim the int

**Files:**

- Modify: `models/extracts/tableau/rpt_tableau__grants_timesheets.sql`
- Modify:
  `models/extracts/tableau/properties/rpt_tableau__grants_timesheets.yml`
- Modify: `models/people/intermediate/int_people__grants_timesheet_forms.sql`
- Modify:
  `models/people/intermediate/properties/int_people__grants_timesheet_forms.yml`

**Interfaces:**

- Consumes: the fact (Task 2), `dim_staff_work_history.job_function` (Task 1),
  `dim_staff` (`staff_key`, `full_name`, `work_email`,
  `active_directory_username`), `dim_locations` (`location_key`, `name`,
  `campus`).
- Produces: the rpt column list in the spec's mapping table, with
  `grants_timesheet_form_key` replacing `envelope_id` and no
  `user_principal_name`.

- [ ] **Step 1: Write the rpt unit test**
      `rpt_tableau__grants_timesheets__mart_joins`. Inputs: the fact and history
      as `format: sql`; `dim_staff` and `dim_locations` as dicts. Cases, by
      `form_title`: - `Matched`: history row with location `L1` and manager `M`.
      Expect `is_staff_matched` true, `location_clean_name` and `campus_name`
      from `L1`, `reports_to_mail` = M's `work_email`, `home_business_unit_name`
      and `job_function` from the history row. - `NoManager`: history row with
      null `manager_staff_key`. Expect the row, `reports_to_mail` and
      `reports_to_sam_account_name` null. - `ExcludedLocation`: history row
      whose `work_location_key` matches no `dim_locations` row. Expect the row,
      `location_clean_name` and `campus_name` null, `home_business_unit_name`
      filled. - `StaffUnmatched`: null `staff_work_history_key`, approver
      matched. Expect `is_staff_matched` false, `staff_display_name` = the
      `staff_signer_email`, `approver_display_name` = the approver's
      `full_name`, `approver_mail` filled.
- [ ] **Step 2: Run it.** Expected: FAIL (rpt still reads the int).
- [ ] **Step 3: Rewrite the rpt SQL.** From the fact `f`: left join
      `dim_staff_work_history` `h` on `staff_work_history_key`; left join
      `dim_staff` `s` on `h.staff_key`; left join `dim_locations` `l` on
      `h.work_location_key`; left join `dim_staff` `m` on `h.manager_staff_key`;
      left join `dim_staff` `a` on `f.approver_staff_key`. Map columns per the
      spec table. Columns named `name` need backticks
      (`l.\`name\``). Update the YAML: `envelope_id`    becomes`grants_timesheet_form_key`(keep`unique`and`not_null`),     delete `user_principal_name`, add or adjust descriptions, keep the     `home_business_unit_name` `accepted_values`
      test.
- [ ] **Step 4: Run unit tests and build.** Unit-test command for the rpt,
      expected PASS. Dev build
      `--select fct_grants_timesheet_forms+     dim_staff_work_history`.
      Expected: all pass.
- [ ] **Step 5: Compare with the old values, before touching the int.** The dev
      int still carries the old roster columns. Via BigQuery MCP, join the dev
      rpt to the dev int on
      `grants_timesheet_form_key = to_hex(md5(int.envelope_id))` and report
      counts only: - rows in each (expect equal) and pending count (expect the
      int's count); - forms where `location_clean_name`, `campus_name`,
      `home_business_unit_name`, or `job_function` differ, each split by cause
      where visible (transfer after send, excluded location); - forms where
      `mail`, `reports_to_mail`, or `approver_mail` differ and both sides are
      non-null (expect 0 for `mail` and `approver_mail`; `reports_to_mail` may
      differ where the manager changed after sending); - distinct
      `location_clean_name` values not in the int's set (expect 0). A difference
      with no visible cause: stop and report it.
- [ ] **Step 6: Slim the int.** Drop the roster attribute columns, the location
      crosswalk join, `staff_display_name`, `approver_display_name`, and
      `is_staff_matched`. Keep both roster joins (they feed the employee
      numbers). Update the int YAML and its description, and update the int unit
      test: remove the `int_people__location_crosswalk` input and the dropped
      columns from every expect row.
- [ ] **Step 7: Rebuild.** Unit tests for the int and the rpt, then dev build
      `--select int_people__grants_timesheet_forms+`. Expected: all pass.
- [ ] **Step 8: Commit**
      `feat(dbt): read grants timesheets from the forms fact`.

### Task 4: Lint, push, PR body

**Files:**

- Modify: PR #6586 body (via `gh api -X PATCH .../pulls/6586 -F body=@<file>`)

- [ ] **Step 1: Marts pre-merge scan** (`models/marts/CLAUDE.md`): no diamond
      path (no `staff_key` on the fact); every new mart column passes R1-R10.
- [ ] **Step 2: Lint.** From the worktree root,
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <every changed .sql/.yml/.md> </dev/null`.
      Expected: no issues; fix any reported.
- [ ] **Step 3: Push** the branch.
- [ ] **Step 4: Update the PR body.** Fetch it with
      `gh api repos/TEAMSchools/teamster/pulls/6586 --jq .body`. Replace "A
      stacked PR will add that mart" with a line saying the fact is in this PR.
      Add an "Owner decisions" section copied from the spec's list. Add a line
      for the workbook owner: the row id is now `grants_timesheet_form_key` and
      `user_principal_name` is gone. One line per paragraph, no hard wraps.
      Verify the stored body after the PATCH.
- [ ] **Step 5: Hand off.** Report results, then offer to watch CI and handle
      `claude-review` findings (`pr-ci-review`).
