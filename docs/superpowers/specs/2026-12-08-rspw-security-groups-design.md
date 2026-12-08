# Reset Student PW through per-school security groups

Refs #6651.

## Goal

Staff get the Reset Student PW admin role for their home school through a
per-school security group. Dagster keeps each group's members in step with the
staff roster. Dagster never reads or assigns admin roles.

## Background

On December 8, 2026, the Dagster service account lost Super Admin. Its 2 custom
roles cannot read or assign admin roles. `role_assignments_create` is stopped in
prod, and Technology gives the role by hand until this ships.

The Courage Academy pilot proved the design:

- `rspw-courage` holds Reset Student PW, scoped to
  `/Students/Miami/Courage Academy`. The Dagster service account is a Manager.
- Acting only as the service account, a test added a member through
  `batch_insert_members`. It then removed the member with Cloud Identity
  `memberships.delete`. Google allowed both.
- Cloud Identity and Directory use the same group ID.

## Design

### 1. Groups (one-time setup, run by Charlie)

One security group per student org unit that has staff on the roster: 24 groups,
Courage included. Each group has:

- the address `rspw-<slug>@apps.teamschools.org`
- Reset Student PW, scoped to the school's student org unit
- the Dagster service account as a Manager

The setup script from the pilot moves to `scripts/` and reads its list of groups
from `rpt_google_directory__admin_import`. The script and the sync then use the
same group addresses. It runs as Charlie, through a Desktop OAuth client. It is
idempotent, and it does a dry run unless given `--apply`.

### 2. The slug

The model derives the slug from the last segment of the student org unit path:
lowercase, with each run of other characters replaced by `-`. For example,
`/Students/Miami/Courage Academy` becomes `courage-academy`, and
`/Students/TEAM/BOLD` becomes `bold`.

A derived slug needs no new sheet column, and nobody has to maintain it. The
pilot group `rspw-courage` must be renamed to `rspw-courage-academy` to match. A
rename keeps the group ID, so the role assignment stays.

### 3. The model

`rpt_google_directory__admin_import` becomes the desired membership: 1 row per
staff member and group.

- Columns: `group_key` and `email`. The model drops `roleId`, `orgUnitId`,
  `scopeType` and `assignedTo`.
- It keeps today's filter: active staff with a work account whose home location
  maps to a student org unit.
- It drops the joins to `stg_google_directory__roles`,
  `stg_google_directory__orgunits` and `stg_google_directory__role_assignments`.
  That removes 2 A1 rows (#5811) from `standard-baseline.tsv`.
- Uniqueness test: `group_key`, `email`.

The model holds every member, not only the missing ones. The Dagster asset works
out the difference from the groups' current members.

### 4. The sync asset

A new asset, `google_directory_rspw_members_sync`, replaces
`google_directory_role_assignments_create` and runs on its schedule.

1. Read the model.
2. For each `rspw-*` group in the model, list its current members through Cloud
   Identity.
3. Add the missing members with `batch_insert_members`.
4. Remove members who are not in the model, using a new `batch_delete_members`
   method. The method calls Cloud Identity `memberships.delete` through
   `_execute_batch_with_retry(service=self._identity)`.

Safety rules:

- The sync never removes the Dagster service account, or any member with the
  `OWNER` or `MANAGER` role. If it did, Dagster would lose its own access.
- If a group's desired member list is empty, the sync skips removals for that
  group. An empty list more likely means an upstream failure than a closed
  school.
- If one run would remove more than 25% of a group's current members, the asset
  fails before it removes anything. A person reviews that run.
- The asset check `zero_api_errors` stays.

People added to a group by hand are removed on the next run. Technology's manual
grants since December 8 are direct role assignments, not group memberships, so
the sync does not touch them.

### 5. Retire

- Remove `google_directory_role_assignments_create`, its job and its schedule.
- Remove the `roles` and `role_assignments` assets. Disable
  `stg_google_directory__roles` and `stg_google_directory__role_assignments`
  (`enabled: false`; no deletes).
- Remove `batch_insert_role_assignments`, `_batch_by_distinct_org_unit`,
  `list_roles` and `list_role_assignments` from the resource, along with their
  unit tests. Check `ops.py` (legacy) first.
- Update `src/teamster/libraries/google/CLAUDE.md`.

## Out of scope

- Staff whose home location has no student org unit (287 people, most at central
  office). Technology confirms whether anyone among them needs the role.
- The 4 org units with no staff on the roster get no group until someone is
  assigned there.

## Testing

- dbt: build the model and its uniqueness test. Compare its row count with
  today's active roster count per org unit.
- Python: unit tests for `batch_delete_members` and the sync's add and remove
  sets: an empty list, the service account, a Manager, and the 25% limit. The
  tests use the mocked batch helper in
  `tests/resources/test_resource_google_directory.py`.
- Live: dry-run the setup script for all 24 groups before `--apply`. Run the
  sync in a branch deployment against `rspw-courage-academy` first.

## Rollout

1. Merge the model, the sync and the setup script, with the sync's schedule
   stopped.
2. Charlie renames the pilot group and runs the setup script for the other 23
   schools.
3. Start the sync's schedule. Check the first run's adds and removes.
4. Technology removes the direct role assignments it made by hand.
