---
paths:
  - "**/src/dbt/**/*.yml"
---

# dbt YAML conventions

Loads on the first read of a `.yml` file under `src/dbt/`: properties, sources,
tests, and unit-test fixtures. Applies to every dbt project in the repo.
Project-level and cross-cutting rules: `src/dbt/CLAUDE.md` and
`.claude/rules/dbt-models.md`.

## External Table Pattern

When a PR adds or modifies an external source, flag that the developer must
stage it with `--target staging` before the dbt Cloud CI job will pass.

**A brand-new external source cannot be staged until its asset has materialized
once** — Avro autodetect needs >=1 file. Pre-merge, open the PR non-draft so the
branch deployment builds, materialize the asset there, then stage with the
`gs://teamster-test/...` `--vars` override below. Post-merge, launch that asset
in prod IMMEDIATELY: external sources are excluded from the deps gate
(`any_deps_missing().ignore(_EXTERNAL_SOURCE_SELECTION)` in
`core/automation_conditions.py`), so the first post-deploy tick requests the new
staging model and its `stage_external_sources` fails on the still-empty prod
prefix.

**Sheets externals need no manual post-merge prod re-stage.** The
`build_dbt_assets` stage→refresh→build flow re-stages the prod external and
rebuilds the `stg_` table on the next tick. The "launch that asset in prod
IMMEDIATELY" rule above is for NEW Avro/GCS sources only. Verify with
`INFORMATION_SCHEMA.COLUMNS` on the prod external before filing a manual
re-stage as outstanding work.

**AVRO external tables autodetect schema from the LAST ALPHABETICAL file.** To
evolve an Avro source's schema, the new-schema file must sort last — materialize
the MAX partition (latest hive `_dagster_partition_date=`). Mixed old/new files
otherwise pick up the old (earlier-sorting) schema.

**A metadata-cached Avro external can read wrong data though the GCS file is
correct — two distinct failure modes:**

- _Schema heterogeneity (deterministic)._ After a schema add + partial backfill,
  old-schema files (field absent) and new-schema files (field present) coexist.
  A query scanning both resolves one Avro reader schema and drops the new field
  for the WHOLE scan — even the new files that hold it. The field still
  _declares_ fine (autodetect from the last-alphabetical file) so it queries
  without error and null-fills on old-only scans, but a `stg_*` model that scans
  full partition history always includes old files, so the column reads NULL
  everywhere. A cache refresh / rebuild does NOT fix it — only homogenizing the
  files does (`scripts/reencode_avro_partitions.py` re-encodes every partition).
- _Pinned file version deleted (deterministic)._ A `metadata_cache_mode: MANUAL`
  external reads the object version it cached at the last refresh, not the live
  object. The Avro IO manager overwrites one object per partition in place, the
  bucket keeps noncurrent versions, and its lifecycle rule deletes a version
  once it has 2 newer ones (up to a day late). After 2 overwrites with no
  refresh, the cached version is gone and the external reads 0 rows with no
  error. `build_dbt_assets` refreshes the cache only for externals upstream of a
  selected model, so a model reading an overwritten-in-place external must be a
  table: it rebuilds, and refreshes, on every upload. A view over one goes empty
  about 3 days after its last rebuild. A refresh restores it at once.

Verifying: selecting `_FILE_NAME` forces a live read that bypasses the metadata
cache, so a live count beside a cached count of 0 means the pinned version is
gone. It does NOT bypass schema heterogeneity (a mixed-schema scan still drops
the field), and it turns the whole query into a live read, so it is ground truth
only within a single-schema scan (one partition); never mix it into a
cached-path check. To date a past empty read, `job_stages` in
`INFORMATION_SCHEMA.JOBS` carries `records_read` per READ step, and the step's
`substeps` name the external it read.

dbt Cloud CI runs `dbt build` only (never `stage_external_sources`) → it reads
the existing `zz_stg` external table as-is. To make CI see a new schema before
prod Avro is updated: materialize the max partition locally (the Avro IO manager
uploads to GCS even with `test=True` →
`gs://teamster-test/dagster/<asset_key>/`), then
`stage_external_sources --target staging --vars '{cloud_storage_uri_base: gs://teamster-test/dagster/<project>, ext_full_refresh: true}'`
(a shared write: _Shared staging writes_ below). Re-stage to the prod location
only post-merge once the prod re-pull lands — a pre-merge re-stage reverts CI to
the old (narrow) schema. `stage_external_sources` SKIPs an existing table unless
`ext_full_refresh: true`.

Re-pulling a source asset refreshes the **prod** external
(`<district>_<source>.src_*`) but NOT the `zz_stg_*` staging external that
`--target staging` builds and dbt Cloud CI read — those stay frozen until
`stage_external_sources --target staging` re-runs. A BigQuery MCP query against
the prod external passing does NOT mean a staging build / CI will; verify
against `zz_stg_*`.

Contract enforcement matches columns by **name + type, not YAML order** — new
contract columns may be added anywhere in `properties.yml`. Regenerate a large
struct `data_type` by pulling it verbatim from `INFORMATION_SCHEMA.COLUMNS` of
the staged table; don't hand-transcribe.

A multi-type Avro union (e.g. a Pydantic `bool | str | list[str]` field) lands
in a BigQuery external table as a named
`STRUCT<boolean_value, string_value, array_string_value>`, not a scalar — read
the typed subfield (`.string_value` / `.array_string_value` / `.boolean_value`).

dbt CLI runs locally for Claude: `DBT_PROFILES_DIR` (repo `.dbt`) + ADC →
`dbt debug` / `build` / `run-operation` connect with no 1Password (BigQuery uses
ADC, not the 1Password bootstrap). **Hand `--target prod` runs (`dbt build` /
`run`) to the user.** `dbt compile` / `parse --target prod` write nothing to the
warehouse — use them to validate model SQL/refs locally.

### Shared staging writes

Any `--target staging` `dbt build`, `dbt run`, `dbt clone`, or
`stage_external_sources` writes the shared `zz_stg_*` datasets that dbt Cloud CI
and other developers read. Even a one-model build creates
`zz_stg_<district>_<source>.<model>`, and `ext_full_refresh: true` drops and
recreates the external. Run one only with the user's authorization in the
immediately-preceding turn; otherwise hand the command to the user.

Authorization does not stop the classifier from denying the call, so shape it:

- Put the shared write in its OWN Bash call, never compounded with a setup step
  (`uv run dbt deps && uv run dbt build --target staging` is denied where the
  bare build goes through).
- Restate the user's consent in plain text in the message immediately before the
  call, naming what the write touches.

`dbt compile --target staging` writes nothing and needs no authorization.
`--target dev` writes only your personal `zz_<user>_*` schemas and needs none
either.

### Running `stage_external_sources`

`stage_external_sources --args "select: ..."` takes a
`<source_name>.<table_name>` selector — not project-qualified. The
project-prefix form (e.g. `kipptaf.google_sheets.<table>`) silently matches zero
sources. Multiple space-separated selectors work in one call:
`select: pearson.src_pearson__njsla pearson.src_pearson__njsla_science`.

`stage_external_sources` is a `dbt run-operation` — `--threads` doesn't apply.
Running it in parallel across all five `kipp*` projects exhausts BigQuery's
`INFORMATION_SCHEMA.simple_rate.user` quota (429). Serialize across projects, or
run only the project you need.

## Source Schema Resolution

dbt source YAML `schema:` fields render with `SchemaYamlContext`, which only
provides `env_var()`, `var()`, `target`, and `project_name` — **not custom
project macros** (dbt-labs/dbt-core#6056). Use standardized inline Jinja with
`target.name` checks, not macro calls. Use single-line quoted strings — YAML
multiline scalars (`|`, `>`) cause whitespace issues with `{%- -%}` tags.

Two inline patterns:

- **Source schema** (all sources except kipptaf cross-regional): prefixes for
  `defer` and `dev` targets
- **Region source schema** (kipptaf `sources-kipp*` files only): prefixes for
  `dev` only (`defer` resolves to production)

### Materialization overrides go in properties yml

Use `config: materialized: <kind>` in `properties/<model>.yml`, not inline
`{{ config(...) }}` in SQL. Create the yml if absent.

### Multi-line SQL in YAML `data_tests:` expressions

Use literal block (`|`), not folded (`>-`). trunk-fmt reflows past 80 chars and
the folded scalar collapses the inserted newline INSIDE a quoted SQL string
literal, producing `Unclosed string literal` at test runtime. Literal block
preserves newlines as newlines; multi-line SQL is fine.

## Source File Conventions

- **`sources-bigquery.yml`** — BQ-native sources (Airbyte, Fivetran, frozen
  archives, AppSheet sync, etc.). Plain schema, no target-conditional prefix.
  Tables may be active or `enabled: false`.
- **`sources-external.yml`** — GCS/Google Sheets external sources. Use the
  target-conditional inline Jinja prefix pattern.
- **`sources-<project>.yml`** — kipptaf regional sources pointing to district
  project datasets. Use the region schema pattern (dev-only prefix).

A single integration may have both files under the same source `name:` — dbt
merges at parse time.

**When both files exist in the same project:**

- `sources-bigquery.yml` may omit `schema:` ONLY for tables also declared in
  `sources-external.yml`. Tables declared only in the BQ file do NOT inherit and
  resolve to bare `<source_name>` (likely a non-existent dataset).
- Never mix `external:` and non-external active tables in one file.

**In source-system packages consumed by district projects**, the cross-file
schema merge does not bridge the package/consumer boundary — the consuming
project's schema override won't reach the package-level BQ file. In that case,
`sources-bigquery.yml` must include its own `schema:` (plain `var()` without
target-conditional prefixes, since BQ-native tables are static production data).

Source-system projects place source files alongside or inside their model
subdirectories, not at the top-level `models/` directory.

### `{{ project_name }}` in source schemas

- **Source-system projects** (amplify, deanslist, edplan, etc.): use
  `{{ project_name }}`.
- **kipp\* projects** (kipptaf, kippnewark, etc.): hardcode the project name.

### Google Sheets external sources

Declare `columns:` at the source level (parallel to `external:`, not nested
inside it — nested `columns:` silently no-ops back to autodetect). Autodetect
drops columns where every row is NULL and type-infers from data values, so
text-formatted `00000` in Sheets becomes INT64.

```yaml
- name: src_<...>
  external:
    options: { ... }
  columns:
    - name: <Header_Name>
      data_type: STRING
```

- **Header autodetect needs type variation.** BigQuery only treats row 1 as a
  header when it differs in type from the data below. An all-STRING range (e.g.
  a narrowed name-only crosswalk) autodetects as `string_field_0`,
  `string_field_1` — which fails a contracted `select *`. Declare `columns:`
  explicitly for any all-string range; `skip_leading_rows: 1` still drops the
  header.
- **To narrow a Sheets source, add a new named range and move `sheet_range`**
  (`src_x` → `src_x_v2`), don't delete sheet columns — AppSheet and other
  non-dbt consumers read the same tab. Version only the range; keep the source
  `name:` and Dagster asset key. Precedent:
  `src_google_sheets__people__locations_v3`.
- **Phantom empty rows**: a Sheet's full grid (often ~1000 rows) lands as
  null-key rows in the external table → staging `not_null`/`unique` key tests
  fail with ~N results. Filter them in the staging model:
  `where <key> is not null` (e.g.
  `stg_google_sheets__finance__enrollment_targets`).
- **New sheet column vs `select *` contract**: a contract-enforced `select *`
  Sheets staging model breaks the instant Ops adds a column — declare the new
  column in the staging `properties.yml` (and `columns:` in the source) in the
  same change, or CI fails on the undeclared column.

### Rebuild staging after sheet edits before testing

After Ops edits a Google Sheet source or after running
`stage_external_sources --target staging`, rebuild downstream `stg_*` tables
(default materialization is `table`) before trusting test results:
`uv run dbt build --select <staging_model>+1 --exclude resource_type:test`. A
"drift" against stale staging is a false positive.

Google Sheets externals read the sheet **live**, so a _value_ edit (not a new
column) is picked up by rebuilding the `stg_` model into your dev schema
(`uv run dbt build --select <model> --target dev --defer --state <abs prod manifest>`)
— no `stage_external_sources` needed. Use this to verify an Ops sheet fix, then
query the rebuilt `zz_<user>_*` table.

### BigQuery type synonyms in contracts

`numeric` and `float64` are NOT synonyms — they're distinct BigQuery types.
Casting to one while declaring the other in YAML passes parse but fails contract
enforcement at build time.

BQ accepts legacy spellings as synonyms: `boolean`/`bool`, `integer`/`int64`,
`float`/`float64`, `decimal`/`numeric`, `bigdecimal`/`bignumeric`. YAML
`data_type` and `INFORMATION_SCHEMA.COLUMNS.data_type` may disagree on spelling
without it being real drift — normalize before comparing.

## YAML conventions

- **Unquoted multi-line `description:` scalars** can't start with a backtick
  (`` `Y` when… ``) or contain `: ` (colon-space, e.g. "types: parent") — both
  fail YAML parsing. Reword (lead with a word; use `—` not `:`).
- **Read `properties.yml` before modifying a model.** It carries the
  authoritative `description:`, `data_tests:`, contract column types, and
  `config.meta.source_column` pointers. Copy-pasted column blocks rot here first
  — verify every paste against the current source.
- All new or modified models require `description:` on the model and every
  column. Profile staging data via BigQuery MCP; infer downstream from parents.
  Describe calculated fields by logic. Content test:
  `.claude/rules/comments.md`.
- Single-column tests (`unique`, `not_null`, etc.) go on the column itself.
  Columns with **per-column** `data_tests:` must be sorted to the top of the
  `columns:` list for visibility — including after a change that strips a
  column's last test. Reorder freely under `contract: enforced`: BigQuery
  matches contract columns by name, not position. Model-level composite tests
  (`dbt_utils.unique_combination_of_columns`, etc.) do not trigger this rule —
  they go in the model-level `data_tests:` block ABOVE `columns:`, and their
  referenced columns can stay in their natural / contract order.
- Column renames for semantic clarity (e.g., boolean prefixing with `is_`,
  reserved word aliases) belong in the staging model, not downstream.
- Data and column semantics — code values, identifier formats, join keys, grain
  notes — belong in the model's `description:` (or `config.meta`), not
  CLAUDE.md. CLAUDE.md is for workflow conventions and tooling guidance only.
- YAML `description:` is for what/why a column or model computes. Don't put
  TODOs, history, migration plumbing, or tracking-issue refs (`#3142`, etc.) in
  descriptions. TODOs and issue refs go in inline SQL comments at the derivation
  site; history goes in the commit and PR (`.claude/rules/comments.md`).
- The reverse (rationale belongs in `description:`, not an inline SQL comment):
  the inline-comment rule in `.claude/rules/dbt-sql.md`.

<!-- --8<-- [start:tests] -->

## Tests

### Warn, defend, error

A source-data defect that someone fixes in the source system goes through 3
steps:

1. Warn: a `warn` test on the earliest model that sees the defect. Its
   description names the source system, what is wrong, and what to change there.
2. Defend: a model downstream of the warned one handles the bad rows on purpose,
   by a dedup (A5), a filter, or a business rule, and its SQL or a comment says
   so. A dedup or a collapse to 1 agreed value picks a row, so it sits in `stg_`
   or a source `int_` (A5), not in the domain model that consumes it. A filter
   that drops every row of a bad key picks no row, so it may sit in a domain
   `int_`. An inner join or a roster-driven left join that happens to drop the
   rows is not a defense.
3. Error: an `error` test on the defended model proves the defense held. When
   the defense makes that data test unfailable (_Choosing a test_), a unit test
   on the defended model is the proof instead.

All 3 steps are the default. A `warn` test with no defense is a gap: add the
defense and its proof. Data with no correct fallback, such as a misspelled row
on a hand-kept config sheet, is still defended: drop the row on purpose. Make
the test an `error` gate with no defense only when the data's owner asks for a
paused refresh instead of missing rows. A failing gate skips only downstream
tables; a view between the gate and its consumers still reads the bad rows. When
the defense must sit in the earliest model, as a `stg_` dedup does, it hides the
defect from every test on that model, so the warn test reads the source instead
(_Choosing a singular test_).

2 cases need no defense. The first is a missing value every consumer already
shows as missing (blank, untested, not yet entered), so no count or label comes
out wrong; the warn test alone routes the fix. A missing value that changes a
result still needs a defense: one that drops a row from a join, lands in the
wrong group, or reads as zero. The second is a `relationships` test between 2
tables the loader reads at different moments with no snapshot (Focus, per
`src/dbt/focus/CLAUDE.md`). A row written mid-load is an orphan until the next
load, so add one only for an orphan seen to persist across loads, and set
`warn`: at `error`, a mid-load write fails the build.

### Choosing a test

- Before adding a data-quality test, read the target model's existing
  `data_tests:`. This repo commonly uses `config.where`-scoped `not_null` /
  `expression_is_true` to flag null-column / drop-from-extract conditions, so
  the coverage you want may already exist and already fire as a warn.
- **Never add a test that the SQL of the model it is declared on already
  guarantees.** That SQL means the model's CTEs and the macros it calls, not its
  parents. Such a test can never fail, and it still costs a full BigQuery scan
  per CI run — on a view mart that scan re-expands the entire upstream chain.
  Ask: could any input data, however wrong, make this test fail? If not, skip
  it. A guarantee counts only if it holds at every definition site of the
  column, in every UNION branch, and no later join or step changes it. It does
  not count when it rests on a parent: a parent's test or SQL filter, a join
  that matches today, a source that always sends the field. The test is what
  catches a later change there. It does not count on an incremental model or
  snapshot either: rows from earlier runs predate the current SQL. Common cases:
  `accepted_values` on a `case` whose every branch, `else` included, returns an
  accepted literal; `relationships` on a column taken from an inner join to the
  `to:` model; `expression_is_true` restating the SQL (`end >= start` on
  `greatest(start, end)`).
- `not_null` is the most common case. Guarantees that count: an unwrapped
  `generate_surrogate_key`, a `coalesce` / `ifnull` with a non-null default, a
  literal, `count(...)`, a `where <col> is not null` filter, and an expression
  over these that cannot itself return NULL (for example, not `nullif`, a
  `safe_` function, `regexp_extract`, `lag` / `lead`, or a `case` without a
  non-null `else`).
- Also skip a test that duplicates another on the same model, such as
  `unique_combination_of_columns` beside `unique` on a surrogate key of those
  columns. Keep one uniqueness test: the one `.claude/rules/dbt-models.md`
  requires stays even when that model's SQL guarantees it, because it guards the
  grain against later edits, where a join fan-out is silent and costly
  downstream.
- **Never delete a `not_null` from a column that carries `accepted_values`.**
  `accepted_values` compiles to `where value not in (...)`, which NULL never
  satisfies, so it passes NULLs. Every enum column that must be non-null carries
  `not_null` too, even one that model's SQL keeps non-null; the pairing is the
  only thing making the enum test reject NULL. It and the grain uniqueness test
  are the only exceptions to the unfailable-test rule.

### Uniqueness tests

**History-carrying staging (active-flag + superseded rows)**: scope the key
`unique` test `where: <active_flag>` — a plain `unique` false-fails on
legitimately-superseded inactive rows that repeat the key.

### An FK check belongs on the pre-join model, as a column `relationships` test

A `relationships` test on a model built through an INNER JOIN to its parent is
vacuous — the join already dropped every unmatched row. Put it on the staging
model feeding the join, as a column-level generic (precedent:
`stg_collegeboard__ap.yml`), not a singular test that anti-joins to the parent,
whatever its name. Scope out values the parent never holds with `config.where`.

### Choosing a singular test

Write a singular test only when no generic test can express the check. Check
`relationships`, `accepted_values`, and the `dbt_utils` generics
(`unique_combination_of_columns`, `expression_is_true`, `accepted_range`) first.
A singular test fits a check that compares rows with each other or with another
row set: a window predicate, a self-join for overlaps, an anti-join from a
driving set for coverage, or a group whose rows must agree.

A source defect that a `stg_` model dedups (A5) is the one case where a generic
test cannot do the job. The dedup hides the duplicates from any test on the
`stg_`, and a generic test declared on the source never becomes a Dagster check,
because dagster-dbt's `enable_source_tests_as_checks` is off here, so its
failures reach no one. Write a singular test that reads the `source()`, with
`-- depends_on: {{ ref("<stg model>") }}` and `meta.dagster.ref` naming that
`stg_` (see _Singular-test `meta.dagster.ref`_ below). Set `warn`: the `stg_`
dedup is the defense in _Warn, defend, error_, so the test lists rows to fix at
the source rather than gating the build.

Return one row per violation, so the failure count is the number of things to
fix. A self-join keeps one direction of each pair with a strict tie-break on the
compared columns (`a.grade_min < b.grade_min`, then the next column on a tie). A
group check groups by the group key.

### Test severity

- How severity resolves. The district and kipptaf project default is `warn`. A
  source package declares no project-level severity, so its tests resolve dbt's
  own default, `error`, unless the test says otherwise; keep it that way. The
  root project's `dbt_project.yml` test config overrides a package's
  resource-level config, so an unscoped `data_tests: +severity: warn` in a
  district would silently downgrade every package test declared `error`;
  districts scope their `warn` default under their own project name
  (`kippnewark: +severity: warn`).
- Staging-layer tests MUST set `config: severity` explicitly on every test;
  without it, a district or kipptaf staging test degrades to a warning and won't
  fail CI. Set `warn` on a source-data test whose defense and proof are in place
  (_Warn, defend, error_) and on the 2 cases there that need no defense. A
  ticketed test (#5558) is one of these, on the earliest model that can route
  its ticket; until its runbook meta lands, it carries `TODO(#5558): runbook`.
  Set `error` on a gate, on a proof test, and on every test of the model's own
  logic. A new `error` test that fails on the branch build (_Tests on marts and
  `rpt_` models_) lands as `warn` with a `TODO(#N)` and flips once its query
  returns 0 rows.
- Intermediate tests may omit the override where a warning is acceptable. A
  warning is not acceptable on the uniqueness test `.claude/rules/dbt-models.md`
  requires: it is the model's grain backstop, so set `error`, with the
  known-defect exception in the _Grain_ bullet under _Tests on marts and `rpt_`
  models_.
- Tests on marts and `rpt_` models follow _Tests on marts and `rpt_` models_
  below.
- Removing a `severity: warn` override reverts to the project default above. To
  force `error`, set `config: severity: error` explicitly.
- Project-level `data_tests:` defaults flow through to singular tests too. Drop
  redundant `severity` / `store_failures` / `store_failures_as` from
  singular-test `config()`; keep only per-test fields (`meta.dagster.ref`).
- A singular test follows the severity rule of the model its `meta.dagster.ref`
  names, or of the one model it reads. One on a staging model sets `error` in
  `tests/properties.yml`, unless it is a defended source-data test, such as one
  that reads the source behind a `stg_` dedup (_Choosing a singular test_),
  which runs at `warn`.

### Tests on marts and `rpt_` models

Marts and `rpt_` models carry only `error` tests and unit tests. A warning on a
model a dashboard or feed reads is one nobody acts on, so each test either fails
the build or moves somewhere it can be acted on.

Until a folder has its own `+severity: error` block in `dbt_project.yml`, set
`config: severity: error` on each new test there. An `error` test lands only
after it returns 0 rows on this branch's build of the model over prod data: a
`--defer --favor-state` dev build that selects the model. The prod relation
still runs main's SQL, so a prod failure that this branch's SQL fixes is not a
reason to land `warn`.

Sort each test by what it guards:

- Grain: the backstop on every mart and `rpt_` model. Add `not_null` on
  natural-key grain columns (`unique` skips nulls) unless the model's own SQL
  keeps them non-null; a `generate_surrogate_key` primary key needs only
  `unique`. If a grain test fails in prod on a known defect, set
  `severity: warn` on that one test with a `TODO(#N)` comment, and still flip
  the folder. The defect can sit in source data or in the model's own SQL, and
  its issue names the fix or the decision it waits on. When the fix to a model
  defect is clear, make it in the PR that adds the test instead; the warn is for
  a defect that needs an owner's call. A kipptaf `rpt_` model listed on
  [#5990](https://github.com/TEAMSchools/teamster/issues/5990) has no grain test
  yet: add one in any PR that modifies it, and check it off there. The grain
  test is also the guard against join fan-out. A unit test cannot anticipate a
  join that does not exist yet, so do not add fan-out fixtures.
- A `relationships` test from a mart or `rpt_` model to another model is not a
  regression test. Key drift is the key macros' job (A7). When two models must
  cover the same population, have both read one shared upstream model. A test
  comparing two separately built models also catches the gap between their
  rebuild times. Real orphans become an upstream `warn`. A column
  `relationships` test on the model that feeds a join, before the join drops
  unmatched rows, is still the right FK check. Exception: an outbound feed whose
  rows reference another feed's file (ParentSquare, Clever) keeps its
  file-to-file check, because the target system rejects a dangling id.
- The model's own logic: a unit test.
- A promise an upstream model's own SQL makes (a key it builds, a filter it
  applies): an `error` test on that model. A value a `stg_` passes through from
  a source or a sheet is source data, the next bullet, even when an existing
  test on that `stg_` checks it at `error`.
- Source data: a test on the earliest model that sees it, per _Warn, defend,
  error_. A new gate lands as `warn` and flips after it passes in prod.
- Build timing: delete it, except the loader-timing `relationships` test under
  _Warn, defend, error_.

### When tests run

A test or asset check re-runs only when its host model materializes, and the
data-change automation condition re-materializes only table models, not views.
To make a check refresh regularly, anchor it to a table-materialized model: only
`staging/` is table by default; other layers need `config: materialized: table`
in properties yml. `store_failures_as: table` does not affect refresh cadence —
it only relocates failure rows.

### Disabling a model

Disabling a model disables only the generic tests declared on it. A singular
test that refs it, and a `relationships` test on another model whose `to:` names
it, stay in the graph and keep scanning the stale prod relation. Disable or
remove each of those.

### `dbt_utils.expression_is_true` window-function limit

Compiles to `where not (<expression>)`. BigQuery rejects window functions in
`WHERE`, so the macro can't use `lag()` / `row_number()` / etc. Use a singular
test (`tests/test_*.sql`) for window-based predicates.

### `dbt_utils.expression_is_true` column-level prepends the column

Compiles to `where not (<column> <expression>)` — a column-referencing predicate
like `array_length(role_ids) >= 1` produces
`where not (role_ids array_length(role_ids) >= 1)`. Put predicates that already
name the column at model level, not on the column.

### Singular-test description placement

Top-level `description` on a singular test must go in a properties yml under
`data_tests:` — `config(description="...")` in the SQL lands at
`config.description`, which dbt docs doesn't read. After adding/editing the yml,
run `uv run dbt parse --no-partial-parse`; partial parse caches the unbound
state.

### Singular-test `meta.dagster.ref`: when it's required, and `package:`

A singular test that reads more than one model needs `meta.dagster.ref` in
`tests/properties.yml`, or Dagster never sees its result: `build_dbt_assets`
drops the observation dagster-dbt falls back to.

The ref must name a model the test reads. dagster-dbt builds a check only from a
test's dbt parents, so a ref to any other model (a downstream view, a sibling)
silently never becomes a check. To attach a test that reads only a source, add
`-- depends_on: {{ ref("<model>") }}` to its SQL.

In kipptaf, a singular test whose ref is a `stg_google_sheets__*` model also
needs `tags: [google_sheet]` in its `config:`. Without the tag it also runs in
the core dbt run (`src/dbt/kipptaf/selectors.yml`), which has no check for it,
so an `error` failure there fails the core run with no check to show why.
Generic tests declared on a sheet model get the tag from `dbt_project.yml`.

dagster-dbt resolves `meta.dagster.ref` via `(name, package, version)`. Omitting
`package:` defaults to the running project — so a test under
`src/dbt/<source>/tests/` referencing a model in its own package silently misses
the lookup and never becomes a check. Always set `package: <source>` for
source-system package tests. Tests in `src/dbt/kipptaf/tests/` don't need it
(refs default to kipptaf).

### dbt unit-test fixtures

`given`/`expect` dict scalars must be UNQUOTED — yamllint `quoted-strings` flags
quoted dates/strings as redundant. It fires at pre-push/CI, NOT the pre-commit
fmt hook, so a locally-clean commit fails CI. Unquoted `YYYY-MM-DD` parses
correctly for date columns. Exception: leading-zero strings (`"01"`, `"02"` —
e.g. zero-padded grade codes) must be QUOTED, or yamllint `octal-values` fails
at CI.

Dict-format `given` rows require the mocked ref/source to already exist in the
warehouse (dbt introspects its schema at compile). For array/struct columns
(e.g. `id_attributes`) or a model/source not yet materialized, use input
`format: sql` (inline SELECT) instead — dict format fails introspection. A
column ADDED to an existing upstream in the same PR is also a
fails-introspection case: dbt reads the deferred old-schema relation and rejects
the new column (`Invalid column name '<col>' in unit test fixture`). Building
that upstream into your dev schema first makes the dict fixture pass LOCALLY
while CI still fails — use `format: sql`; don't trust a local unit-test pass for
a same-PR column add.

After a column/contract rename, run the WHOLE directory's unit tests
(`--select "test_type:unit,<fqn.dir>"`, e.g. `test_type:unit,extracts.focus`),
not just the changed model — sibling models mock the same `ref()`/`source()`, so
their `given`/`expect` rows break on the same rename and CI catches what a
single-model run misses.

Every `expect` row must list the **same columns** — dbt builds them as
`UNION ALL` and does NOT null-fill omitted keys, so uneven rows fail with
`Queries in UNION ALL have mismatched column count`. Put every asserted column
in every row, `null` for empties.

**A column ADD breaks that model's OWN unit test** — an `expect` block
enumerates every output column, so the new column must be added there too. If
the column is a raw passthrough, `expect` carries the UNnormalized value, not
the normalized value its sibling scalar columns assert.

<!-- --8<-- [end:tests] -->
