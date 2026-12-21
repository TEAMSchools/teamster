# Finalsite Status Report Snapshot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Keep every version of every Finalsite status report row, starting
before the January 10, 2027 rollover.

**Architecture:** One dbt snapshot in kipptaf over the existing
`stg_finalsite__status_report` table, using the `check` strategy across all
columns. It keeps the default automation, so it runs after every staging
rebuild. Two `error` tests prove each run: one open version per key, and open
versions equal to the live table row for row.

**Tech Stack:** dbt v2 snapshots (YAML-configured), `dbt_utils`, BigQuery,
Dagster via `dagster-dbt`.

**Spec:**
`docs/superpowers/specs/2026-12-21-finalsite-status-snapshot-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-finalsite-status-snapshot`.
  Run every command from it. Use `git -C <worktree>` or a cwd inside it.
- Always `uv run`. Run `uv run dbt deps --project-dir src/dbt/kipptaf` once, in
  its own Bash call, before any other dbt command.
- Local builds use `--target dev --defer --favor-state` with
  `--state /workspaces/teamster/src/dbt/kipptaf/target/prod` (absolute).
- Never `--full-refresh` the snapshot. Never run it with `--target prod` or
  `--target staging`.
- Snapshot name: `snapshot_finalsite__status_report`. Key:
  `_dbt_source_relation`, `finalsite_enrollment_id`, `_dagster_partition_key`.
  Open version marker: `dbt_valid_to = '9999-12-31'`.
- No student-level values in commits, the pull request, or issue comments.
  Counts are fine.
- Comments follow `.claude/rules/comments.md`: the constraint and the why, no
  measurements, no history.

## Review Focus

- An upload lands between the snapshot's merge and the match test. The test
  fails with nothing wrong, and the next run passes. The test description says
  so (Task 2).
- A run reads one region's source empty. `hard_deletes: invalidate` closes that
  region's rows and the next good run reopens them as new versions. History is
  noisy but nothing is lost. The YAML comment says so (Task 1).
- A key column is null. A null key never matches, so its version never closes
  and a second open version appears. The open-version uniqueness test fails on
  it (Task 1).
- Nothing changed between 2 runs, but the snapshot writes new versions anyway (a
  column that compares unequal to itself). The second dev build in Task 1 checks
  for this.
- A column is added to the staging table. Every row gets 1 new version on the
  next run, and the match test keeps passing because it reads the column list
  from the staging table at compile time (Task 2).

---

### Task 1: The snapshot and its open-version test

**Files:**

- Create: `src/dbt/kipptaf/snapshots/finalsite.yml`

**Interfaces:**

- Consumes: `ref("stg_finalsite__status_report")` (kipptaf, table).
- Produces: `snapshot_finalsite__status_report` in schema `finalsite`, with
  every staging column plus dbt's `dbt_scd_id`, `dbt_updated_at`,
  `dbt_valid_from`, `dbt_valid_to`.

- [ ] **Step 1: Write the snapshot YAML**

Follow the shape of `src/dbt/kipptaf/snapshots/powerschool.yml`
(`snapshot_powerschool__gpa_term`, which also sets `hard_deletes: invalidate`).

```yaml
snapshots:
  - name: snapshot_finalsite__status_report
    description: >-
      Every version of every Finalsite status report row. Finalsite overwrites a
      record in place when it rolls to the next school year, so this history is
      the only place a student's status for the ending year survives.
    relation: ref("stg_finalsite__status_report")
    config:
      schema: finalsite
      strategy: check
      unique_key:
        - _dbt_source_relation
        - finalsite_enrollment_id
        - _dagster_partition_key
      check_cols: all
      hard_deletes: invalidate
      dbt_valid_to_current: "'9999-12-31'"
      meta:
        contains_pii: true
        dagster:
          group: finalsite
          asset_key:
            - kipptaf
            - finalsite
            - snapshot_finalsite__status_report
    data_tests:
      - dbt_utils.unique_combination_of_columns:
          arguments:
            combination_of_columns:
              - _dbt_source_relation
              - finalsite_enrollment_id
              - _dagster_partition_key
          config:
            severity: error
            where: dbt_valid_to = '9999-12-31'
```

Add 4 YAML comments, each 1 to 3 lines:

- Above `check_cols`: `all` is safe only while the staging table has no float
  and no load-time column; one that changes on every load would version every
  row on every run.
- Above `hard_deletes`: closes a row once its key leaves the file, so open
  versions always equal the live table; a run that reads a region's source empty
  closes that region's rows and the next good run reopens them.
- Above `dagster:`: no `cron_schedule` on purpose. The default condition runs
  the snapshot after every staging rebuild, and a nightly run would miss a
  change made on the day a record rolls.
- Above the test: a second open version of a key makes the next MERGE fail.

- [ ] **Step 2: Install packages**

Run (own Bash call): `uv run dbt deps --project-dir src/dbt/kipptaf`

Expected: ends without error.

- [ ] **Step 3: First dev build**

```bash
uv run dbt build --select snapshot_finalsite__status_report \
  --target dev --defer --favor-state \
  --state /workspaces/teamster/src/dbt/kipptaf/target/prod \
  --project-dir src/dbt/kipptaf 2>&1 | tail -n 30
```

Expected: the snapshot and its test both pass. Find the dev dataset with the
`INFORMATION_SCHEMA.SCHEMATA` query in the `dbt-local-dev` skill.

- [ ] **Step 4: Check the first build in BigQuery (read-only)**

In the dev snapshot: total rows equal the row count of
`kipptaf_finalsite.stg_finalsite__status_report`, and every row has
`dbt_valid_to = '9999-12-31'`.

- [ ] **Step 5: Second dev build, then check for phantom versions**

Confirm the prod staging table was not rebuilt between the 2 builds
(`kipptaf_finalsite.__TABLES__.last_modified_time`). Re-run the Step 3 command.

Expected: total rows unchanged and 0 rows with `dbt_valid_to` other than
`'9999-12-31'`. If closed rows appear with no staging rebuild in between, find
the column that differs between a closed version and its replacement and take it
out of `check_cols` by listing the remaining columns.

- [ ] **Step 6: Commit**

```bash
git add -- src/dbt/kipptaf/snapshots/finalsite.yml
git commit -m "feat(finalsite): snapshot the status report" \
  -- src/dbt/kipptaf/snapshots/finalsite.yml
```

---

### Task 2: The row-for-row match test

`dbt_utils.equality` cannot be used: it requires a relation, and scoping the
snapshot to open versions with `where` hands it a subquery. Use a singular test.

**Files:**

- Create:
  `src/dbt/kipptaf/tests/snapshot_finalsite__status_report__open_versions_match_live.sql`
- Modify: `src/dbt/kipptaf/tests/properties.yml`

**Interfaces:**

- Consumes: `snapshot_finalsite__status_report` from Task 1 and
  `ref("stg_finalsite__status_report")`.
- Produces: a Dagster asset check on the snapshot asset, through
  `meta.dagster.ref`.

- [ ] **Step 1: Write the test SQL**

Shape:

- CTE `live`: the staging table's columns, listed with
  `dbt_utils.star(from=ref("stg_finalsite__status_report"))`.
- CTE `saved`: the same column list, read from the snapshot
  `where dbt_valid_to = '9999-12-31'`.
- CTEs `live_not_saved` and `saved_not_live`: each side minus the other, with
  `{{ dbt.except() }}`.
- Final select: the 3 key columns plus a `which_diff` literal
  (`'live_not_saved'` / `'saved_not_live'`), the 2 CTEs joined with `union all`.
  One row per row that differs.

- [ ] **Step 2: Register it in `tests/properties.yml`**

```yaml
- name: snapshot_finalsite__status_report__open_versions_match_live
  description: >-
    Every open version in the snapshot equals its row in the live status report
    table, across every column, and neither side has a row the other lacks. A
    failure means a run saved something other than what Finalsite sent. A
    Finalsite upload that lands between the snapshot's merge and this test can
    fail it once; the next run passes.
  config:
    severity: error
    meta:
      dagster:
        ref:
          name: snapshot_finalsite__status_report
```

Place it where the file's existing order puts it.

- [ ] **Step 3: Run it against the dev snapshot**

Re-run the Task 1 Step 3 command with `--no-partial-parse` added.

Expected: 3 nodes pass (snapshot, uniqueness test, match test).

- [ ] **Step 4: Prove the test can fail (read-only)**

Take the compiled test SQL from
`src/dbt/kipptaf/target/compiled/kipptaf/tests/snapshot_finalsite__status_report__open_versions_match_live.sql`.
Run it through the BigQuery read-only tool with the `live` CTE pointed at the
staging table `for system_time as of` 160 hours ago.

Expected: more than 0 rows, with both `which_diff` values present (the table
gained rows and changed rows that week). Report the count only.

- [ ] **Step 5: Commit**

```bash
git add -- src/dbt/kipptaf/tests/snapshot_finalsite__status_report__open_versions_match_live.sql
git add -u
git commit -m "test(finalsite): open snapshot versions match the live table"
```

---

### Task 3: Lint, push, pull request

- [ ] **Step 1: Lint the 3 changed files**

Run from the worktree, per the `trunk-lint` skill:

```bash
/workspaces/teamster/.trunk/tools/trunk check --force --no-fix \
  src/dbt/kipptaf/snapshots/finalsite.yml \
  src/dbt/kipptaf/tests/snapshot_finalsite__status_report__open_versions_match_live.sql \
  src/dbt/kipptaf/tests/properties.yml </dev/null
```

Expected: no issue that names a rule. Formatting-only findings are the commit
hook's.

- [ ] **Step 2: Settle the issue link before opening the pull request**

The branch is linked to #6964, so merging closes it, and #6964 also lists the
dashboard fix. Ask the user: file a new issue for the dashboard fix and the
withdrawal rule first, or keep #6964 open another way.

- [ ] **Step 3: Push and open the pull request**

Body from `.github/pull_request_template.md`, written per
`.github/PLAIN_LANGUAGE.md`. Reviewer notes must say:

- The snapshot starts saving only when this merges and deploys.
- Target: in production by Monday, January 4, 2027.
- After the deploy, confirm the first production run in Dagster and that
  `kipptaf_finalsite.snapshot_finalsite__status_report` exists.

Then offer to watch CI and to respond to `claude-review`.

## After merge

Not tasks for this plan. They are in the spec under _Proof and checks_ and
_Backstop copies_: the baseline in the findings doc, the test-record drill on
January 5 and 6, and the dated checks on January 8, 9, and 11.
