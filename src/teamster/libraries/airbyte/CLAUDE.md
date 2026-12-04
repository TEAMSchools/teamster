# CLAUDE.md — `teamster/libraries/airbyte/`

Airbyte Cloud integration helper. Provides a schedule factory that triggers
Airbyte syncs on a cron schedule outside of Airbyte's built-in scheduler.

## File

**`schedules.py`** (`build_airbyte_start_sync_schedule()`): Creates a Dagster
schedule backed by a placeholder job. When the schedule fires, it calls
`airbyte.get_client().start_sync_job(connection_id)` directly via the Airbyte
Cloud workspace resource. Always returns `SkipReason` (no Dagster runs are
created; the sync is triggered as a side effect).

This pattern is used when Airbyte asset materialization is tracked externally
(via `dagster-airbyte` asset specs) but the sync trigger needs to be managed by
Dagster's scheduler.

## Operating

- Launching a `<code_location>__airbyte__sync_<name>` job syncs nothing: the job
  is the empty placeholder. Start a sync on demand by evaluating the schedule:
  `uv run pytest tests/schedules/test_schedules_airbyte.py::test_<name>_start_sync_schedule`.
- In a throwaway test, build the client with
  `AIRBYTE_CLOUD_RESOURCE.process_config_and_initialize().get_client()`. Calling
  `get_client()` on the unresolved resource sends unresolved `EnvVar`s and fails
  with a 401 that reads like a revoked credential.
- `AirbyteClient.get_jobs_for_connection(connection_id, created_after=...)`
  takes no `limit` and returns `AirbyteJob` records (`.id`, `.status`,
  `.rows_synced`), not dicts.

## Salesforce source (KIPP Forward)

The source authenticates with ClientCredentials through the `Airbyte` External
Client App in the KIPP Foundation org, running as a Salesforce Integration user.
The Foundation's Salesforce admins own the app and the user.

When a token is issued and `/services/oauth2/userinfo` accepts it, but every
data API (REST, Bulk, Tooling, SOAP) returns `INVALID_SESSION_ID`, check the Run
As user's profile first: Session Settings, "Session Security Level Required at
Login". High Assurance blocks client-credentials sessions, which cannot complete
MFA. Permission sets and API Access Control produce different symptoms.
