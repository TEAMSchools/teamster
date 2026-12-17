---
paths:
  - "**/src/dbt/**/models/**"
  - "**/src/dbt/**/tests/**"
---

# dbt model lifecycle

Loads on the first read under any dbt project's `models/` or `tests/`. Rules
that apply whether you are in the SQL or the YAML: layer requirements, moving,
retiring, rematerializing, and cross-project column changes. SQL-only rules are
in `.claude/rules/dbt-sql.md`; YAML-only rules in `.claude/rules/dbt-yaml.md`.

## kipptaf source consumers of district columns

When adding a column or changing values (hash recomposition, restructure) in a
district model consumed by kipptaf via `source()`, ship in two PRs: district
first, wait for Dagster to materialize prod, then kipptaf. kipptaf
`sources-kipp*` resolve to the `zz_stg_*` staging copies for `target=staging`
(dbt Cloud CI), NOT prod — and a district prod merge does NOT refresh those
copies, so kipptaf CI keeps reading the stale `zz_stg_*` table (missing the new
column) and fails deterministically. Refresh it before/with the kipptaf PR:
`uv run dbt clone --select <model> --target staging --state src/dbt/<district>/target/prod --full-refresh --project-dir src/dbt/<district>`
per district (metadata-cheap when the prod relation is a TABLE; a shared write,
so follow _Shared staging writes_ in `.claude/rules/dbt-yaml.md`), then trigger
a fresh CI `dbt build` (not `dbt retry`, which replays stale compiled SQL).
Kipptaf-level test tightenings (e.g. restoring `severity: error` on a mart PK
that depended on the upstream value change) belong in the follow-up PR.

Alternative single-PR pattern (CI schema branching + cross-project clone): see
`src/dbt/kipptaf/CLAUDE.md` → "Single-PR cross-project workflow".

### Moving a model between directories changes its inherited config

`git mv` of a model silently re-parents it to a different `dbt_project.yml`
config tree — `+schema` (its BigQuery dataset) and `+contract` most often. A
move into `extracts/` or `marts/` newly ENFORCES the contract, so the properties
yml needs a complete column list with `data_type` or the build fails. Diff both
config blocks before the move, and rename the model's singular tests and their
`tests/properties.yml` entries with it.

### View→table flips for BigQuery plan depth

**Before re-attempting a materialization or automation-condition change, check
whether it was already reverted**:
`git log -S '<config key>' -- <properties yml>`. A reverted perf change reads as
an obvious win and CI passes for a while.

A table model with a plan of hundreds of stages usually inherits the depth from
view upstreams: BigQuery inlines each view's full SQL per reference, recursively
— a view ref'd 4x expands 4x. Check upstream materializations before flattening
SQL. When flipping views to cron tables:

- Map EVERY consumer's refresh cadence first (exposure `cron_schedule`, Dagster
  schedules). An intraday consumer (hourly ops dashboard, 5x/day DDI suite)
  vetoes a nightly-cron table — leave that view a view.
- Give the whole flipped chain the SAME `automation_condition.cron_schedule`
  tick as its downstream — the `~any_deps_in_progress` guard serializes the pass
  (upstreams build first); no stagger needed.
- A properties-yml-only flip does NOT fire `code_version_changed` at deploy
  (`code_version` is a SHA1 of raw SQL). The relation stays a view until the
  first cron tick — don't judge the deploy by BigQuery object types.

### Table→view materialization conversion needs a drop

dbt drops a pre-existing table at a view's path only under `--full-refresh`;
otherwise it raises `relation_wrong_type`. Automation runs never pass it, so
until someone does, the model keeps serving the old table and every triggered
rebuild fails. A properties-yml-only flip also never fires a rebuild on its own
(see above), so a flipped union view sits frozen at merge-day data.

Right after the deploy lands, launch a prod Dagster run of exactly the converted
models with run tag `teamster/dbt_full_refresh: true`
(`mcp__dagster-plus__launch_asset_run` `tags`). The tag adds `--full-refresh` to
that run's `dbt build`, so select only the converted models: an incremental
model in the selection is rebuilt from scratch. Re-executing or retrying a
tagged run keeps the tag and full-refreshes again. Do not run the full refresh
from a Codespace. Its `codespaces@` identity lacks `bigquery.datasets.update`,
so dbt creates the view and then fails at `grant_access_to`, leaving an
unauthorized view that consumers read as Access Denied.

### Snapshot meta-column config changes need a manual DDL migration

Adding `hard_deletes: new_record` (or renaming meta columns via
`snapshot_meta_column_names`) to an EXISTING snapshot fails EVERY run with
`Snapshot target is missing configured columns` — dbt validates the target's
columns and raises before any merge; it never adds them
(`dbt/adapters/base/impl.py::assert_valid_snapshot_target_given_strategy`). Ship
the one-time DDL with the config change, handed to the user (BQ MCP is
SELECT-only): `alter table <snapshot> add column dbt_is_deleted string`, then
`update <snapshot> set dbt_is_deleted = 'False' where true` — dbt writes the
literal strings `'True'`/`'False'`, and the merge inserts by column name, so
append-at-end is fine. Never `--full-refresh` a snapshot to clear the error;
that destroys its SCD history.

### Column-rename refactors strand dependent prod views

When a staging column is dropped or renamed and a downstream view's SQL is
updated in the same commit, Dagster's auto-materialize may select only the
staging asset for the deploy run, leaving dependent prod views with their old
stored definition. BigQuery validates view SQL at read time, so every
`relationships` / `unique` test on the staging model fails with
`Name <col> not found inside <alias>; failed to parse view ...`. Confirm the
stored SQL is stale via `INFORMATION_SCHEMA.VIEWS.view_definition`, then
rematerialize each dependent view through `mcp__dagster-plus__launch_asset_run`
— not a code change.

### `dbt_utils.union_relations` is compile-time

Compiles to the column SUPERSET from source-table `INFORMATION_SCHEMA.COLUMNS`,
null-filling absent columns with `cast(null as <type>)`
(`dbt_utils/macros/sql/union.sql`). It needs persisted relations, so it cannot
union a local CTE — for that, write a positional `union all` over enumerated
columns with `cast(null as <type>)` padding (see `.claude/rules/dbt-sql.md`).
New columns added at package-level staging don't surface at kipptaf-level
consumers until district projects rebuild prod. For single-PR refactors, add
transformations at the kipptaf-level wrapper, not at package level.

**Value-only vs column change**: a value-only edit to a package model needs no
staging — the column set is unchanged, so kipptaf CI compiles and corrected
values land after the next prod rebuild. A column ADD/rename DOES: an unmodified
kipptaf union wrapper is `--defer`'d to the Staging env (not `zz_stg`), so the
new column never appears and downstream models fail `Name <col> not found`. To
land it single-PR, force the wrapper `state:modified` (a doc comment is enough)
AND
`uv run dbt build --select <pkg-model> --project-dir <district> --target staging`
into `zz_stg_<district>_<source>` so CI's wrapper rebuild sees the column (a
shared write: _Shared staging writes_ in `.claude/rules/dbt-yaml.md`). The
`state:modified` trigger must be a `.sql` edit (a comment) — a properties.yml
`description` change does NOT mark a model modified. Diagnose which side is
stale from the CI error's `compiled_code` `from` clause: a ref resolving to
`zz_stg_*` was deferred to the stale staging copy; one resolving to
`dbt_cloud_pr_*` was rebuilt on the PR branch.

A value-only change that alters a value's **format** (e.g. raw phone → E.164) is
schema-safe but can silently break downstream extracts with positional / format
assumptions (a consumer's `left(…, 10)` truncates an 11-digit `+1…`). Before
reformatting a value at a shared model, grep consumers for `left(` / `substr(` /
digit-count assumptions on that column — CI won't catch it (compiles fine; no
error).

A doc-only inline SQL comment on a heavily-consumed intermediate still marks it
`state:modified`, fanning CI's `state:modified+` rebuild across its whole
descendant graph and surfacing unrelated pre-existing warn-tests as noise. Put
documentation notes in the properties `description` (doesn't mark modified), not
an inline SQL comment, on hub models.

**Validating a NEW union wrapper locally**: the column list resolves at compile
from the source relation's `INFORMATION_SCHEMA`, so a dev-target compile expands
to nothing — the `zz_<user>_*` dataset holds no copy.
`uv run dbt compile --select <wrapper> --target staging` resolves against the
same `zz_stg_*` relations dbt Cloud CI reads, and is not a warehouse write so it
needs no authorization. Read the compiled SQL to confirm columns were listed; an
empty expansion still compiles clean.

### Comments and descriptions

Content test: `.claude/rules/comments.md`. Sweep comments beyond your block only
when asked (a `.sql` comment marks the model `state:modified`; see above).

### Per-layer requirements

**All staging models must**:

1. Have `contract: enforced: true` (set at directory level in `dbt_project.yml`,
   except kipptaf union views below)
2. Have a uniqueness test — either `unique:` on a single column or
   `dbt_utils.unique_combination_of_columns`

**All intermediate models must**:

1. Have a uniqueness test

**All `rpt_`, `dim_*`, and `fct_*` models must**:

1. Have `contract: enforced: true`
2. Have a uniqueness test; add a missing one in any PR that modifies the model
   (_Tests on marts and `rpt_` models_ in `.claude/rules/dbt-yaml.md`).

**Exceptions** — a kipptaf union view over district `stg_` or `int_` models (a
`dbt_utils.union_relations` passthrough with no other logic), and a thin
cross-project wrapper `rpt_` (a district `rpt_powerschool__autocomm_*` or other
`extracts/` wrapper sourcing `kipptaf_extracts`), carry NO uniqueness test; it
lives on the model they wrap. The district wrapper is contract-columns-only (no
descriptions); a union view enforces a contract only where its own properties
file sets it. See `kipptaf/CLAUDE.md` → `extracts/powerschool/` special case and
_kipptaf-level `stg_*` union views_ before adding either.

### Retiring a crosswalk or lookup as redundant

Check the join TYPE per consumer first. An INNER join makes the table a
membership filter — often gating an outbound feed — not a lookup, and its row
set may encode no derivable rule. Likewise count the rows any replacement
`coalesce` fallback actually fires on, not the rows it was written for.

### Retiring a model: delete it when superseded, disable it otherwise

A model whose data another model now holds in full (its replacement ships in the
same PR or already exists) is deleted: its `.sql`, its properties yml, and every
test that refs it. A model retired with no replacement is disabled instead: set
`config: enabled: false` in the properties yml and leave the `.sql` in place, so
it can come back. Either way, leave the prod relation in place and do not issue
a `drop view` or `drop table`: dbt never drops it, so a consumer nobody knew
about degrades to frozen data instead of vanishing. Disabling a model leaves
singular tests that ref it and `relationships` tests pointing at it enabled (see
_Disabling a model_ in `.claude/rules/dbt-yaml.md`); disable or remove those
too.

Exception: a kipptaf `select *` union passthrough over district sources with no
remaining `ref()` is deleted outright, source entries included. It holds no
logic, and the district relations it read stay in place, so a forgotten consumer
loses nothing that disabling would have preserved.

### Verifying a test-removal PR

Never report a count from the YAML diff — it does not say which dbt nodes
actually disappeared. `dbt parse` on main and on the branch, then diff the
`resource_type == 'test'` node names. That fixes the delta and proves nothing
unintended was dropped.

Parse BOTH sides with `--no-partial-parse` — partial parse caches node
enable/disable state and under-reports. Re-parse main fresh too: the main
checkout's manifest is a stale artifact that reports since-deleted models as
REMOVED and since-added ones as ADDED.

### Flattened child-array model naming

`<layer>_<source>__<parent>__<child>` — `stg_coupa__users__roles`,
`int_deanslist__incidents__actions`, `int_focus__users__pivot`.
