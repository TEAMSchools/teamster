---
name: table-minimization
description:
  "Use when deciding whether a dbt model in this repo stays a table or becomes a
  view, when asked to cut the number of tables in kipptaf_marts or an
  intermediate dataset, when a table-vs-view cost number is about to be
  reported, or when working a sub-issue of the table-minimization tracker
  (#6827)."
---

# table-minimization

The goal is as few wide, frequently rebuilt tables as possible. A table-or-view
call comes last: first restructure the model and its upstreams as far as they
go, then measure. Until then, every table-vs-view number is provisional; report
it as provisional and name the restructuring still undone.

Background this skill does not repeat:

- Why reads count, the tables that stay, and FK rules on table marts:
  _Table-materialized marts_ in `src/dbt/kipptaf/models/marts/CLAUDE.md`.
- How a table becomes a view in prod: _Table→view materialization conversion
  needs a drop_ in `.claude/rules/dbt-models.md`.
- Union views that stay tables because they host a `relationships` test:
  _kipptaf-level `stg_*` union views_ in `src/dbt/kipptaf/CLAUDE.md`.

## 1. Map the upstream and restructure

List every view between the model and its leaf tables, with how many times each
is referenced. BigQuery expands a view at every reference, so one wide view read
2 or 3 times sets the cost.

The usual fix is one domain `int_` table that holds the shared logic, with thin
mart views over it. PR #6895 is the worked example: two assessment dims that
each built the same union became views over
`int_assessments__administrations_union`. The total table count can stay the
same or rise. Narrow, normalized upstream tables that rebuild less often beat 1
wide table that rebuilds often, so moving a table one layer up counts as a win
when the new tables are narrower or rebuild less often. If neither is true, it
does not count.

## 2. Build in isolation

Work in a worktree. Each agent building dbt gets its own dev schema: prefix
every dbt command with `GITHUB_USER=<suffix>` (for example `cbini6829`), so
builds land in `zz_<suffix>_*`. Dev-build rules and `--defer` traps: the
`dbt-local-dev` skill.

## 3. Measure

Run all five. A conversion that skips one is not measured.

Settle the cost unit first. Check `reservation_id` on the jobs below: with no
reservation, billing is on-demand and bytes set the cost, so compare
`total_bytes_billed`. Under a reservation, slots set the cost; a dry run cannot
measure slots, so run the view once in dev and read `total_slot_ms`. Use one
unit on both sides of the comparison.

1. Equality. `except distinct` both ways on every prod column, dev view vs prod
   table. Passes with 0 rows each way, or every difference explained
   (late-loaded rows).
2. Planning headroom. Compile the heaviest current Cube queries that read the
   model with `compile_sql` from `tests/cube/test_cube_dry_run.py`. Dry-run each
   against prod, then with the dev view swapped in. Add references to prod
   `kipptaf_marts.dim_student_enrollments`, one scalar subquery
   `(select count(*) from ...)` per unit, until BigQuery says "query is too
   complex". Units = references that still plan; `-1` = fails alone. Use the
   same form on both runs. Also run that pytest with
   `--cube-marts-dataset zz_<suffix>_kipptaf_marts --cube-marts-tables <models>`.
   Passes when no query drops to `-1` and no exposure (a Tableau extract, for
   example) fails planning.
3. Build cost saved. 30 days of `region-us.INFORMATION_SCHEMA.JOBS_BY_PROJECT`,
   prod CTAS jobs filtered on `destination_table`. Do not filter on
   `user_email`: prod builds run as the Dagster agent, not your identity.
4. Read cost added. Reads = 30-day jobs whose `referenced_tables` include the
   model, minus its own CTAS and minus `cache_hit = true` jobs. The upper bound
   per read is the dry-run cost of `select *` on the dev view alone; a narrow
   read still makes the view scan its joins. Multiply. Passes when read cost
   added < build cost saved. If the upper bound fails, tighten it before
   reporting "keep it a table": dry-run each frequent read query (from
   `JOBS_BY_PROJECT.query`) against the dev view and subtract that job's
   recorded `total_bytes_billed`.
5. Cube pre-aggregations. If a pre-aggregation reads the model, each partition
   build is a read. If the view is too slow for Cube, prefer adding or widening
   a rollup over keeping a table, but only where a rollup can serve the queries:
   not student-level lists, not a `count_distinct` re-aggregated to another
   grain, not hundreds of distinct query shapes. Rules:
   `.claude/rules/cube-authoring.md`.

## 4. Check grants

A view that Cube or Tableau reaches must be authorized on every dataset it
reads. Parse a prod manifest into scratch, so the default `target/manifest.json`
is not overwritten:
`uv run dbt parse --project-dir src/dbt/kipptaf --target prod --target-path <scratch>`.
Then run
`uv run scripts/check_view_authorizations.py --project-dir src/dbt/kipptaf --manifest <scratch>/manifest.json`.
Add any missing dataset to the `+grant_access_to` list it suggests
(`--suggest`), and include the upstream that gains the grant in the deploy run
below.

## 5. Ship

Open the PR per the root CLAUDE.md. Put the measurements from step 3 in the "For
Claude" section, and the deploy step in Reviewer Notes.

After the deploy lands, convert with one prod Dagster run of exactly the
converted models (plus any upstream from step 4), tagged
`teamster/dbt_full_refresh: true`. Never run the full refresh from a Codespace
(`.claude/rules/dbt-models.md` says why). Done when prod
`INFORMATION_SCHEMA.TABLES` shows each model as `VIEW`.

## Common mistakes

- Reporting "keep it a table" from build cost alone, or before step 1.
- Measuring reads against your own identity's jobs instead of all jobs.
- Comparing a dev table to a prod table: the dev build must be a view.
- Two agents sharing one dev schema, so one overwrites the other's relation
  mid-measurement.
