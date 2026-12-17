# CLAUDE.md — `teamster/libraries/dbt/`

Core library for wrapping dbt projects as Dagster assets. Every code location's
`dbt/assets.py` calls `build_dbt_assets()` from here.

## Files

### `assets.py` — `build_dbt_assets()`

Wraps `@dbt_assets` with two additional behaviors before running `dbt build`:

1. **External source staging**: Inspects the manifest for `external` sources
   upstream of the selected assets, then runs
   `dbt run-operation stage_external_sources` to create/refresh BigLake external
   tables in BigQuery.
2. **BigLake metadata refresh**: For external sources using a BigLake
   `connection_name`, runs `dbt run-operation refresh_external_metadata_cache`
   with `raise_on_error=False`. BigQuery rejects concurrent refresh jobs for the
   same table, so the "already ongoing" error is matched by regex and logged as
   a warning rather than failing the run.

This means adding a new external source to a dbt project automatically triggers
staging without any Dagster code changes.

When `dbt build` fails and every errored node's `run_results.json` message names
a transient BigQuery reason (`TRANSIENT_BIGQUERY_ERROR`), the step runs one more
`dbt build --select` over the errored and skipped nodes. Only dbt v2 writes the
reason into the message, so on dbt 1.x this never fires. The second build runs
without `context`: with it, dagster-dbt unions `--select` with the step's whole
selection. Its events are converted with `context` by hand, and a check already
reported by the first build is dropped. An errored test's check result is held
until the rebuild, so a transient error that passes on the rebuild reports only
the pass. dagster-dbt re-joins any `--select` values into one argv string, so
splitting them does not dodge Linux's 128 KiB per-argument cap; a selection over
`MAX_RETRY_SELECTION_BYTES` skips the retry.

A run tagged `teamster/dbt_full_refresh: true` (`FULL_REFRESH_TAG`) adds
`--full-refresh` to both builds. Automation never sets it; it exists for
table→view conversions (`.claude/rules/dbt-models.md`).

Column schema comes from the `dagster` dbt package's `log_column_level_metadata`
post-hook in each kipp\* `dbt_project.yml`, which `stream()` reads.
`fetch_column_metadata()` and `fetch_row_counts()` do nothing on dbt v2.

The `dbt build` stream drops every `AssetObservation` (reason in the code
comment), so a dbt test reaches Dagster only as a check. Singular-test
requirements: `.claude/rules/dbt-yaml.md`.

### `selection_cache.py`

Without dbt-core, dagster-dbt resolves any non-default selection by running
`dbt list` at every definitions load, step pods included. This module replaces
dagster-dbt's `select_unique_ids` and stores each result in
`target/dagster_dbt_selections.json`, keyed by the manifest's invocation id. The
image build fills it. Pass `project=` only where a selection needs it: without a
project, dagster-dbt cannot resolve a selector at all. Delete the module when
dagster-io/dagster#34356 adds a cache to dagster-dbt.

### `dagster_dbt_translator.py` — `CustomDagsterDbtTranslator`

Customizes asset key and automation condition generation:

- **Asset keys**: Prefixes all keys with `code_location` (e.g.,
  `kippnewark/powerschool/stg_powerschool__students`) unless the model's
  `meta.dagster.asset_key` is already set.
- **Automation condition**: A forked version of `AutomationCondition.eager()`
  that also triggers on `code_version_changed()`, ignores external source assets
  from dep-missing checks, and allows initial evaluation. Views using
  `union_relations` are auto-detected (via `raw_code` inspection) and assigned
  `dbt_union_relations_automation_condition()`; TABLE models opt into
  `dbt_cron_automation_condition()` via
  `meta.dagster.automation_condition.cron_schedule`, and into
  `with_failed_deps_guard()` (on top of either) via
  `meta.dagster.automation_condition.block_on_failed_deps`, and drop the
  missing-deps guard from either via
  `meta.dagster.automation_condition.allow_missing_deps`. Condition semantics:
  `core/CLAUDE.md` → `automation_conditions.py`. The cron timezone defaults to
  the `local_timezone` the code location passes at translator construction (each
  `dbt/assets.py` passes `str(LOCAL_TIMEZONE)`). Meta is resolved by
  `_get_dbt_meta()` — `config.meta` or-shorts the WHOLE top-level `meta` dict
  (no per-key merge), so set every dagster key on the same side.
- **Group name**: Falls back to the dbt package name (for cross-project refs)
  then the first FQN segment after the project name.

### `schedules.py` — `build_dbt_code_version_schedule()`

Produces a schedule that runs only the dbt assets whose compiled SQL has changed
since their last materialization (compares `code_versions_by_key` against
`get_latest_materialization_code_versions`).
