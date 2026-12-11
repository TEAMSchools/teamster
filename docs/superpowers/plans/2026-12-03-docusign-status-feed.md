# DocuSign status feed Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Model the Zapier-written `docusign_status_feed` sheet tab in dbt so
the Federal Grants Timesheet Approval workbook reads 1 row per form, with signer
names and row-level security columns from the staff roster.

**Architecture:** A Google Sheets external source feeds a `stg_` table that
splits the comma-joined signer columns and dedups on `envelope_id`. The existing
disabled `rpt_tableau__grants_timesheets` is rewritten over that `stg_` plus
`int_people__staff_roster` and `int_people__location_crosswalk`, and its
exposure is re-enabled.

**Tech Stack:** dbt (BigQuery), dbt unit tests, Dagster asset keys via
`config.meta`, trunk (sqlfluff, sqlfmt, yamllint, markdownlint).

**Spec:** `docs/superpowers/specs/2026-12-03-docusign-status-feed-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cristinabaldor/feat/claude-docusign-status-feed`,
  branch `cristinabaldor/feat/claude-docusign-status-feed`, issue #6580. Every
  path below is relative to `src/dbt/kipptaf/` in that worktree unless it starts
  with `docs/`.
- Spreadsheet `1b69cLQRC36yrc_zwVSLzbB6gn0U3KOzkq5i043g0lhM`, range
  `docusign_status_feed!A:J`, header row 1.
- Sheet columns, in order: `envelope_id`, `datetime`, `status`,
  `recipient_name`, `recipient_email`, `role`, `envelope_unique_id`, `sender`,
  `form_title`, `envelope_status`. All `string`.
- Dagster asset key `kipptaf/google/sheets/docusign/status_feed`.
- Paterson rewrite: `@patersonprep.org` becomes `@kippnj.org`.
- Bare `YYYY-MM-DD HH:MM:SS` timestamps are `America/New_York`; values ending in
  `Z` are UTC.
- Contract columns, names verbatim: `location_clean_name`, `campus_name`,
  `home_business_unit_name`, `home_department_name`, `job_function`,
  `job_title`, `mail`, `user_principal_name`, `sam_account_name`,
  `reports_to_mail`, `reports_to_sam_account_name`. Derive them exactly as the
  current `rpt_tableau__grants_timesheets.sql` lines 14-38 do, including the
  `home_business_unit_name` case.
- Exposure keeps id `c7c821a4-a236-4da8-b41e-52b2fd62cbed` and
  `cron_schedule: 0 * * * *`.
- Never post sheet or roster row values (names, emails) to git or GitHub.
- Always `uv run dbt`. Local builds use `--target dev`; anything
  `--target staging` other than `compile` is a shared write that needs the
  user's go-ahead in the turn before it.
- Invoke `dbt-local-dev` before the first local build.

## Review Focus

1. A role string that itself contains a comma
   (`KIPP New Jersey, TEAM, or KCNA Applicant,HR Contact of Former/Current Employer`
   is in the sheet today). Splitting `role` on `,` misassigns it. Expected: the
   `warn` `accepted_values` on `staff_role` flags it; no failure. Pinned in Task
   1 unit test row `e_applicant`.
2. A form row with blank `role`, `recipient_email`, or `status` (the sheet has
   rows with an `envelope_id` and a blank `role`). Expected: the row survives
   with null signer columns and `pending_with = 'staff'` unless
   `envelope_status` says otherwise. Pinned in Task 1 row `e_blank` and Task 2
   row `p_blank`.
3. ISO timestamps with fractional seconds (`...T15:20:11.4270000Z`). Expected:
   they parse. Pinned in Task 1 row `e_iso`.
4. An email with stray spaces or capitals (`" Name@KIPPNJ.org"`). Expected: it
   still matches the roster. Pinned in Task 1 row `e_paterson`.
5. `envelope_status` blank on an old row whose signers all completed. Expected:
   `is_completed = true`, `pending_with` null. Pinned in Task 2 row `p_legacy`.

---

### Task 1: Source and staging model

**Files:**

- Modify: `models/google/sheets/sources-external.yml` (add 1 table)
- Create:
  `models/google/sheets/staging/stg_google_sheets__docusign__status_feed.sql`
- Create:
  `models/google/sheets/staging/properties/stg_google_sheets__docusign__status_feed.yml`
- Create:
  `tests/stg_google_sheets__docusign__status_feed__envelope_id_repeats_in_source.sql`
- Modify: `tests/properties.yml` (add 1 entry)

**Interfaces:**

- Produces `ref("stg_google_sheets__docusign__status_feed")`, 1 row per
  `envelope_id`, columns:

  | column                   | type      |
  | ------------------------ | --------- |
  | `envelope_id`            | string    |
  | `form_title`             | string    |
  | `sender_email`           | string    |
  | `staff_email`            | string    |
  | `approver_email`         | string    |
  | `staff_signer_status`    | string    |
  | `approver_signer_status` | string    |
  | `staff_role`             | string    |
  | `approver_role`          | string    |
  | `sent_timestamp`         | timestamp |
  | `envelope_status`        | string    |
  | `is_completed`           | bool      |
  | `is_voided_or_declined`  | bool      |

- [ ] **Step 1: Add the source.** In `sources-external.yml` under
      `google_sheets`, add `src_google_sheets__docusign__status_feed`:
      `format:     GOOGLE_SHEETS`, the spreadsheet URI,
      `sheet_range:     docusign_status_feed!A:J`, `skip_leading_rows: 1`, the
      10 columns from Global Constraints as `string` at source level (parallel
      to `external:`), and
      `config.meta.dagster.asset_key: [kipptaf, google, sheets, docusign,     status_feed]`.
      Copy the shape of `src_google_sheets__finalsite__goals`.

- [ ] **Step 2: Stage the source into your dev schema.**

  Run:
  `uv run dbt run-operation stage_external_sources --args "select: google_sheets.src_google_sheets__docusign__status_feed" --target dev`

  Expected: `1 of 1 (... ) CREATE EXTERNAL TABLE` with no error. A Drive
  permission error means the ADC user cannot read the sheet: stop and report.

- [ ] **Step 3: Write the failing unit test.** In the properties yml, add
      `unit_tests:` → `stg_google_sheets__docusign__status_feed__parse`. Mock
      the source with `format: sql` (the source is new, so dict introspection
      fails in CI). `given` rows (one `select ... union all` per row, all 10
      columns, null where unlisted):

  | row           | `datetime`                                          | `status`              | `recipient_email`           | `role`                                                                           | `envelope_status` |
  | ------------- | --------------------------------------------------- | --------------------- | --------------------------- | -------------------------------------------------------------------------------- | ----------------- |
  | `e_bare`      | `2025-05-01 11:51:01`                               | `completed,completed` | `a@kippnj.org,b@kippnj.org` | `Staff Member,Timesheet Approver`                                                | `completed`       |
  | `e_iso`       | `2025-11-03T15:20:11.4270000Z,2025-11-03T14:00:00Z` | `completed,sent`      | `c@kippnj.org,d@kippnj.org` | `Employee,Supervisor`                                                            | `sent`            |
  | `e_paterson`  | `2025-11-04 09:00:00`                               | `sent`                | `E@PatersonPrep.org`        | `Employee`                                                                       | `sent`            |
  | `e_blank`     | `2025-11-05 09:00:00`                               | null                  | null                        | null                                                                             | null              |
  | `e_applicant` | `2025-11-06 09:00:00`                               | `completed,completed` | `f@kippnj.org,g@kippnj.org` | `KIPP New Jersey, TEAM, or KCNA Applicant,HR Contact of Former/Current Employer` | null              |
  | `e_dup`       | `2025-11-07 09:00:00`                               | `sent,created`        | `h@kippnj.org,i@kippnj.org` | `Staff Member,Timesheet Approver`                                                | `sent`            |
  | `e_dup`       | `2025-11-07 09:00:00`                               | `completed,completed` | `h@kippnj.org,i@kippnj.org` | `Staff Member,Timesheet Approver`                                                | `completed`       |
  | (null id)     | null                                                | null                  | null                        | null                                                                             | null              |

  `expect` rows (every row lists `envelope_id`, `staff_email`, `approver_email`,
  `staff_signer_status`, `approver_signer_status`, `staff_role`,
  `sent_timestamp`, `envelope_status`, `is_completed`, `is_voided_or_declined`):

  - `e_bare`: `a@kippnj.org`, `b@kippnj.org`, `completed`, `completed`,
    `Staff Member`, `2025-05-01 15:51:01 UTC`, `completed`, true, false
  - `e_iso`: `c@kippnj.org`, `d@kippnj.org`, `completed`, `sent`, `Employee`,
    `2025-11-03 14:00:00 UTC`, `sent`, false, false
  - `e_paterson`: `e@kippnj.org`, null, `sent`, null, `Employee`,
    `2025-11-04 14:00:00 UTC`, `sent`, false, false
  - `e_blank`: null, null, null, null, null, `2025-11-05 14:00:00 UTC`, null,
    false, false
  - `e_applicant`: `f@kippnj.org`, `g@kippnj.org`, `completed`, `completed`,
    `KIPP New Jersey`, `2025-11-06 14:00:00 UTC`, null, true, false
  - `e_dup`: `h@kippnj.org`, `i@kippnj.org`, `completed`, `completed`,
    `Staff Member`, `2025-11-07 14:00:00 UTC`, `completed`, true, false

  The null-id row is absent from `expect`.

- [ ] **Step 4: Run it and see it fail.**

  Run:
  `uv run dbt test --select "stg_google_sheets__docusign__status_feed,test_type:unit" --target dev`

  Expected: FAIL (model does not exist).

- [ ] **Step 5: Write the model.** Shape is the builder's call within these
      fixed points:

  - Filter `envelope_id is not null`.
  - Split `status`, `recipient_email`, `role` on `,`; signer 1 =
    `[safe_offset(0)]`, signer 2 = `[safe_offset(1)]`.
  - Emails: `trim`, `lower`, then
    `replace(..., '@patersonprep.org', '@kippnj.org')`. S8 allows 1 nesting
    level, so stage it across CTEs.
  - `sender_email = lower(sender)`;
    `envelope_status = lower(nullif(trim(envelope_status), ''))` split across
    CTEs as S8 requires.
  - `sent_timestamp`:
    `(select min(coalesce(safe.parse_timestamp('%Y-%m-%dT%H:%M:%E*SZ', d), safe.parse_timestamp('%F %T', d, 'America/New_York'))) from unnest(split(datetime, ',')) as d)`
    (the S3 scalar-over-unnest form).
  - `is_completed`: `envelope_status = 'completed'` when `envelope_status` is
    not null; otherwise
    `staff_signer_status = 'completed' and coalesce(approver_signer_status, 'completed') = 'completed'`.
    Null inputs yield false, not null (wrap in `coalesce(..., false)`).
  - `is_voided_or_declined`:
    `coalesce(envelope_status in ('voided', 'declined'), false)`.
  - Dedup last:
    `dbt_utils.deduplicate(relation=<cte>, partition_by="envelope_id", order_by="is_completed desc, sent_timestamp desc")`
    with
    `-- trunk-ignore(sqlfluff/ST03): referenced via dbt_utils.deduplicate below`
    above the CTE.

- [ ] **Step 6: Run the unit test and see it pass.** Same command as Step 4.
      Expected: PASS.

- [ ] **Step 7: Finish the properties yml.** Model `description` and every
      column described. Tests:

  - `envelope_id`: `unique`, `config: severity: error` (proves the dedup).
  - `staff_role`: `accepted_values` `[Staff Member, Employee]`,
    `config: severity: warn`, description naming the DocuSign template's signer
    order as the thing to check.
  - `staff_email`, `approver_email`, `sender_email`:
    `config.meta.contains_pii: true`.

  No `not_null` on `envelope_id`: the `where` filter guarantees it.

- [ ] **Step 8: Add the source-duplicate warn test.**
      `tests/stg_google_sheets__docusign__status_feed__envelope_id_repeats_in_source.sql`
      starts with
      `-- depends_on: {{ ref("stg_google_sheets__docusign__status_feed") }}`,
      reads the `source()`, and returns 1 row per `envelope_id` with
      `count(*) > 1` (null ids excluded). In `tests/properties.yml` add the
      entry: description says the Zap's lookup-or-create raced and wrote 2 rows
      for 1 form, and to delete the stale row in the sheet;
      `config: tags:     [google_sheet]`, `severity: warn`,
      `meta.dagster.ref.name:     stg_google_sheets__docusign__status_feed`.

- [ ] **Step 9: Build against live data.**

  Run:
  `uv run dbt build --select stg_google_sheets__docusign__status_feed --target dev 2>&1 | tail -n 30`

  Expected: model builds; `unique` passes; the source-duplicate test passes or
  warns. Then, by BigQuery MCP on the dev table: `count(*)` equals the count of
  distinct non-blank `envelope_id` in the sheet (read with
  `mcp__claude_ai_Google_Sheets__get_values`), and
  `countif(sent_timestamp is null)` is 0. Pick 1 bare-format envelope and
  compare its `sent_timestamp` to DocuSign's `sentDateTime` via Zapier MCP
  `docusign_make_api_get_request`; a 4- or 5-hour gap means the time zone
  assumption is wrong: stop and report.

- [ ] **Step 10: Commit.**

  ```bash
  git -C <worktree> add -u && git -C <worktree> add src/dbt/kipptaf/models/google/sheets/staging src/dbt/kipptaf/tests/stg_google_sheets__docusign__status_feed__envelope_id_repeats_in_source.sql
  git -C <worktree> commit -m "feat(dbt): stage the DocuSign status feed sheet"
  ```

### Task 2: Rewrite `rpt_tableau__grants_timesheets`

**Files:**

- Modify (replace): `models/extracts/tableau/rpt_tableau__grants_timesheets.sql`
- Modify (replace):
  `models/extracts/tableau/properties/rpt_tableau__grants_timesheets.yml`

**Interfaces:**

- Consumes the Task 1 model and its columns.
- Consumes `int_people__staff_roster` (`mail` unique among non-null rows today;
  `formatted_name`, plus the contract columns) and
  `int_people__location_crosswalk` (`location_name`, `location_clean_name`,
  `campus_name`).
- Produces `ref("rpt_tableau__grants_timesheets")`, 1 row per `envelope_id`: the
  11 contract columns plus `envelope_id`, `form_title`, `sent_timestamp`
  (timestamp), `envelope_status`, `is_completed` (bool), `is_voided_or_declined`
  (bool), `staff_email`, `approver_email`, `staff_signer_status`,
  `approver_signer_status`, `pending_with`, `staff_full_name`,
  `approver_full_name`, `approver_mail`, `approver_sam_account_name`,
  `is_staff_matched` (bool), `staff_display_name`, `approver_display_name`.

- [ ] **Step 1: Write the failing unit test.** In the properties yml, add
      `rpt_tableau__grants_timesheets__pending_with`. Mock the `stg_` with
      `format: sql` (new in this PR); mock the roster and crosswalk as dict rows
      with only the columns the model reads. Roster rows: staff `s1@kippnj.org`
      (formatted_name `Staff One`, a `home_work_location_name` the crosswalk
      maps) and approver `a1@kippnj.org` (`Approver One`). `given` stg rows and
      `expect`:

  | row          | stg inputs                                                      | expect `pending_with` | `is_staff_matched` | `staff_display_name`     | `approver_display_name` |
  | ------------ | --------------------------------------------------------------- | --------------------- | ------------------ | ------------------------ | ----------------------- |
  | `p_done`     | `is_completed` true, statuses `completed`/`completed`           | null                  | true               | `Staff One`              | `Approver One`          |
  | `p_void`     | `is_voided_or_declined` true, statuses `sent`/`created`         | null                  | true               | `Staff One`              | `Approver One`          |
  | `p_staff`    | statuses `sent`/`created`                                       | `staff`               | true               | `Staff One`              | `Approver One`          |
  | `p_approver` | statuses `completed`/`sent`                                     | `approver`            | true               | `Staff One`              | `Approver One`          |
  | `p_single`   | staff status `sent`, approver columns null                      | `staff`               | true               | `Staff One`              | null                    |
  | `p_blank`    | every signer column null, `is_completed` false                  | `staff`               | false              | null                     | null                    |
  | `p_unknown`  | staff email `x@patersonprep-old.org`, statuses `sent`/`created` | `staff`               | false              | `x@patersonprep-old.org` | `Approver One`          |
  | `p_legacy`   | `envelope_status` null, `is_completed` true                     | null                  | true               | `Staff One`              | `Approver One`          |

  Every `expect` row also lists `envelope_id` and `location_clean_name` (the
  crosswalk value for matched staff, null for `p_blank` and `p_unknown`).

- [ ] **Step 2: Run it and see it fail.**

  Run:
  `uv run dbt test --select "rpt_tableau__grants_timesheets,test_type:unit" --target dev --defer --state /workspaces/teamster/src/dbt/kipptaf/target/prod`

  Expected: FAIL (model disabled or columns missing).

- [ ] **Step 3: Write the model.** Left join the roster twice (`sr` on
      `sf.staff_email = sr.mail`, `ar` on `sf.approver_email = ar.mail`) and the
      crosswalk on `sr.home_work_location_name = lc.location_name`. Keep the
      `-- trunk-ignore(sqlfluff/ST06): contract column order is mandated` line
      above the select. `pending_with` is a `case`: completed or voided/declined
      → null; `coalesce(staff_signer_status, '') != 'completed'` → `'staff'`;
      else `'approver'`. `is_staff_matched` = `sr.mail is not null`. Display
      names = `coalesce(<formatted_name>, <email>)`. No `select *` in the final
      select (A9).

- [ ] **Step 4: Run the unit test and see it pass.** Same command as Step 2.
      Expected: PASS.

- [ ] **Step 5: Replace the properties yml.** Drop `enabled: false`. Model and
      every column described. Tests, all `config: severity: error`:

  - `envelope_id`: `unique` and `not_null`.
  - `home_business_unit_name`: keep the existing `accepted_values` list. Drop
    the old `not_null` on it and on `location_clean_name`: unmatched forms carry
    null contract columns by design (spec §3).

  `config.meta.contains_pii: true` on `mail`, `user_principal_name`,
  `sam_account_name`, `reports_to_mail`, `reports_to_sam_account_name`,
  `staff_email`, `approver_email`, `staff_full_name`, `approver_full_name`,
  `approver_mail`, `approver_sam_account_name`, `staff_display_name`,
  `approver_display_name`.

- [ ] **Step 6: Build against prod data.**

  Run:
  `uv run dbt build --select stg_google_sheets__docusign__status_feed rpt_tableau__grants_timesheets --target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod 2>&1 | tail -n 30`

  Expected: both build; every `error` test passes. Then by BigQuery MCP on the
  dev `rpt_` table:

  - `count(*)` equals the Task 1 `stg_` count.
  - `countif(not is_staff_matched)`: print the unmatched `staff_email` list in
    the terminal only (PII), and note the count for the PR.
  - `countif(pending_with is not null)` grouped by `pending_with`: compare with
    the sheet's current pending forms (21 on 2026-12-03; it drifts as forms
    move). Explain any gap before going on.

- [ ] **Step 7: Commit.**

  ```bash
  git -C <worktree> add -u
  git -C <worktree> commit -m "feat(dbt): rebuild grants timesheets extract on the DocuSign feed"
  ```

### Task 3: Exposure, lint, staging, PR

**Files:**

- Modify: `models/exposures/tableau.yml` (lines 95-96)

**Interfaces:**

- Consumes `ref("rpt_tableau__grants_timesheets")` from Task 2.

- [ ] **Step 1: Re-enable the exposure.** Delete `enabled: false` under
      `federal_grants_timesheet_approval` `config:`. Leave id and
      `cron_schedule` unchanged.

- [ ] **Step 2: Parse.**

  Run: `uv run dbt parse --no-partial-parse 2>&1 | tail -n 5`

  Expected: no errors. Then `uv run python scripts/check_dbt_standard.py --help`
  from the repo root to find the diff flag, and run it against `origin/main`.
  Expected: no A1/A5/A8/A9 violations on the new lines.

- [ ] **Step 3: Lint.** From the worktree:
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <every     changed file> </dev/null`.
      Expected: no findings. Fix any, re-run.

- [ ] **Step 4: Commit and push.**

  ```bash
  git -C <worktree> add -u
  git -C <worktree> commit -m "feat(dbt): re-enable the federal grants timesheet exposure"
  git -C <worktree> push
  ```

- [ ] **Step 5: Stage the source for CI (shared write).** Ask the user first; it
      writes `zz_stg_kipptaf_google_sheets`. With their go-ahead, in its own
      Bash call:
      `uv run dbt run-operation stage_external_sources --args     "select: google_sheets.src_google_sheets__docusign__status_feed" --target     staging`.
      Expected: `CREATE EXTERNAL TABLE`.

- [ ] **Step 6: Open the PR** with `mcp__github__create_pull_request`, body from
      `.github/pull_request_template.md`, `Closes #6580`. Reviewer notes carry:
      the unmatched-signer count (no names), the pending count check, the A2
      note (no staff mart carries the RLS contract columns; `rpt_` reads
      `int_people__staff_roster` as the old model did; before linking a mart-gap
      issue, ask the user per root CLAUDE.md), and the after-merge steps from
      the spec (workbook owner swaps the data source, applies the RLS block).
      Verify the returned title and body.

- [ ] **Step 7: Offer CI watch and `claude-review` response** per root
      CLAUDE.md.
