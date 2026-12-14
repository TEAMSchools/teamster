# Grants timesheet forms mart

PR: [#6586](https://github.com/TEAMSchools/teamster/pull/6586) (this work folds
into it). Parent design:
`docs/superpowers/specs/2026-12-03-docusign-status-feed-design.md`.

## Why

`rpt_tableau__grants_timesheets` reads the domain int
`int_people__grants_timesheet_forms`, because no mart covers DocuSign forms.
Rule A2 says an `rpt_` reads a mart when one covers the entity. This design adds
that mart, so the workbook, and any later consumer, reads 1 shared definition of
a grants timesheet form.

The user also decided that each form shows the staff member's work context **as
of the day the form was sent**, not as of today. A form sent while someone
worked at school X stays with school X after they transfer.

## Goals

- A fact at 1 row per DocuSign form, with the form's own values and keys to the
  staff and approver.
- The fact pins the staff member's work context on the send date by key, so no
  consumer repeats the date-range logic.
- `rpt_tableau__grants_timesheets` reads only marts and keeps the columns the
  workbook's row-level security uses.

## Non-goals

- Changing who counts as pending, or how the sheet is parsed. The staging model
  and `pending_with` rule from the parent design stand.
- A Cube view over the fact.
- Converting any mart to a table.

## Anti-goals

- A form disappearing from the workbook because its signer matched no roster row
  or had no assignment on the send date. Every form in staging stays in the fact
  and the rpt.
- Two FK routes from the fact to `dim_staff` for the same role (a diamond path).

## Constraints

- Marts rules in `.claude/rules/dbt-marts.md`: natural grain, R1-R10, no diamond
  paths, PK and FK shapes. Mart operations in
  `src/dbt/kipptaf/models/marts/CLAUDE.md`.
- Identity resolves in the domain int (A7); the fact hashes `staff_key` only
  through the `staff_key()` macro.
- Domain ints cannot read marts, so the as-of join to `dim_staff_work_history`
  happens in the fact.
- The user is not the data-model owner. The PR lists the owner choices below
  under "Owner decisions" and keeps the `needs-model-owner` label.

## What the data shows (2026-12-04)

- 811 of 870 forms match a roster row on `mail`. The same 811 match
  `dim_staff.work_email`.
- `staff_key()` over the roster's `employee_number` reproduces
  `dim_staff.staff_key` for all 4,035 roster rows with a mail.
- `dim_staff.work_email` matches 2 staff keys for 1 address, so identity
  resolves through the roster's `mail` (unique) and `employee_number`, not
  through `dim_staff.work_email`.
- All 811 matched forms find exactly 1 `dim_staff_work_history` row with
  `is_primary_position` whose window covers the send date (inclusive on both
  ends). None finds 0 or 2.
- `dim_staff_work_history` has no job function. `dim_work_assignment_jobs`
  carries `job_function_description`.
- 39 of the 42 `int_people__location_crosswalk.location_clean_name` values
  appear in `dim_locations.name`. Missing: KIPP Pathways at 18th Ave, KIPP
  Pathways at Bragaw, KIPP Whittier Elementary. `dim_locations` excludes them on
  purpose. No matched form today has a send-date location outside
  `dim_locations`.
- `dim_staff.work_email`, lowercased, equals the roster's AD `mail` for all
  4,035 roster rows with a mail, joined on `employee_number`. So `work_email`
  can stand in for `mail`, `reports_to_mail`, and `approver_mail`.
- Matching against `int_people__staff_roster_history` instead of the current
  roster matches 0 of the 59 unmatched forms. Identity stays on the current
  roster.
- `dim_staff_work_history` windows are closed and never share a date: the next
  window starts the day after the previous one ends. `between` on the send date
  is correct.

## Approaches

- **A. Narrow fact, date logic in the rpt.** The fact holds form values plus
  `staff_key` and `approver_staff_key`; the rpt joins `dim_staff_work_history`
  on the send date. Small fact, but the as-of rule lives in a Tableau model and
  every new consumer copies it.
- **B. The fact pins the date by key (chosen).** The fact finds the work-history
  row valid on the send date and stores its key. The rpt joins on keys only. The
  as-of rule has 1 home and 1 unit test.

The user picked B.

## Design

### `int_people__grants_timesheet_forms` (domain int, changed)

Becomes identity resolution plus the form's own logic. Grain stays 1 row per
envelope.

- Keeps every staging column and `pending_with`.
- Adds `staff_employee_number` and `approver_employee_number`: the roster's
  `employee_number` where staging's cleaned email equals roster `mail`; null
  otherwise.
- Adds `sent_date`: `sent_timestamp` in `{{ var("local_timezone") }}`.
- Drops the roster attribute columns, the location-crosswalk join, and the
  display-name columns. The rpt rebuilds those from marts.

### `dim_staff_work_history` (mart, additive)

Adds `job_function`, from `dim_work_assignment_jobs.job_function_description` on
the job row already joined. The grain does not change, because each intersection
window already carries 1 job row.

### `fct_grants_timesheet_forms` (new fact, view)

1 row per DocuSign envelope. Lives in `models/marts/facts/`.

| Column                      | Type      | Notes                                                                                                                                                                                           |
| --------------------------- | --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `grants_timesheet_form_key` | string    | PK. `generate_surrogate_key(["envelope_id"])`; no key macro exists.                                                                                                                             |
| `staff_work_history_key`    | string    | FK `dim_staff_work_history`. The staff member's primary work-history row whose window covers `sent_date`. Null when the staff signer matched no roster row, or had no primary row on that date. |
| `approver_staff_key`        | string    | FK `dim_staff`. `staff_key(approver_employee_number, nullable=true)`.                                                                                                                           |
| `sent_date_key`             | date      | FK `dim_dates`.                                                                                                                                                                                 |
| `sent_timestamp`            | timestamp |                                                                                                                                                                                                 |
| `form_title`                | string    |                                                                                                                                                                                                 |
| `envelope_status`           | string    |                                                                                                                                                                                                 |
| `staff_signer_status`       | string    |                                                                                                                                                                                                 |
| `approver_signer_status`    | string    |                                                                                                                                                                                                 |
| `is_completed`              | bool      |                                                                                                                                                                                                 |
| `is_voided_or_declined`     | bool      |                                                                                                                                                                                                 |
| `pending_with`              | string    | `staff`, `approver`, or null.                                                                                                                                                                   |
| `staff_signer_email`        | string    | The address DocuSign sent the form to, cleaned. A value of the form, kept because an unmatched signer has no FK to reach a name. PII.                                                           |
| `approver_signer_email`     | string    | Same, for the approver. PII.                                                                                                                                                                    |

The staff member reaches `dim_staff` only through `staff_work_history_key`.
There is no `staff_key` on the fact, because that would be a second route to
`dim_staff` for the same role. `envelope_id` is not exposed (R9: natural key
beside its surrogate).

The as-of join: `dim_staff_work_history` on
`staff_key = staff_key(staff_employee_number)`, `is_primary_position`, and
`sent_date` between `effective_start_date` and `effective_end_date`. Left join,
so unmatched forms stay.

A staff member with 2 overlapping primary assignments (the known ADP defect in
#4431) would match 2 history rows and duplicate the form. No form hits this
today. The design lets the error-level `unique` test on the PK catch it, rather
than picking a row inside a mart (A5). Call made in the design; the source fix
is tracked on #4431.

FKs are declared as column-level `foreign_key` constraints with
`warn_unsupported: false` (view mart). Tests: `unique` on the PK at error, and a
unit test on the as-of pick.

### `rpt_tableau__grants_timesheets` (changed)

Reads only marts. Grain stays 1 row per form; row id becomes
`grants_timesheet_form_key` (unique and not_null at error), replacing
`envelope_id`.

| rpt column                      | Source                                                                    |
| ------------------------------- | ------------------------------------------------------------------------- |
| form columns                    | the fact                                                                  |
| `is_staff_matched`              | `staff_work_history_key is not null`                                      |
| `staff_full_name`               | `dim_staff.full_name` through the history row                             |
| `staff_display_name`            | `coalesce(staff_full_name, staff_signer_email)`                           |
| `mail`                          | `dim_staff.work_email` through the history row                            |
| `sam_account_name`              | `dim_staff.active_directory_username` through the history row             |
| `home_business_unit_name`       | `dim_staff_work_history.business_unit_name`                               |
| `home_department_name`          | `dim_staff_work_history.department_name`                                  |
| `job_title`                     | `dim_staff_work_history.position_title`                                   |
| `job_function`                  | `dim_staff_work_history.job_function`                                     |
| `location_clean_name`           | `dim_locations.name` via `work_location_key`                              |
| `campus_name`                   | `dim_locations.campus`                                                    |
| `reports_to_mail`               | manager's `dim_staff.work_email` via `manager_staff_key`                  |
| `reports_to_sam_account_name`   | manager's `dim_staff.active_directory_username`                           |
| `approver_full_name`            | approver's `dim_staff.full_name`                                          |
| `approver_display_name`         | `coalesce(approver_full_name, approver_signer_email)`                     |
| `approver_mail`                 | approver's `dim_staff.work_email`                                         |
| `approver_sam_account_name`     | approver's `dim_staff.active_directory_username`                          |
| `staff_email`, `approver_email` | renamed from the fact's `*_signer_email`, so the workbook keeps its names |

The workbook's row-level security reads 4 gates: `mail` (identity),
`home_business_unit_name` (entity), `location_clean_name` (location), and
`job_function` (role). Staff whose send-date location is one `dim_locations`
excludes (Pathways, Whittier) get a null `location_clean_name`. School-level
viewers will not see those forms; entity-level viewers still will. That matches
how the marts treat those locations, and no form hits it today. Call made in the
design.

The manager in `reports_to_*` is the manager on the send date, from the same
history row as location and entity (owner's decision). A form follows the staff
member's school, entity, and manager as they stood when it was sent.

Leaders keep their access. DSOs, school leaders, MDSOs, and the other
group-based tiers match on the viewer's Tableau group membership against the
form's `location_clean_name`, `campus_name`, and `home_business_unit_name`. The
group side is the viewer's current group, so a DSO who changes schools sees the
new school's forms. The form side is the send date, so a staff member's form
stays with the school they were at when it was sent. `dim_locations.campus`
equals the crosswalk's `campus_name` for every location except KIPP Pathways at
18th Ave, which `dim_locations` excludes, so the campus-DSO branches keep
matching.

`user_principal_name` has no mart source and no gate reads it. It is dropped.

The `home_business_unit_name` accepted_values test stays at error.

### Other files

- `models/exposures/cube.yml`: add the fact to `cube_semantic_layer.depends_on`
  (every mart must appear there).
- Properties YAML for the fact, with descriptions that say what each value means
  and nothing about lineage.

## Validation the builder runs

- Fact: 870 rows, unique PK, `staff_work_history_key` populated on 811.
- rpt: 870 rows; pending count matches the current dev build (0).
- Compare the rpt's `location_clean_name`, `home_business_unit_name`, and
  `job_function` against the current int-based dev build. List every difference.
  Expected differences: forms whose staff transferred after the send date, and
  the 3 location names missing from `dim_locations`.
- `mail`, `reports_to_mail`, and `approver_mail` equal the old roster values on
  every form where both builds have a value. List any difference.
- No location value in the new rpt falls outside the workbook's location list.
- `campus_name` equals the old build's value on every form whose location is
  unchanged.

## Owner decisions (for `@TEAMSchools/data-model`)

- The fact's grain (1 row per envelope) and name.
- Pinning work context with `staff_work_history_key` instead of `staff_key`.
- Keeping `staff_signer_email` and `approver_signer_email` on the fact.
- Adding `job_function` to `dim_staff_work_history`.

## Left to the builder

- Unit-test fixtures and their names.
- Column order and descriptions, within the rules.
- Inclusive vs half-open window bounds, after the boundary check above.
