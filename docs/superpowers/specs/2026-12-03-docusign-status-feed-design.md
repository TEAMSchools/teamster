# DocuSign status feed for the Federal Grants Timesheet Approval dashboard

Issue: [#6580](https://github.com/TEAMSchools/teamster/issues/6580)

## Why

The federal grants team sends staff DocuSign forms (semi-annual certifications,
stipend certifications, timesheets, CSP timesheets). Each form goes to a staff
member and usually a timesheet approver. The team needs to see which forms are
still waiting on a signature, and on whom.

A Zap writes each form to the `docusign_status_feed` tab of the grants
spreadsheet. Names, location, and entity came from per-row formulas in columns
J:O that looked up a roster tab. The Zap never fills those formulas on the rows
it adds, so new rows showed blank names in the Federal Grants Timesheet Approval
workbook. This design moves the lookup into dbt. The workbook reads a dbt model
through an extract, and the sheet holds only what the Zap writes.

## Goals

- Every form shows the staff member's and approver's names, and the staff
  member's location and entity, with no sheet formulas.
- Every form shows whether it is complete and, if not, whether it waits on the
  staff member or the approver.
- New forms appear without anyone touching the sheet.

## Non-goals

- Staff who should have been sent a form but were not. The feed has no
  expected-signer list.
- Pulling DocuSign data directly. The Zap stays the source.
- Rebuilding the workbook. Its owner swaps its data source to the new model;
  this work does not edit the workbook.

## Anti-goals

- A form silently disappearing because its signer did not match the roster.
  Unmatched forms stay in the model, labeled with the signer's email and
  flagged.

## How the feed works today

The Zap (Zapier id 284700762) runs:

1. Trigger: DocuSign "Envelope Status Updated" with no status filter. It fires
   when a form is sent, signed, completed, voided, or declined, for forms
   created by the connected DocuSign account.
2. Filter: sender is `federalgrants@kippnj.org`.
3. Look up the row whose column A equals the envelope id. If none, create it
   with columns A:I.
4. Update that row: column C gets every signer's current status, comma-joined in
   signer order. Column J gets the envelope's own status (`envelope_status`),
   once the Zap owner maps it.

The tab therefore holds 1 row per form, overwritten in place as signers act. On
2026-12-03 the tab was cleaned to that shape: the earlier Zap version's
superseded "sent" rows were deleted, column A and G were set to the envelope id
on every row, and the J:O formula columns were cleared. A backup is in the
`docusign_status_feed_backup_2026-12-03` tab.

Columns, all text:

| Column | Header               | Content                                                                                                         |
| ------ | -------------------- | --------------------------------------------------------------------------------------------------------------- |
| A      | `envelope_id`        | DocuSign envelope id                                                                                            |
| B      | `datetime`           | Signers' sent time: `YYYY-MM-DD HH:MM:SS`, or ISO timestamps comma-joined per signer                            |
| C      | `status`             | Signers' statuses, comma-joined (`completed,sent`)                                                              |
| D      | `recipient_name`     | Signers' names, comma-joined; names themselves contain commas, so this is not splittable                        |
| E      | `recipient_email`    | Signers' emails, comma-joined, mixed case                                                                       |
| F      | `role`               | Signers' role names (`Staff Member,Timesheet Approver` or `Employee,Supervisor`; 1 role on single-signer forms) |
| G      | `envelope_unique_id` | Same as A                                                                                                       |
| H      | `sender`             | Sender email                                                                                                    |
| I      | `form_title`         | Document name                                                                                                   |
| J      | `envelope_status`    | Envelope status; blank on rows written before the Zap change                                                    |

## Approaches considered

- **Tableau relationships to the roster tab.** Tried first. Hand-edited workbook
  XML failed to render on Server twice; abandoned as too fragile.
- **Pull DocuSign through a Dagster asset.** Every status straight from DocuSign
  and no Zap, but needs DocuSign API access and new ingestion code. Kept as the
  fallback if the Zap proves unreliable.
- **dbt over the Zap's sheet (chosen).** The Zap already keeps 1 row per form
  with current statuses; dbt only parses it and joins the roster.

Roster source: `int_people__staff_roster` and `int_people__location_crosswalk`,
the same models the disabled version of this extract read. The staff marts were
considered first (rule A2) and checked: `dim_staff.work_email` equals the roster
email for every staff member and home business unit matches for all. They were
dropped because this workbook is one of the 12 gated by the Tableau row-level
security contract in `2026-07-30-tableau-rls-entra-migration-design.md`, whose
columns (`job_function`, `sam_account_name`, `reports_to_*`,
`location_clean_name` from the crosswalk) come from the roster and are not on
the marts. Reading the roster keeps this extract on the same contract as the
other 11 and adds no new edge: the model already read it.

## Design

### 1. Source

`src_google_sheets__docusign__status_feed` in
`src/dbt/kipptaf/models/google/sheets/sources-external.yml`: spreadsheet
`1b69cLQRC36yrc_zwVSLzbB6gn0U3KOzkq5i043g0lhM`, `sheet_range`
`docusign_status_feed!A:J`, `skip_leading_rows: 1`, columns A:J declared as
`string` (the range is all text, so header autodetect fails without them).
Dagster asset key `kipptaf/google/sheets/docusign/status_feed`. No other source
reads this spreadsheet.

### 2. `stg_google_sheets__docusign__status_feed`

1 row per form. Filters rows with a null `envelope_id` (empty grid rows).

- Keys and text: `envelope_id`, `form_title`, `sender_email` (lowercased).
- Signer split by position: signer 1 is the staff member, signer 2 the approver.
  Position comes from the Zap writing signers in routing order; `role` confirms
  it.
  - `staff_email`, `approver_email`: split column E, trimmed, lowercased, with
    `@patersonprep.org` rewritten to `@kippnj.org` (Paterson Prep staff sign
    with their school domain; the roster holds only the `@kippnj.org` address).
  - `staff_signer_status`, `approver_signer_status`: split column C.
  - `staff_role`, `approver_role`: split column F.
  - Single-signer forms (CSP) have null approver columns.
- `sent_timestamp`: the earliest parsed timestamp in column B. ISO values end in
  `Z` and are UTC. Bare `YYYY-MM-DD HH:MM:SS` values are taken as
  `America/New_York`, Claude's call on the assumption that Zapier formats them
  in the account's Eastern time zone; the builder confirms it by comparing 1
  bare-format envelope against DocuSign's own `sentDateTime` (Zapier MCP
  `docusign_make_api_get_request`).
- `envelope_status`: column J, lowercased; null when blank.
- `is_completed`: `envelope_status = 'completed'`, or, when `envelope_status` is
  null, every signer status is `completed`.
- `is_voided_or_declined`: `envelope_status` in (`voided`, `declined`).

Tests: `unique` and `not_null` on `envelope_id`, severity `warn` (the Zap's
lookup-or-create could race and write 2 rows for 1 form) with a
`dbt_utils.deduplicate` defense on `envelope_id` that keeps the completed row,
then the latest `sent_timestamp`; per the repo's warn-defend-error rule, the
warn test reads the source in a singular test. A `warn` `accepted_values` on
`staff_role` lists the 2 known role pairs, so a new template whose signer order
differs gets noticed. A unit test covers the email split, the Paterson rewrite,
both timestamp formats, and a single-signer row.

### 3. `rpt_tableau__grants_timesheets`

Re-enabled under its existing name so the disabled exposure keeps its link; its
SQL and properties are replaced (the old model read retired Alchemer data). 1
row per form, reading the staging model, `int_people__staff_roster`, and
`int_people__location_crosswalk`.

- From staging: `envelope_id`, `form_title`, `sent_timestamp`,
  `envelope_status`, `is_completed`, both signer emails and statuses.
- `pending_with`: `null` when complete or voided/declined; `staff` when the
  staff signer status is not `completed`; otherwise `approver`.
- Staff member: the roster row whose `mail` equals `staff_email`. It supplies
  the 11 row-level security contract columns under their contract names
  (`location_clean_name` and `campus_name` through the location crosswalk, plus
  `home_business_unit_name`, `home_department_name`, `job_function`,
  `job_title`, `mail`, `user_principal_name`, `sam_account_name`,
  `reports_to_mail`, `reports_to_sam_account_name`), and `staff_full_name` from
  the roster's formatted name. Follow the contract spec for derivations; do not
  invent new ones. The roster keeps terminated staff, so former staff still
  match.
- Approver: the roster row whose `mail` equals `approver_email` supplies
  `approver_full_name`, `approver_mail`, and `approver_sam_account_name`, so the
  workbook can let an approver see the forms waiting on them (the remediation
  plan's check: "a certifier sees their own timesheet; their approver sees it").
  The approver is not always the staff member's `reports_to` manager.
- `is_staff_matched`: the staff email matched a roster row.
- `staff_display_name`, `approver_display_name`: the full name, or the signer's
  email when the email matched no roster row (Cristina's call, so the dashboard
  never shows a blank signer). The dashboard labels signers with these.

Left joins throughout, so unmatched forms stay. Their contract columns are null;
who can see a row with null gate columns is decided by the workbook's row-level
security block, which the workbook owner checks during the data-source swap.
Name, email, and identity columns carry `config.meta.contains_pii: true` (staff
policy).

Tests: `unique` on `envelope_id`, severity `error`. A unit test covers
`pending_with` for each state.

### 4. Exposure

Re-enable `federal_grants_timesheet_approval` in `models/exposures/tableau.yml`
with its existing id and point it at the model, but remove its `cron_schedule`
(Claude's call). A cron there becomes an hourly Dagster extract refresh, and the
workbook has no extract until its owner swaps the data source; that refresh
failing every hour is why the exposure was disabled.

## Before the build

The spreadsheet's owner shares it as a reader with
`dbt-user@teamster-332318.iam.gserviceaccount.com` and
`user-cloud-dagster-cloud-agent@teamster-332318.iam.gserviceaccount.com`, the 2
service accounts every other Sheets source in kipptaf is shared with. Today only
`codespaces@` has access, so the external table would fail in Dagster and dbt
Cloud.

## After merge (not code)

1. The Zap owner maps `envelope_status` (column J) to the trigger's envelope
   Status in the Zap's update step. Until then, voided and declined forms look
   pending.
2. The workbook owner swaps the workbook's data source to
   `kipptaf_extracts.rpt_tableau__grants_timesheets` as an extract, repoints its
   fields, and applies the row-level security block per the remediation plan.
3. A follow-up PR restores `cron_schedule` on the exposure once the workbook has
   an extract.

## Validation

- Staging row count equals the sheet's data rows.
- After the Paterson rewrite, the forms whose staff email matches no
  `dim_staff.work_email` are listed and checked by hand: expected to be staff no
  longer in the roster, not a join defect.
- `pending_with` counts match a hand count of the sheet's non-completed
  statuses.

## Left to the builder

- SQL shape, CTE names, and timestamp parsing.
- Whether `sent_timestamp` is per form or per signer, if the dashboard needs
  both.
- Which staff are "current" for a form signed by someone since terminated: the
  builder picks the most recent primary assignment and says so in the PR.
