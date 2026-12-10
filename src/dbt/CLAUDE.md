# CLAUDE.md — `src/dbt/`

## Overview

Three tiers, told apart by name (`ls src/dbt` for the current list):

- **Source-system** (everything not `kipp*`) — clean and contract-enforce raw
  data from one source system.
- **District-specific** (`kippnewark`, `kippcamden`, `kippmiami`,
  `kipppaterson`) — combine source packages for a single district.
- **Network analytics** (`kipptaf`) — cross-district marts, reporting, and
  extracts for the network.

## Project Dependency Map

Not every district uses every source package. See each district project's
CLAUDE.md for its active packages.

Authoritative consumer list for a source-system package:
`grep -l 'local: ../<pkg>' src/dbt/*/packages.yml`. The district "Active Source
Packages" prose drifts; `packages.yml` is ground truth. `kipptaf` consumes most
source data via `source()`, not as a package.

Every `kipp*` project installs `dbt_overrides` and carries a root stub at
`macros/materialization_test.sql`. A new dbt project that stores test failures
needs both; see `src/dbt/dbt_overrides/CLAUDE.md`.

**A model name can exist in both a source-system package and `kipptaf`** (e.g.
`int_finalsite__student_contacts`). `ref()` resolves to the CURRENT project's
copy, so when reading a `kipptaf` model's upstream, open the `kipptaf` file —
the same-named package file is a different model. Confirm with
`find src/dbt -name '<model>.sql'` before reading.

Never give 2 models in 1 project the same name, even when 1 is disabled. dbt v2
can attach their shared tests to the disabled copy and turn them off with no
warning. Delete a dead copy; its history stays in git.

## District Variables

Each project's `vars:` block is the top of its `dbt_project.yml` — read it
there; source-system projects declare null/zero defaults that consuming
districts override. `current_academic_year` / `current_fiscal_year` roll over
each July.

Not visible in the yml: `cloud_storage_uri_base` redirects to
`gs://teamster-test/dagster/<project>` when
`DAGSTER_CLOUD_IS_BRANCH_DEPLOYMENT=1`, via an inline conditional in each
`external.location` template.

## Source-package staging builds in every consuming district

A source-system package's staging models build in **every** district that
imports it, but only carry data where that source's Dagster ingestion is wired
per code location. Before promoting a district model to a shared source package,
confirm the source ingestion exists in every consuming district, or the promoted
model builds empty there (or fails on a missing external).

**Partial-endpoint onboarding**: when a district ingests only a subset of a
source package's endpoints, disable BOTH the unused `stg_*` models AND their
`src_*` sources in the district `dbt_project.yml`. An enabled staging model over
a disabled source is a parse error, and `stage_external_sources` fails creating
an AVRO external over an empty GCS prefix (autodetect needs >=1 file). Don't
copy a peer district's disable list blindly — a district that _once_ pulled an
endpoint keeps stale Avro so its source still stages (e.g. Newark deanslist
leaves `homework`/`lists`/`dff_stats` enabled), but a never-pulled district must
disable them.

To gate an _optional_ package layer per region, split the package into
method/source subfolders (`api/`, `sftp/` — the amplify convention) and set
`<package>: <method>: +enabled: false` in the unwired district's
`dbt_project.yml`. Keep network-wide feeds enabled everywhere (e.g. finalsite
SFTP `status_report` is consumed by kipptaf in all regions). Method subfolders
don't change asset keys.

**Merging `dbt_project.yml` package configs can silently duplicate a top-level
key.** When two branches each add `models: <package>:` (or `sources:`) at
different positions, git's line-merge keeps BOTH with no conflict marker (later
wins; may be invalid YAML). After merging a `dbt_project.yml`, grep for
duplicate package keys and consolidate.

## Shipped Profiles (`src/dbt/*/profiles.yml`)

Dagster-only: default target `prod` + `defer` output. Branch deployments
explicitly pass `target="defer"` via `DbtCliResource`; prod uses the profile
default (no Python override needed). No `GITHUB_USER` — not available in Dagster
deployments. Developers use `<repo-root>/.dbt/profiles.yml` (not
`~/.dbt/profiles.yml`) for full target support.

- **`job_retries`**: dbt-bigquery defaults to `1`, which doesn't absorb
  sustained transient 503s on `client.list_datasets()` at adapter init. Set
  `job_retries: 3` on the `prod` output. Set on all district profiles and
  kipptaf.
- **`job_retries` fires on 7 reasons only**: `rateLimitExceeded`,
  `backendError`, `internalError`, `badGateway` (`_RETRYABLE_REASONS`) plus
  `jobBackendError`, `jobInternalError`, `jobRateLimitExceeded`
  (`job_retry_reasons`), per `_job_should_retry` in
  `google/cloud/bigquery/retry.py`. Every other reason — `notFound`,
  `resourcesExceeded`, `invalidQuery` — fails on attempt 1 at any `job_retries`
  value, so never propose raising it for those.
- **`job_retries` cannot restart a job BigQuery already failed** on dbt-bigquery
  1.12.x. `raw_execute` mints one `job_id` for every attempt, so a retry hits
  409 and `_submit_or_attach` reattaches to the dead job. A retryable reason
  with `state=DONE` and one job id in `JOBS_BY_PROJECT` fails the model; only
  the Dagster run-retry recovers it. Upstream: dbt-labs/dbt-adapters#2120.
- **On dbt v2, `job_retries` is parsed but never applied** (dbt-labs/dbt#16309).
  `build_dbt_assets` stands in: when every errored node's message names one of
  the reasons above, it rebuilds those nodes and their skipped dependents once
  in the same step (`src/teamster/libraries/dbt/CLAUDE.md`).
- **`job_execution_timeout_seconds`**: Set to `900` on the `prod` output of all
  five kipp\* profiles. Caps each BigQuery job server-side (`job_timeout_ms`) so
  a runaway single model is cancelled by BigQuery before Dagster's run-level
  `max_runtime` (1800s). Without it, a killed dbt run leaves the in-flight BQ
  job orphaned — dbt does NOT cancel on termination (upstream limitation,
  dbt-core #5275/#9639) — and the zombie `create or replace` can overwrite a
  successful auto-retry's output with staler data.
- A dbt **`409 Already Exists: Job <id>`** failure is a `job_retries` collision
  (the original submit succeeded server-side but the response was lost; the
  retry re-sends the same job_id). The job usually **succeeded** — confirm via
  `JOBS_BY_PROJECT` (`state=DONE`, `error_result IS NULL`) before treating it as
  real. The Dagster run-retry absorbs it.

## No seeds

dbt seeds are forbidden: a seed commits data to the repo, so every data change
becomes a code change and a redeploy. Every project sets `seed-paths: []`, so a
CSV dropped into `seeds/` is never loaded and a `ref()` to it fails at parse.
Hand-kept lookup data lives in a Google Sheet, read through a
`sources-external.yml` entry and a `stg_google_sheets__*` model. A list another
organization publishes at a stable URL is fetched by a Dagster asset instead, so
no one copies it by hand. Never put a path back in `seed-paths`.

## Model Conventions

Conventions apply to **every** dbt project in this directory and load as
path-scoped rules on the first read of a matching file:

- `.claude/rules/dbt-sql.md` (`*.sql`): SQL conventions, column ordering, row
  picking and surrogate keys, date-range joins, formatting.
- `.claude/rules/dbt-yaml.md` (`*.yml`): properties, sources, external tables,
  test config, unit-test fixtures, YAML conventions.
- `.claude/rules/dbt-architecture.md` (`models/**`): layers, allowed edges,
  intermediate kinds, and keys (rules A1-A12).
- `.claude/rules/dbt-marts.md` (kipptaf `models/marts/**`): mart column naming,
  grain, strict-chain traversal, and PK/FK shapes (rubric R1-R4, R6-R10).
- `.claude/rules/dbt-models.md` (`models/**`, `tests/**`): per-layer
  requirements, moving and retiring models, materialization changes,
  cross-project column changes.

Bash-driven work has no file to trigger on, so invoke the skill instead:
`dbt-local-dev` for local builds, `--defer`, `dbt clone`, and stale-dev traps;
`pr-ci-review` for dbt Cloud CI selection and state comparison.
