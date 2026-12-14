# Signature Request Facts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace PR #6586's wide `fct_grants_timesheet_forms` with a form fact
and a signer fact, keeping `rpt_tableau__grants_timesheets`' output unchanged.

**Architecture:** Staging keeps 1 row per envelope with signer values as arrays;
a source `int_` unnests them to 1 row per signer; 2 domain `int_` models feed 2
view facts (parent and child); the rpt pivots signers back to staff and approver
columns.

**Tech Stack:** dbt (kipptaf project), BigQuery, dbt unit tests.

**Spec:** `docs/superpowers/specs/2026-12-11-signature-request-facts-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/refactor/claude-signature-request-facts`.
  Every command runs from `<worktree>/src/dbt/kipptaf` with `uv run`; git uses
  `git -C <worktree>`.
- Before the first build, invoke the `dbt-local-dev` skill. Builds use
  `--target dev --defer --favor-state --state /workspaces/teamster/src/dbt/kipptaf/target/prod`.
  Never `--target staging` or `prod`.
- Read the nearest rules before editing: `.claude/rules/dbt-sql.md`,
  `dbt-yaml.md`, `dbt-architecture.md`, `dbt-marts.md`, `ferpa-pii.md` (open
  with Read).
- Hashes: `signature_request_key = generate_surrogate_key(["envelope_id"])` in
  both facts;
  `signature_request_signer_key = generate_surrogate_key(["envelope_id", "routing_order"])`.
- `routing_order` is `offset + 1` (1 = staff, 2 = approver).
- Tag `contains_pii: true` on every email, name, and `form_title` column, as
  #6586 does.
- Mart and rpt tests are `error`. The moved `signer_role` `accepted_values` test
  stays `warn` with #6586's description.
- No sender filter in the rpt; `sender_email` stays off the facts.
- Commit messages: conventional commits, ending with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage named files.

## Review Focus

1. A 2-signer row with 1 bare timestamp: both signer timestamps null, envelope
   timestamp kept (Task 2 fixture `e_bare`).
2. A single-signer form: 1 signer row with the envelope's timestamp, and the rpt
   shows null approver columns and `pending_with` from the staff row only (Task
   2 `e_paterson`, Task 5 `single`).
3. An envelope with no recipients: no signer rows; the rpt still shows the form
   with null `pending_with` (Task 2 `e_blank`, Task 5 `no_signers`).
4. Both signers completed but the envelope still `sent`: no signer is awaiting
   (Task 3 `both_done_open`).
5. A signer who matches a roster email but has no primary work-history row on
   the sent date: null `staff_work_history_key`, email kept (Task 4
   `no_primary`).

---

### Task 0: Baseline snapshot of #6586's rpt

**Files:** none in the repo. Output:
`/tmp/claude-1000/s/643354746594/scratchpad/baseline_rpt.json`.

- [ ] **Step 1:** Invoke `dbt-local-dev`. Stage the sheet source into dev:
      `uv run dbt run-operation stage_external_sources --target dev --args "select: google_sheets.src_google_sheets__docusign__status_feed"`.
      If it fails on Drive credentials, stop and report.
- [ ] **Step 2:** Build the chain at the base commit:
      `uv run dbt build --select +rpt_tableau__grants_timesheets,fct_grants_timesheet_forms --exclude resource_type:test <defer flags>`.
      Expected: every selected node succeeds.
- [ ] **Step 3:** Read every row of the dev rpt with BigQuery MCP
      `execute_sql_readonly`
      (`select * from <dev tableau dataset>.rpt_tableau__grants_timesheets`) and
      save the result to the output path. Expected: 870 rows. Keep it local
      (PII).

### Task 1: Staging keeps signers as arrays

**Files:**

- Modify:
  `models/google/sheets/staging/stg_google_sheets__docusign__status_feed.sql`
- Modify:
  `models/google/sheets/staging/properties/stg_google_sheets__docusign__status_feed.yml`

**Interfaces:**

- Produces columns: `envelope_id`, `form_title`, `sender_email`,
  `envelope_status`, `sent_timestamp`, `sent_date` (date), `is_completed`,
  `is_voided_or_declined`, `signer_emails`, `signer_statuses`, `signer_roles`
  (array<string>), `signer_sent_timestamps` (array<timestamp>).

- [ ] **Step 1: Rewrite unit test
      `stg_google_sheets__docusign__status_feed__parse`.** Same input rows;
      expect the new columns. Key assertions: `e_iso`
      `signer_sent_timestamps = [2025-11-03 15:20:11.427, 2025-11-03 14:00:00]`,
      `sent_timestamp = 2025-11-03 14:00:00`; `e_paterson`
      `signer_emails = [e@kippnj.org]`; `e_blank` `signer_emails = []`; `e_bare`
      `sent_date = 2025-05-01`; `e_dup` and `e_race` keep the same winning row
      as today; `e_declined` `is_voided_or_declined = true`. Add row
      `e_3signers` (`'completed,completed,declined'`, 3 emails, envelope status
      null) expecting `is_voided_or_declined = true`, `is_completed = false`.
      Use `format: sql` for `expect` (arrays).
- [ ] **Step 2:** Run
      `uv run dbt test --select "test_type:unit,stg_google_sheets__docusign__status_feed" <defer flags>`.
      Expected: FAIL (new columns missing).
- [ ] **Step 3:** Implement. Clean each array element as #6586 cleans the pair
      columns; parse each `datetime` element with the existing 2 formats.
      `is_voided_or_declined` and the `is_completed` fallback read the whole
      `signer_statuses` array (scalar aggregate over `unnest`, S3). The dedup
      `order_by` reads `signer_statuses[safe_offset(0)]` and `[safe_offset(1)]`.
      `sent_date = date(sent_timestamp, '{{ var("local_timezone") }}')`.
- [ ] **Step 4:** Rerun the unit test. Expected: PASS. Update the YAML: drop the
      7 pair columns and the `staff_role` test (it moves in Task 2), describe
      the 5 new columns.
- [ ] **Step 5:** Commit
      `refactor(dbt): keep DocuSign signers as arrays in staging`.

### Task 2: Source int unnests signers

**Files:**

- Create:
  `models/google/sheets/intermediate/int_google_sheets__docusign__status_feed__signers.sql`
- Create:
  `models/google/sheets/intermediate/properties/int_google_sheets__docusign__status_feed__signers.yml`

**Interfaces:**

- Consumes: Task 1 columns.
- Produces (1 row per `envelope_id` × `routing_order`): `envelope_id`,
  `routing_order` (int64), `signer_email`, `signer_status`, `signer_role`,
  `signer_sent_timestamp` (timestamp), `is_voided_or_declined` (carried for the
  test scope).

- [ ] **Step 1: Unit test
      `int_google_sheets__docusign__status_feed__signers__unnest`.** Mock the
      `stg_` with `format: sql`. Assertions: `e_iso` → 2 rows with their own
      timestamps; `e_bare` (2 emails, 1 timestamp) → 2 rows, both
      `signer_sent_timestamp` null; `e_paterson` (1 email, 1 timestamp) → 1 row
      with that timestamp; `e_blank` → 0 rows; `e_short` (2 emails, 1 status) →
      row 2 `signer_status` null.
- [ ] **Step 2:** Run it. Expected: FAIL (model missing).
- [ ] **Step 3:** Implement with `unnest(signer_emails) with offset`;
      `signer_sent_timestamp` uses the same offset only when
      `array_length(signer_sent_timestamps) = array_length(signer_emails)`.
- [ ] **Step 4:** Rerun. Expected: PASS. YAML: model-level
      `dbt_utils.unique_combination_of_columns` on (`envelope_id`,
      `routing_order`) at `error`; the moved `accepted_values` on `signer_role`,
      `warn`, `where: routing_order = 1 and not is_voided_or_declined`.
- [ ] **Step 5:** Commit
      `feat(dbt): unnest DocuSign signers to 1 row per signer`.

### Task 3: Domain ints

**Files:**

- Delete: `models/people/intermediate/int_people__grants_timesheet_forms.sql`
  and its properties yml
- Create: `models/people/intermediate/int_people__signature_requests.sql` and
  properties yml
- Create: `models/people/intermediate/int_people__signature_request_signers.sql`
  and properties yml

**Interfaces:**

- `int_people__signature_requests` (envelope): `envelope_id`, `form_title`,
  `sender_email`, `envelope_status`, `sent_timestamp`, `sent_date`,
  `is_completed`, `is_voided_or_declined`.
- `int_people__signature_request_signers` (envelope × signer): Task 2 columns
  except `is_voided_or_declined`, plus `employee_number` (from
  `int_people__staff_roster` on `mail`), `sent_date`, `is_awaiting_signature`
  (bool).

- [ ] **Step 1: Unit test `int_people__signature_request_signers__awaiting`**
      (replaces `int_people__grants_timesheet_forms__pending_with`). Cases:
      `staff_pending` → signer 1 true, signer 2 false; `approver_pending` →
      signer 1 false, signer 2 true; `completed` → both false; `voided` → both
      false; `both_done_open` (both `completed`, envelope `sent`) → both false;
      `unmatched` → `employee_number` null, row kept.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. `is_awaiting_signature` is true on the lowest
      `routing_order` whose `signer_status != 'completed'`, when the envelope is
      neither completed nor voided/declined. Compute the lowest incomplete order
      in a CTE grouped by `envelope_id` (a `min` aggregate, not a pick).
      Envelope int is a plain select from the `stg_`.
- [ ] **Step 4:** Rerun. Expected: PASS. YAML: `unique` on `envelope_id`
      (envelope int) and `unique_combination_of_columns` (signer int), both
      `error`.
- [ ] **Step 5:** Commit `feat(dbt): add signature request domain ints`.

### Task 4: Facts

**Files:**

- Delete: `models/marts/facts/fct_grants_timesheet_forms.sql` and its properties
  yml
- Create: `models/marts/facts/fct_signature_requests.sql` and properties yml
- Create: `models/marts/facts/fct_signature_request_signers.sql` and properties
  yml
- Modify: `models/exposures/cube.yml` (swap the old fact for both new ones)

**Interfaces:**

- `fct_signature_requests`: `signature_request_key` (PK), `sent_date_key` (FK
  `dim_dates`), `sent_timestamp`, `form_title`, `envelope_status`,
  `is_completed`, `is_voided_or_declined`.
- `fct_signature_request_signers`: `signature_request_signer_key` (PK),
  `signature_request_key` (FK `fct_signature_requests`),
  `staff_work_history_key` (FK `dim_staff_work_history`), `routing_order`,
  `signer_role`, `signer_email`, `signer_status`, `signer_sent_timestamp`,
  `is_awaiting_signature`.

- [ ] **Step 1: Unit test `fct_signature_request_signers__as_of_work_history`**,
      ported from `fct_grants_timesheet_forms__as_of_work_history` (same
      windows). Cases: sent on a window's first day, last day, and mid-window →
      that window's key; a non-primary row covering the date is ignored;
      `unmatched` → null key; `no_primary` (matched, only a non-primary row) →
      null key, email kept. Approver rows get the same as-of pick.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. As-of join exactly as #6586: `staff_key(...)` macro
      on `employee_number` (nullable), `between` on the window,
      `is_primary_position` in the `on`. FKs under `config.meta.foreign_key`;
      PKs with `primary_key` constraint `warn_unsupported: false` and `unique`.
- [ ] **Step 4:** Rerun. Expected: PASS. Run
      `uv run scripts/generate_marts_reference.py` from the worktree root and
      keep its output.
- [ ] **Step 5:** Commit
      `feat(dbt): split signature requests into form and signer facts`.

### Task 5: rpt pivot

**Files:**

- Modify: `models/extracts/tableau/rpt_tableau__grants_timesheets.sql`
- Modify:
  `models/extracts/tableau/properties/rpt_tableau__grants_timesheets.yml` (unit
  test only; the 30 columns stay)

**Interfaces:**

- Consumes: Task 4 facts, `dim_staff_work_history`, `dim_staff`,
  `dim_locations`, `dim_work_assignment_jobs`.
- Produces: #6586's 30 columns, same names and types.

- [ ] **Step 1: Rewrite unit test `rpt_tableau__grants_timesheets__mart_joins`**
      onto the new facts. Keep #6586's cases (no manager, excluded location,
      unmatched staff, job-function fallback) with the same expected rows; add
      `single` (1 signer: approver columns null, `pending_with = 'staff'` while
      open) and `no_signers` (form row present, staff and approver columns null,
      `pending_with` null).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Join the signer fact twice (`routing_order = 1` and
      `= 2` in each `on`, S11); each signer joins its own work-history row, then
      `dim_staff`. Staff-side joins (location, manager, job fallback) unchanged
      from #6586. `grants_timesheet_form_key` is `f.signature_request_key`;
      `pending_with` is a `case` over the 2 `is_awaiting_signature` flags.
- [ ] **Step 4:** Rerun. Expected: PASS.
- [ ] **Step 5:** Commit
      `refactor(dbt): pivot signer facts in the grants timesheet extract`.

### Task 6: Verify against the baseline

- [ ] **Step 1:** Build the new chain:
      `uv run dbt build --select +rpt_tableau__grants_timesheets <defer flags>`.
      Expected: all models and tests pass.
- [ ] **Step 2:** Read the dev rpt as in Task 0, Step 3, and compare with
      `baseline_rpt.json` row by row on all 30 columns, in both directions.
      Expected: 0 differences outside the spec's _Known differences_. Report:
      rows differing per known case; approvers with a name in the baseline and
      the email fallback now. Any count above 0 goes to the user before Task 7.
- [ ] **Step 3:** Layer check:
      `uv run scripts/check_dbt_standard.py --project-dir src/dbt/kipptaf --diff <(git -C <worktree> diff -U0 origin/cristinabaldor/feat/claude-docusign-status-feed)`
      from the worktree root, after `uv run dbt parse`. Expected: exit 0.
- [ ] **Step 4:** `trunk check --force --no-fix` on every touched file (see the
      `trunk-lint` skill for the binary). Expected: no lint issues.
- [ ] **Step 5:** Commit any fixes.

### Task 7: Stacked PR

- [ ] **Step 1:** Push the branch. Open a PR with base
      `cristinabaldor/feat/claude-docusign-status-feed`, body from
      `.github/pull_request_template.md`, `Refs #6580`, the Task 6 counts, and a
      note that stacked PRs get no `claude-review` or dbt Cloud CI.
- [ ] **Step 2:** Check the returned title and body match intent. Report the
      URL.
