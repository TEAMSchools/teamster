# CLAUDE.md — `teamster/libraries/google/`

Google Workspace integrations. Five separate sub-libraries, each with distinct
responsibilities:

## `bigquery/`

`ops.py` with `bigquery_get_table_op` and `bigquery_query_op`, which run
BigQuery operations and return row dicts. Used in extract pipelines.

## `directory/`

Google Admin SDK Directory API integration for user and group management.

**`resources.py`** (`GoogleDirectoryResource`): Authenticates as the service
account itself, with no domain-wide delegation: the agent service account holds
its own custom Workspace admin roles. Do not add a `subject` back; delegation
lets the service account act as any user, Super Admins included. A key file must
belong to that same service account; any other account's key gets 403s. Provides
batch methods: `batch_insert_users()`, `batch_update_users()`,
`batch_insert_members()`, `batch_insert_role_assignments()`.

`batch_insert_members()` calls the Cloud Identity Groups API
(`groups.memberships.create`), not Directory `members.insert`. The service
account is a Manager of each student group, so it needs no Groups > Update admin
privilege. A new target group needs the service account added as its Manager
first, or every add to it fails. Cloud Identity cannot set a member's
`deliverySetting` (it is read-only), so new members get the group's default mail
delivery; the student groups restrict who can post instead. Batches built from
that client go through `_execute_batch_with_retry(service=self._identity)`; a
batch must come from the same root client as its requests.

**Retry pattern**: All `.execute()` calls (both `_list` and batch methods) are
wrapped via the module-level `_retryable_execute(request)` factory +
`_backoff(fn)`, which retries `_TransientHttpError` 6 times with delays of 1, 2,
4, 8, 16, 32s (63s total, enough to outlast a per-minute 429). Do not call
`dagster.backoff` directly: its defaults give up after 1.5s. Never use bare
`errors.HttpError` — 4xx client errors must not be retried. Transient codes:
`{429, 500, 502, 503, 504}`.

**Batch sub-request retry**: `BatchHttpRequest.execute()` never raises for an
individual sub-request failure — it delivers the error to the `callback`, so the
`backoff` wrapper alone only retries a failure of the whole batch envelope, not
a per-sub-request 5xx. All four batch methods route through
`_execute_batch_with_retry`, which re-submits only the transiently-failed
(429/5xx) sub-requests in follow-up batches (bounded by `_MAX_BATCH_ATTEMPTS`);
already-succeeded sub-requests are not re-sent (re-sending would 409).

**`batch_insert_users` and `batch_update_users` return `list[dict]`**
(`{"primaryEmail", "error"}`), NOT `list[str]` like the other two batch methods
— the dict form keeps the user payload (which includes the password hash on
create and update rows alike) out of logs and asset-check metadata. The create
asset additionally needs the failed emails to skip group membership for
uncreated users (via `members_for_created_users`).

**409 conflict handling**: 409 is deliberately excluded from
`_TRANSIENT_HTTP_CODES`, so no batch method retries one. Read the `reason` code
before assuming what a 409 means — `duplicate` ("entity already exists") is
permanent, `conflict` ("conflicting requests, please try again") is Google
serializing two writes against one resource and is transient. User update 409s
are retried individually via `_retry_update_user()` after a 1-second cooldown.

**Role assignment batches are serialized per org unit**: the Directory API
serializes writes against a single org unit, so two `roleAssignments.insert`
sub-requests scoped to the same org unit inside one batch race and one returns
409 `conflict` — which nothing retries, so it fails the `zero_api_errors` check.
`_batch_by_distinct_org_unit` deals at most one item per org unit into each
batch, and batches run sequentially, so two writes to one org unit are never in
flight together. The batch count therefore equals the largest single org unit's
row count, NOT `len(rows) / size`.

**Batch callback signature**: Google's batch executor calls
`callback(id, response, exception)` with exactly one of `response`/`exception`
as `None`. Type both as `X | None`.

**Unit testing**: To mock the API without live credentials, set
`resource._resource = MagicMock()` (`resource._identity` for members) and target
`mock_resource.<api>.return_value.list.return_value.execute`. Patch
`dagster._utils.backoff.time.sleep` to suppress retry delays in `_list`. To test
batch methods, set `mock_api.new_batch_http_request.side_effect` to a factory
that captures the `callback` kwarg and calls it inside `execute()` — see
`_make_batch_side_effect()` in
`tests/resources/test_resource_google_directory.py`. Patch
`teamster.libraries.google.directory.resources.time.sleep` (not the backoff
path) to suppress inter-batch delays.

**Empty-page responses**: Some API endpoints return `{}` instead of
`{"users": []}` for pages with no items. Use `response.get(key, [])`, not
`response[key]`.

**`groups.list` and `members.list` cap `maxResults` at 200, but their discovery
entries carry no `maximum` key** — `googleapiclient` does not validate, so the
resource-wide default of 500 reaches the server. Both need an explicit
`max_results` pop (`roles`=100 and `roleAssignments`=200 already have one).
`list_groups` is now capped; `list_members` is NOT — cap it when the `members`
asset is revived.

**Directory resolves a `groupKey` by alias and case-insensitively.** Validating
a constructed address against a staged mirror instead (the `groupKey` guard in
`rpt_google_directory__users_import`) narrows that, so the staging model
lowercases `email`; an alias-only address still resolves to null.

**`schema.py`**: Pydantic models (`User`, `OrgUnits`, `Role`, `RoleAssignment`,
`Group`, `Member`) mirroring the Google Directory API response shapes. Code
locations consume these via `py_avro_schema.generate()` to produce Avro schemas
for IO manager output.

**`ops.py`**: Legacy — use `kipptaf/google/directory/assets.py` instead.

## `drive/`

**`resources.py`** (`GoogleDriveResource`): Wraps the Drive API with a
`files_list_recursive()` helper that traverses folder trees. Used by
`couchdrop/sensors.py` to detect new files dropped in Couchdrop-managed Google
Drive folders.

**`new_batch_http_request` is only on the root service**, not on sub-resources
like `.files()`. `googleapiclient/discovery.py` attaches it via
`_set_dynamic_attr` only when `resourceDesc == rootDesc`. Keep both refs in
`setup_for_execution`: `_drive = discovery.build(...)` for batching,
`_service = self._drive.files()` for individual sub-requests.

Drive API methods targeting a specific file (`files.get`, `files.list`,
`files.create`, `files.update`, `files.copy`, `files.delete`) must pass
`supportsAllDrives=True` — without it, files in shared drives 404 even when ACL
grants access.

`files_list` retries through `request.execute(num_retries=N)`, not `tenacity`:
googleapiclient's built-in retry already limits itself to 5xx, 429, rate-limit
403s, and connection errors. `BatchHttpRequest.execute()` takes no
`num_retries`, so `get_modified_times` still does not retry.

## `forms/`

**`resources.py`** (`GoogleFormsResource`): Fetches Google Forms responses. Used
to ingest survey data as assets.

## `sheets/`

**`assets.py`** (`build_google_sheets_asset_spec()`): Produces an `AssetSpec`
(not a full asset) from a Google Sheets URL + range. The sheet ID is parsed from
the URL and stored in metadata.

**`sensors.py`** (`build_google_sheets_asset_sensor()`): Calls
`GoogleDriveResource.get_modified_times()` once per tick to batch
`files.get(fields=modifiedTime)` across all unique sheet IDs in a single Drive
`/batch` HTTP request. Emits `AssetMaterialization` events when a sheet's
modifiedTime has advanced past the last cursor value. Uses the `google_drive`
resource key — `gspread` is not used.
