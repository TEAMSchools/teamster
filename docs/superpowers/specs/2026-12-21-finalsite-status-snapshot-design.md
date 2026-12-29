# Finalsite status report history (snapshot) design

Issue: [#6964](https://github.com/TEAMSchools/teamster/issues/6964). This spec
covers part 1 of that issue only: saving the data. The dashboard change and the
withdrawals-after-rollover rule are separate work.

## Intent

Finalsite rolls New Jersey student records to 2027-28 on Sunday, January
10, 2027. A rolled record stays 1 row in the `2026_27` status report file, its
year label flips to 2027, and its 2026-27 status dates are overwritten when the
student is enrolled for 2027-28. The nightly file overwrites the previous one,
and the Contacts API holds 1 year per record, so nothing we load today keeps the
final 2026-27 status.

Save every version of every status report row, starting as early as possible, so
any later rule for "final 2026-27 status" can be built from saved history and
changed without losing data.

## Goals

- Every change to a status report row is kept, with the time we first saw it.
- Running in production by Monday, January 4, 2027, so there is a working week
  to prove it before the rollover.
- Proof that the save works comes from outside the save itself.

## Non-goals

- No change to FRESH or any `rpt_tableau__fresh_*` model.
- No rule yet for which saved version is a student's final 2026-27 status.
- No fix for 2026-27 withdrawals filed under 2027-28 after the rollover.

## Anti-goals

- A save that stores a derived status and not the raw row. A wrong rule would
  then lose data with no way back.
- A save that pauses or blocks the nightly load. SRE is using the 2027-28
  numbers now.

## Constraints

- The rollover date is fixed. The request to hold rollovers was declined.
- Records already roll one at a time. Rows in the `2026_27` file labeled 2027
  with an Enrolled date before October 1, 2026 went from 22 to 27 in the week
  before December 21. Each day without the save can lose a few records.
- Records on the Finalsite exclusion sheet are filtered out before the saved
  table, so they are not saved.
- Anything overwritten before the first production run is gone.
- A dbt test runs only when its model runs. No test on the snapshot can report
  that the snapshot never ran.
- Never `--full-refresh` the snapshot. Changing its meta-column config later
  needs manual DDL (`.claude/rules/dbt-models.md`).

## Approaches

1. **dbt snapshot of kipptaf `stg_finalsite__status_report` (picked).** Same
   pattern as `snapshots/powerschool.yml` and `snapshots/students.yml`. One YAML
   file, one reviewer, no pipeline change. Keeps the raw wide row, so every
   later rule reads from evidence.
2. Keep every daily file by making the SFTP asset date-partitioned. Rejected: a
   Dagster change in 4 code locations, too slow to review before the rollover.
3. A custom dated append table or a freeze-only incremental model. Rejected: no
   precedent in the repo, and a freeze-only table loses data without a trace
   when its rule is wrong.
4. BigQuery time travel alone. Rejected as the main save: it reaches back about
   7 days. It is used for the backstop copies below.

## Design

New file `src/dbt/kipptaf/snapshots/finalsite.yml` with 1 snapshot,
`snapshot_finalsite__status_report`:

- `relation: ref("stg_finalsite__status_report")` (the kipptaf table).
- `schema: finalsite`, `strategy: check`.
- `unique_key`: `_dbt_source_relation`, `finalsite_enrollment_id`,
  `_dagster_partition_key`. No row has a null in any of the 3, and the key is
  unique across the table.
- `check_cols: all`. The table has no float columns and no load-time columns, so
  a new version opens only when Finalsite changes a value.
- `hard_deletes: invalidate`. A row that leaves the file keeps its history and
  its last version is closed. This keeps "open versions" equal to "rows in the
  live table", which the match test below relies on. It must be set at creation.
- `dbt_valid_to_current: "'9999-12-31'"`, matching the other snapshots.
- No `cron_schedule`. The snapshot keeps the default automation and runs each
  time the staging table rebuilds, which is after every Finalsite upload. A
  nightly cron would miss a change made on the day a record rolls.
- Dagster group and asset key follow the other kipptaf snapshots
  (`[kipptaf, finalsite, snapshot_finalsite__status_report]`).

Tests on the snapshot, both at `error`:

- One open version per key (`dbt_utils.unique_combination_of_columns` scoped to
  `dbt_valid_to = '9999-12-31'`).
- Open versions match the live staging table row for row, across every source
  column. This catches a save that ran but stored the wrong thing, including an
  overwritten date that no count would show.

## Proof and checks

These run outside the snapshot, because a snapshot that never ran cannot fail
its own tests.

- **Baseline, logged in the findings doc:** row count, rows by file year and
  year label, the count of rolled-looking rows, and a value fingerprint per
  region and file year. Refreshed Friday, January 8.
- **Drill, January 5 and 6:** SRE changes the Finalsite test record (not a real
  student) on January 5. On January 6, confirm the snapshot closed the old
  version with its old values and opened a new one, and rebuild the January 5
  state from saved history with an as-of query.
- **Dated checks, each logged in the findings doc:** January 8 and 9 (a save
  landed after that night's upload), January 11 (the January 8 and 9 states
  rebuild from history and match the logged baseline).

## Backstop copies

Frozen copies of the staging table in BigQuery, run by a person in their own
terminal: 2 on December 21 (the oldest state time travel can reach, and the
current state) and 1 on Saturday, January 9. They do not depend on this pull
request. The dataset and table names are the data team's call.

## Left to the builder

- The exact form of the row-for-row match test (`dbt_utils.equality` with the
  snapshot's `dbt_` columns excluded, or a singular test if the generic cannot
  be scoped to open versions).
- `config.meta.contains_pii` tags on the snapshot. Default: direct identifiers
  and student-level content, per `.claude/rules/ferpa-pii.md`.
- Confirming `hard_deletes: invalidate` is honored by the dbt version in use.
- A one-time look at how many rows get a new version on the second production
  run. A number near the full row count means a column changes every night and
  must come out of `check_cols`.

## Parked for the dashboard fix

- A read model over the snapshot that picks each record's last version still
  labeled 2026-27, with a column naming which rule produced each status.
- An overlay for spring withdrawals filed under 2027-28.
- PowerSchool and Focus entry and exit dates as an outside comparison, and as
  the fallback for records that rolled before the first save.
