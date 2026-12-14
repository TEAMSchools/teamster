# CLAUDE.md — `src/teamster/`

## Library + Code Location Pattern

Integrations follow a two-layer separation:

1. **`libraries/<integration>/`** — reusable factory functions, resource
   classes, Avro schemas, and sensors. Never import from a code location.
2. **`code_locations/<district>/<integration>/`** — calls the library factory
   with district-specific YAML config via `config_from_files()`. Wires assets
   into the code location's `definitions.py`.

This means adding a new district to an existing integration requires only YAML
config and a few lines of Python in the code location — no library changes.

## Python Standards

All library resource methods require return type annotations. Use built-in
generics (`list[str]`, `dict[str, int]`), `X | None` for nullable params, and
`_` for unused unpacked variables. Callable-returning functions annotate as
`Callable[[], ReturnType]` (import from `collections.abc`).

**Class that defines `list()`**: Python 3.14 resolves annotations lazily, so a
bare `list[...]` in that class's annotations means the method. Pydantic reads
field annotations at class creation, so `scope: list[str]` on a
`ConfigurableResource` fails to import. Write `builtins.list[...]` (see
`libraries/coupa/resources.py`).

**`defaultdict` typing**: `defaultdict(set[T])` works at runtime (GenericAlias
is callable) but is semantically wrong — use `defaultdict[K, set[T]](set)` with
the subscript on the type annotation, not the factory argument.

**Inline type parameters** (PEP 695): Prefer `def foo[T](x: T) -> T` over
`TypeVar`. The formatter removes unused `TypeVar` imports before the binding is
defined, causing unresolved name errors.

**kwargs forwarding**: When extracting a kwarg default before spreading
`**kwargs`, always use `pop`, never `get` — `get` leaves the key in `kwargs`,
causing `TypeError: got multiple values for keyword argument` if the caller
passed it.

**Docstrings**: Follow the
[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings).
API reference URLs go in the extended description, never the summary line.
Multi-line docstrings are permitted under Google style — this overrides Claude's
default "one short line max" rule.

`ScheduleEvaluationContext.log` and `SensorEvaluationContext.log` return
`logging.Logger`; `AssetExecutionContext.log` returns `DagsterLogManager`. Use
`logging.Logger` when a function accepts log from any context.

**Runtime type narrowing**: Use `check.is_tuple()`, `check.inst()`,
`check.not_none()` from `dagster_shared` — never `assert isinstance(...)`
(`assert` is stripped by `-O`).

**Int env-var config**: use `EnvVar.int("NAME")` for `int`-typed resource fields
(e.g. ports) — it stays lazy and resolves at resource init like a string
`EnvVar`. Never `int(EnvVar("NAME").get_value())`: `.get_value()` reads eagerly
at construction and crashes module-load resource wiring when the var is unset
(e.g. a codespace). `IntEnvVar` is not exported from `dagster` — reach it via
`EnvVar.int`.

## Library Categories

Schema-only libraries (collegeboard, dayforce, fldoe, nsc, pearson,
performance_management) contain only Avro schemas — the asset is built in the
code location using the generic SFTP factory.

`cambium` is the exception: alongside its schemas it has an `assets.py` holding
`build_partitions_def` and `build_remote_file_regex` (or
`build_njgpa_remote_file_regex`, for NJGPA's Fall 2026 layout). The filename
regex is composed FROM the partitions definition, so a filename the regex
matches always captures a declared partition key — put any new Cambium feed's
regex through one of these builders rather than hand-writing the alternations
per code location.

## Code Location Structure

`kippnewark` has the widest set of district-level integrations (many
integrations — adp, google, ldap, tableau, etc. — are kipptaf-only). Use it as
the reference implementation when adding new integrations to other districts.

**GCS bucket**: `teamster-<code_location>` (redirects to `teamster-test` in
branch deployments).

## Resource Model

Resources are defined in two places:

- **`core/resources.py`** — shared singletons (BigQuery, GCS, DLT, Google
  Workspace, SFTP/SSH clients) and factories (IO managers, dbt CLI, PowerSchool
  SSH). Imported by every code location.
- **`code_locations/<name>/resources.py`** — location-specific resources (e.g.,
  kipptaf defines ADP WFN, Airbyte, Coupa, LDAP, Tableau, etc.). Only exists
  when a code location needs resources beyond the shared set.

Declare credential fields (secrets, passwords, tokens, API keys, OAuth client
ids) as `name: str = Field(repr=False)` so tracebacks and log lines that print
the resource omit them. `SecretStr` fails at class definition on a
`ConfigurableResource` (`DagsterInvalidPythonicConfigDefinitionError`).

**`EnvVar`-backed resource config resolves in TWO places** under
`k8s_job_executor`: execution-plan build (code server) AND step-pod resource
init (run pod). A field like `password=EnvVar("PS_SSH_PASSWORD")` needs that var
in BOTH `dagster-cloud.yaml` blocks — `container_context` (server) and
`run_k8s_config` (run pod). Missing server-side fails at launch
(`PostProcessingError: ... not set`); missing run-pod-side fails at step init.

## Asset Key Convention

`[code_location, integration, ...]` — e.g., `kippnewark/powerschool/students`,
`kipptaf/extracts/tableau/attendance_dashboard`.

In Python, get this slash form with `key.to_user_string()` —
`str(AssetKey([...]))` returns the `AssetKey([...])` repr, not
`code_location/integration/name` (bites asset-key assertions in import checks).

## Automation Conditions and IO Managers

Automation-condition builders and the GCS IO managers: `core/CLAUDE.md`. Non-dbt
assets use `AutomationCondition.eager()` or a sensor/schedule.

## Common Patterns

**Avro schema validation**: All asset factories yielding Avro output call
`build_check_spec_avro_schema_valid()` + `check_avro_schema_valid()` from
`core/asset_checks.py` (warns on extra fields, doesn't fail). The check compares
TOP-LEVEL record keys only — extra fields inside a nested struct (e.g. a new
`households` subfield) are silently dropped by the Avro writer and never
flagged; a clean check is not evidence of nested coverage. Clear a drift warning
by adding the field to the **Pydantic model** in
`libraries/<integration>/.../schema.py` (the code-location `schema.py` only
regenerates the Avro via `py_avro_schema.generate()`) — there is no allowlist,
the fix is always to declare the field. One built-in exception: when the schema
has a `filler` field, the check skips `filler_<number>` keys, the vendor spacer
columns that `FILLER_FIELD` folds into it. Shared models (e.g. amplify mclass
`PMStudentSummary`) fix every district that generates from them in one edit.

**Changing a field's Avro type**: old partitions keep their old writer schema,
and the schedules that rebuild only the current fiscal year never rewrite them.
fastavro reads an old file under the new schema, but a BigQuery external table
cannot mix the two, and its staging model then fails on the first read. A
fastavro check alone does not show that old files are safe. Before merging, run
`scripts/reencode_avro_partitions.py` as a dry run for the asset in every
district that uses the model. Re-encode any file it lists with `--execute` after
the deploy. An external table in `metadata_cache_mode = MANUAL` keeps reading
the old files until its dbt asset runs `refresh_external_metadata_cache`, so
materialize the staging model afterward.

**Partition key substitution**: SFTP assets use regex named groups in
`remote_dir_regex`/`remote_file_regex`. At runtime, named groups are replaced
with partition dimension values via `regex_pattern_replace()`.

**SFTP sensors**: List remote directories, match files against asset regexes,
extract partition keys from named groups, emit `RunRequest`s grouped by
`(job_name, partition_key)`. Sensor cursors should store max file mtime from
matched files, not `now.timestamp()` — wall-clock cursors skip files with older
mtimes. `listdir_attr_r`'s `dir_mtimes` subtree-prune is only sound when the
SFTP server advances parent-dir mtime on entry changes — Amplify mClass does
not. Before opting a new sensor into `dir_mtimes=`, verify with
`dir.st_mtime >= max(child.st_mtime)` across the watched tree.

**Sensor cursor schema migration**: when removing a cursor key whose old value
was non-scalar (dict, list), `cursor.pop("legacy_key", None)` before consuming
`cursor.values()` — the persisted legacy value crashes `min`/`max`/`sum` on the
first post-deploy tick.

**Fiscal year**: July 1 start. `FiscalYear` class and
`FiscalYearPartitionsDefinition` in `core/utils/classes.py`.

**Retry pattern**: Use `tenacity` — standard import set:
`retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter`.
Match on a specific exception class (define one if the upstream code raises bare
`Exception`), never on error message or bare `Exception`; e.g. `GrowServerError`
in `libraries/level_data/grow/resources.py`. Wrap the init path (`fetch_token` /
`connect` in `setup_for_execution`) too, not just the request method. For
network-call retries, the predicate must include
`(RequestsConnectionError, Timeout, HTTPError)` — `HTTPError` alone misses
`ConnectTimeout` (examples: `libraries/adp/workforce_now/api/resources.py`,
`libraries/overgrad/resources.py`). Keep `RequestsConnectionError` whole even
though `SSLError` includes certificate failures that won't recover: a wasted
retry costs seconds, while failing fast on a handshake blip can throw away a
long paginated pull. Let only 429 and 5xx reach the predicate as `HTTPError`;
raise other 4xx as a non-retried error first, or a 401/404 burns every attempt
(`overgrad/resources.py` `_request`). The `tableau` sign-in path is the
exception: `tableauserverclient` raises its own errors, not
`requests.HTTPError`, so its predicate is
`(RequestsConnectionError, Timeout, InternalServerError, StaleSessionError)`
(`InternalServerError` wraps a 5xx) and it fails fast on `FailedSignInError`
(401) / `ServerResponseError` (other 4xx) — do not "restore" `HTTPError` there.
For runtime-parameterized retry loops (e.g. `with_powerschool_retry`), use
`tenacity.Retrying` — a manual `for attempt in range(...)` has no backoff. Avoid
broad base classes whose subclasses include deterministic config errors (e.g.
`paramiko.ssh_exception.SSHException` covers `IncompatiblePeer`,
`BadHostKeyException`, `BadAuthenticationType`). List transient subclasses
explicitly.

**Don't `log.exception` inside retry-wrapped helpers**. GCP Error Reporting
files groups at ERROR severity, so logging a traceback inside a context manager
/ helper that's called from a retry loop creates false-positive error groups for
transient failures the retry layer recovers from. Let the retry wrapper log
intermediate attempts at WARNING; Dagster logs unrecovered failures at the run
level.

**BigQuery `Client.get_table()`**: defaults are `retry=DEFAULT_RETRY` (600s
deadline) + `timeout=None`. In sensors, bound both:
`retry=DEFAULT_RETRY.with_deadline(N), timeout=M`. `with_deadline()` returns a
new Retry (DEFAULT_RETRY is immutable). `Client.list_tables()` items lack
`modified` — the only batch-mtime path is `INFORMATION_SCHEMA.TABLES`, which is
billed (10 MB min/query) while `tables.get` is free metadata.

## Development Commands

```bash
# Prepare and package a dbt project (required before running dbt assets)
uv run dagster-dbt project prepare-and-package --file src/teamster/code_locations/kipptaf/__init__.py
```

In the codespace, importing a district `definitions.py` first needs the dbt
manifest (`dagster-dbt project prepare-and-package`, above). With the manifest,
`kippnewark` and `kippcamden` import cleanly. `kipptaf.definitions` AND
`kippmiami.definitions` fail at module load: kipptaf on the Illuminate/Zendesk
dlt credential specs, kippmiami on the Focus dlt spec
(`resolve_configuration(ConnectionStringCredentials(), sections=("FOCUS_DB",))`
in `dlt/focus/assets.py`) — both call the credential resolver eagerly (unset in
the codespace). For a change to either, `py_compile` the edited files and import
the affected submodule alone (e.g.
`import teamster.code_locations.kipptaf.finalsite` or
`teamster.code_locations.kippmiami.extracts`), not the `definitions` module.

`tests/test_dagster_definitions.py` fails all 6 in a FRESH worktree — run
`prepare-and-package` for all 5 locations first or each dies on a missing
`target/manifest.json`. The pytest failure is a bare
`subprocess.CalledProcessError` that hides the cause; re-run
`uv run dagster definitions validate -m <module>` directly to see it.

Importing a kipptaf **asset submodule** (e.g.
`teamster.code_locations.kipptaf.google.directory.assets`) transitively imports
`kipptaf.dbt` and needs the dbt manifest — absent in a fresh worktree, so a unit
test importing it errors at collection (`FileNotFoundError: .../manifest.json`).
Put unit-testable pure helpers in `libraries/` (imports cleanly), not a
code-location asset module.
