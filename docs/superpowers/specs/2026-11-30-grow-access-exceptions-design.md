# Grow access exceptions from Cube access scope: design

Issue: [#6515](https://github.com/TEAMSchools/teamster/issues/6515)

## Intent

The nightly Grow user sync overwrites every role change made by hand in Grow.
The data team sometimes approves AP-level Grow access for a staff member whose
ADP job does not give it, most often someone filling in for an AP at their own
school. Those grants should survive the sync and expire on their own.

## Goals

- A staff member whose Cube observations scope covers all teaching staff gets
  the Grow `School Assistant Admin` role at their home school, and the sync
  keeps it.
- The data team grants an exception with 1 row on the Cube access individual
  exceptions sheet. The row's `expiry_date` or `status` ends the grant at the
  next sync.

## Non-goals

- Grow access at a school other than the person's home school. That is a
  separate conversation about exceptions.
- The observee side: making someone observable whose ADP title is not a teacher
  title (for example, Substitute Teacher). That is a title-mapping fix.
- Removing a role that ADP gives. A scope only adds School Assistant Admin.
- Paterson staff, whom the extract already excludes.

## Decisions

- **Source.** `rpt_schoolmint_grow__users` reads the effective
  `staff_observations_scope` from `dim_staff_cube_access`, joined on
  `google_email`. No new column and no new model.
- **Mapping.** `staff_observations_scope = 'teaching_staff'` makes
  `is_school_assistant_admin` true, in addition to the existing ADP tier rule.
  Every other value leaves the Grow role as ADP computes it.
- **Documentation wording.** Describe the rule as: a person gets School
  Assistant Admin when their Cube observations scope includes all teaching staff
  (`teaching_staff`). Use that wording in the `rpt_schoolmint_grow__users` YAML
  description and in the `staff_observations_scope` descriptions on the
  exceptions sheet staging model and `dim_staff_cube_access`.
- **The role sheet drives Grow too.** The Cube role sheet, not only exception
  rows, now decides Grow AP access. The user accepted this: it gives 1
  definition of who observes teachers.
- **An exception row for an AP fill-in** sets location `none` and
  `staff_observations_scope = teaching_staff`. Location `none` keeps the row
  from widening the person's Cube remit.

## Approaches

- **Read the mart's effective scope (picked).** The smallest change. On
  2026-11-30, 107 staff had `teaching_staff`: 97 were already School Admin or
  School Assistant Admin in the extract and 10 were not in it, so the mapping
  changes no current Grow role.
- **Add an exception-only column to `dim_staff_cube_access`.** Isolates Grow
  from role-sheet edits, but adds a column for a distinction the user does not
  want.
- **Move the live exception rows into a shared domain `int_`.** Rewrites the CTE
  that Cube row-level security reads, and has an `rpt_` read an `int_` beside a
  mart that covers the same staff (A2).
- **Map `all_in_scope` too (rejected).** It would make 15 regional office staff
  with no Grow role School Assistant Admin at their office location.

## How the grant reaches Grow

`is_school_assistant_admin` already feeds `role_names`, `role_ids`, and the
`observers` half of `group_type`. `grow_user_sync` reads `role_names` to build
each school's `assistantAdmins` and the Teachers fallback observers. So setting
the boolean is the whole change on the Python side: no edit to `assets.py`.

`dim_staff_cube_access` is a view, and its live-row check reads today's date
when queried, so an expired row drops out on the next sync.

## Left to the builder

- The join: `staff.google_email` to `dim_staff_cube_access.google_email`. Check
  case on both sides; the sheet lower-cases its key.
- A unit test on `rpt_schoolmint_grow__users` covering: `teaching_staff` on a
  non-AP grants School Assistant Admin; `all_in_scope` and `reporting_chain` do
  not; a person already an AP by tier is unchanged.
- Whether `dim_staff_cube_access` stays the only new parent of the extract, so
  layer check A1 and A2 pass.

## Revision 2026-11-30: join on `staff_key`

The final review changed the join from `google_email` to `staff_key`, the mart's
primary key, built in the extract with the `staff_key` macro. Two staff rows
sharing an email would otherwise duplicate a Grow user. The join also moved into
the `people` CTE so the mart view is read once.

## Revision 2026-11-30: School Leaders and teachers excluded

After the final review, the user ruled that a `teaching_staff` scope does not
grant School Assistant Admin to a School Leader, who keeps School Admin only, or
to a teacher, whose coaching access comes only from their ADP reports. The full
rule lives in the `rpt_schoolmint_grow__users` description; the mart and sheet
descriptions point to it.
