# Signature request facts: a long shape for the DocuSign feed

Stacked on PR #6586 (`cristinabaldor/feat/claude-docusign-status-feed`). Refs
#6580.

## Why

PR #6586 adds `fct_grants_timesheet_forms`, 1 row per DocuSign envelope, with
the 2 signers as paired columns: `staff_signer_status` /
`approver_signer_status`, `staff_signer_email` / `approver_signer_email`, and a
work-history key for the staff signer beside a staff key for the approver.

The mart standard puts each value on the model whose grain gives it 1 answer
(_Grain_ in `.claude/rules/dbt-marts.md`) and keeps the core long, pivoting only
in the `rpt_` (A6). A signer's status, email, and sent time have 1 answer per
envelope × signer, so they belong in a signer-grain fact. The name also ties the
fact to 1 workbook: the feed already carries 4 form types (semi-annual
certifications, stipend certifications, timesheets, CSP timesheets), and a fact
is named by its grain.

The fact has 1 reader today, so this is the cheapest moment to change its shape.
Once Cube or a second workbook reads it, the same change is a breaking
migration.

This PR is a proposal from the data model owner to the author of #6586, who can
merge it into their branch.

## Goals

- 2 facts: `fct_signature_requests` (1 row per envelope) and
  `fct_signature_request_signers` (1 row per envelope × signer).
- `rpt_tableau__grants_timesheets` keeps #6586's output columns, names, and
  types, so the workbook owner's data-source swap after merge is unchanged.
- Both signers get the same treatment: each signer row links to its work-history
  row as of the request's sent date.

## Non-goals

- Changing #6586's `dim_staff_work_history` or `dim_staff` edits.
- Changing how the feed is parsed, deduplicated, or matched to the roster.
- A Cube model over the new facts.
- Pulling DocuSign directly instead of through the Zap's sheet.

## Anti-goals

- A form disappearing from the workbook. Unmatched signers stay, as in #6586.
- The workbook seeing different values than #6586's rpt would show, except for
  the 1 documented case under _Known differences_.

## Approaches

- **Parent fact plus child signer fact (chosen).** Each value sits at its own
  grain. Same pattern as `fct_behavioral_incidents` and
  `fct_behavioral_consequences`.
- **Signer fact only, repeating envelope columns on each row.** Copies the
  parent's values onto the child, which R9 forbids.
- **Envelope as a dimension plus a signer fact.** The envelope has a lifecycle
  and a sent date, so it is an event; events are facts here.
- **Keep #6586's wide fact.** Role-pair FKs have precedent
  (`fct_support_tickets`), but the paired status, email, and timestamp columns
  are a pivot in the core.

Names: generic (`signature_request`) over grants-specific, chosen by the data
model owner, so another DocuSign workflow lands in the same facts.

## Design

### Models

| Layer         | Model                                               | Change   | Grain             |
| ------------- | --------------------------------------------------- | -------- | ----------------- |
| `stg_`        | `stg_google_sheets__docusign__status_feed`          | modified | envelope          |
| Source `int_` | `int_google_sheets__docusign__status_feed__signers` | new      | envelope × signer |
| Domain `int_` | `int_people__signature_requests`                    | renamed  | envelope          |
| Domain `int_` | `int_people__signature_request_signers`             | new      | envelope × signer |
| Mart          | `fct_signature_requests`                            | renamed  | envelope          |
| Mart          | `fct_signature_request_signers`                     | new      | envelope × signer |
| `rpt_`        | `rpt_tableau__grants_timesheets`                    | modified | envelope          |

`int_people__grants_timesheet_forms` and `fct_grants_timesheet_forms` are
deleted (superseded; neither has reached prod). `cube.yml`'s
`cube_semantic_layer.depends_on` swaps the old fact for both new ones.

### 1. `stg_google_sheets__docusign__status_feed` (envelope)

Keeps its dedup, `envelope_id`, `form_title`, `sender_email`, `envelope_status`,
`sent_timestamp`, `is_completed`, and `is_voided_or_declined` as #6586 defines
them.

Replaces the 7 signer-pair columns (`staff_email`, `approver_email`,
`staff_signer_status`, `approver_signer_status`, `staff_role`, `approver_role`)
with 4 parallel arrays in routing order, each element already cleaned as #6586
cleans it today:

- `signer_emails`: trimmed, lowercased, Paterson Prep domain rewritten.
- `signer_statuses`: trimmed.
- `signer_roles`: trimmed.
- `signer_sent_timestamps`: each element parsed with #6586's 2 UTC formats.

Adds `sent_date`: `date(sent_timestamp, local_timezone)`, moved from the int
(S9, derived at entry).

`is_completed` and `is_voided_or_declined` read every element of
`signer_statuses`, not only positions 0 and 1: a decline by any signer sets
`is_voided_or_declined`, and the blank-envelope-status fallback for
`is_completed` needs every signer completed. No envelope has more than 2 signers
today, so no value changes.

The dedup's `order_by` reads `signer_statuses[safe_offset(0)]` and `[1]` where
it read the pair columns. Why arrays here and the split in a source `int_`: a
second `stg_` cannot read this one, so a signer-grain `stg_` would have to copy
the dedup.

### 2. `int_google_sheets__docusign__status_feed__signers` (source `int_`)

1 row per envelope × array position, from `unnest(signer_emails) with offset`.
Columns: `envelope_id`, `routing_order` (offset + 1), `signer_email`,
`signer_status`, `signer_role`, and `signer_sent_timestamp`.

`signer_sent_timestamp` takes the same position of `signer_sent_timestamps` when
that array is as long as `signer_emails`. That covers single-signer forms, whose
1 timestamp is that signer's sent time. Otherwise it is null: most 2-signer rows
hold 1 bare timestamp for the whole envelope, and the envelope's own
`sent_timestamp` already carries it.

`signer_status` and `signer_role` take the same position with `safe_offset`, so
a shorter array leaves the value null. Status and email arrays have the same
length on every row today. A role that contains a comma shifts the roles after
it, as #6586 already documents.

An envelope with no recipients produces no rows.

Tests: `unique_combination_of_columns` on (`envelope_id`, `routing_order`) at
`error`. #6586's `staff_role` `accepted_values` warn test moves here as a test
on `signer_role`, scoped
`where: routing_order = 1 and not is_voided_or_declined` (the flag is carried
through for this scope, or the test reads it by join; the builder picks). Its
description is unchanged.

### 3. `int_people__signature_requests` (domain, envelope)

Passes through the envelope columns of the `stg_`. It exists because marts read
only domain `int_` models (A1).

### 4. `int_people__signature_request_signers` (domain, envelope × signer)

Reads the source `int_` and matches `signer_email` to `int_people__staff_roster`
on `mail`, giving `employee_number`, as #6586 does for both signers.

Adds `is_awaiting_signature`: true on the signer with the lowest `routing_order`
whose `signer_status` is not `completed`, when the envelope is neither completed
nor voided/declined. This replaces `pending_with`; it needs the envelope's 2
flags, read by joining the envelope `int_`.

Also carries `sent_date` from the envelope, for the fact's as-of join.

### 5. `fct_signature_requests` (envelope)

- `signature_request_key`: `generate_surrogate_key(["envelope_id"])`, PK.
- `sent_date_key` (FK to `dim_dates`), `sent_timestamp`.
- `form_title`, `envelope_status`, `is_completed`, `is_voided_or_declined`.

`sender_email` stays in the `stg_` and `int_` and off the fact until a consumer
reads it.

### 6. `fct_signature_request_signers` (envelope × signer)

- `signature_request_signer_key`:
  `generate_surrogate_key(["envelope_id", "routing_order"])`, PK.
- `signature_request_key`: same hash input as the parent (`envelope_id`), FK to
  `fct_signature_requests` (parent-fact inheritance).
- `staff_work_history_key`: FK to `dim_staff_work_history`, the signer's primary
  work-history row whose window covers the request's `sent_date`, with #6586's
  `between` join and `is_primary_position`. Null when the signer matches no
  roster email or has no primary row that day.
- `routing_order`, `signer_role`, `signer_email`, `signer_status`,
  `signer_sent_timestamp`, `is_awaiting_signature`.

No `sent_date_key` here: the date comes through the parent.

Both facts are views, the marts default. FKs are declared under
`config.meta.foreign_key`, the form every mart property file uses today (the
reference generator reads it).

### 7. `rpt_tableau__grants_timesheets`

Same 30 output columns, names, and types as #6586. It reads only marts:

- `fct_signature_requests` as `f`, unfiltered, as #6586 reads its fact. 1 form
  in the feed today came from a different sender, so a sender filter would drop
  it from the workbook. A second feed into these facts is the moment to add one.
- `fct_signature_request_signers` twice: `routing_order = 1` (staff) and
  `routing_order = 2` (approver), each in its join's `on` (S11).
- Each signer joins `dim_staff_work_history` → `dim_staff`. The staff signer's
  work-history row also supplies location, manager, job, and the job-function
  fallback, exactly as #6586 computes them.
- `grants_timesheet_form_key` is `f.signature_request_key`.
- `pending_with`: `'staff'` when the staff row is awaiting, `'approver'` when
  the approver row is, else null.

The approver now reaches `dim_staff` through its own as-of work-history row, not
a direct staff key.

### Known differences from #6586's rpt

`pending_with` changes meaning in 3 edge cases, all 0 or near 0 today. Each
shows null here where #6586 showed a value:

- An envelope with no recipients (#6586: `'staff'`). It has no signer rows.
- A single-signer form whose signer completed while the envelope is still open
  (#6586: `'approver'`, though there is no approver).
- A 2-signer form where both signers completed but `envelope_status` still says
  `sent` (#6586: `'approver'`). No one is left to sign; the Zap has not yet
  written the completion.
- An approver who matches a roster email but has no primary work-history row on
  the sent date had a name in #6586 and shows the email fallback here. Count it
  in verification; if it is above 0, bring it back to the data model owner
  before merging.

## Verification

- Unit tests, rewritten from #6586's 4 (staging parse, int `pending_with`, fact
  as-of, rpt joins) onto the new models: staging arrays and dedup; signer unnest
  (positions, timestamp-count mismatch, no recipients); `is_awaiting_signature`;
  signer fact as-of pick (window boundaries, non-primary row, unmatched); rpt
  pivot (single-signer form, unmatched staff, job-function fallback).
- `error` `unique` on both fact PKs and the rpt's id.
- A `--defer --favor-state` dev build of the chain over prod data, then an
  `except distinct` in both directions between this branch's rpt and #6586's rpt
  built the same way. Expected: 0 rows each way, apart from _Known differences_.
  Report the count for each known difference; any above 0 goes back to the data
  model owner before the PR is opened for review.
- `check_dbt_standard.py` (layer check) and `trunk check` on touched files.

## Left to the builder

- Exact column descriptions, reusing #6586's wording.
- Whether `is_voided_or_declined` reaches the source `int_` as a column or by
  join for the `signer_role` test scope.
- Unit-test fixture contents.
