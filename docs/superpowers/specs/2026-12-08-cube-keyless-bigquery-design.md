# Cube keyless BigQuery auth — design

Refs [#6645](https://github.com/TEAMSchools/teamster/issues/6645).

## Why

Cube Cloud reads BigQuery with a service account key file. Anyone holding a copy
can read the warehouse from any computer, which is how the December 2026 Cube
Cloud incident exposed our data. Cube's Enterprise plan supports keyless auth:
Google trusts the prod Cube deployment's own signed identity, so there is no key
to leak.

## Goals

- No key variable on any Cube deployment; the old keys are deleted.
- Only the prod deployment's `cube_api` component can act as the Cube service
  account. The sandbox deployment gets nothing.
- Every view, row-level access, and pre-aggregation builds keep working.

## Non-goals and anti-goals

- Not changing who holds Cube Cloud admin or developer rights.
- Anti-goal: a live deployment that can be pointed at a developer-writable
  identity table. Removing the key must not reopen that.

## Constraints

- `CUBE_ACCESS_DATASET` today lets identity reads target a `zz_` dev copy of
  `dim_staff_cube_access`, and the key's presence is what keeps it off on a
  deployment (`access.resolveAccessDataset`). Removing the key without changing
  this would honor the override in prod.
- Pre-aggregation builds use the `teamster-cube-exports` export bucket. The
  BigQuery driver signs the export links with `getSignedUrl`. With a keyless
  credential that impersonates a service account, `google-auth-library` signs
  through the IAM `signBlob` API, so:
  - `GCP_SERVICE_ACCOUNT_EMAIL` must be set (direct federation has no email and
    signing throws `Cannot sign data without client_email`);
  - the service account needs `iam.serviceAccounts.signBlob` on itself.
- Cube Store uses Cube-managed storage (CSPS off), so no `cube_store` binding.
- IAM and Cube Cloud settings changes run in the user's terminal or the Cube
  Cloud UI, not by Claude.

## Approaches

| Approach                                                | Trade-off                                                                                                                             |
| ------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| A. Gate the override on key OR `GCP_POOL_AUDIENCE`      | One line; keeps end-to-end local testing; still a runtime gate that must stay right and stays tied to which credential setting is set |
| B. Delete the override                                  | Smallest; no way to test an access-table change before prod                                                                           |
| **C. Replace the override with an opt-in test fixture** | No runtime redirect exists to guard; tests a table change up to the resolved security context, not through the running server         |

Chosen: C. It removes the risk instead of guarding it, and keyless auth no
longer needs to know about it. View access policies read only the resolved
context, and a policy change is tested locally against the prod table, which
needs no override.

## Design

### Code (`src/cube/`)

- Move the identity read (the `dim_staff_cube_access` lookup, the reporting
  chain lookup, and the scope computation that turns them into a security
  context) out of `resolveAccess` into a new module that takes the BigQuery
  client, the email, the location and department universes, and the access-table
  dataset as arguments. `cube.js` keeps caching, the BigQuery client, and the
  two auth hooks, and always passes `kipptaf_marts`. Its exports stay the 5 the
  authoring rule names.
- Delete `CUBE_ACCESS_DATASET`, `resolveAccessDataset`, the
  `cube_access_dataset_override` / `cube_access_dataset_ignored` log lines, and
  their tests.
- New opt-in live test: skipped unless a dev dataset (must match
  `^zz_[a-z0-9_]+$`) and test emails are given. Runs locally on ADC, calls the
  new module with the dev dataset, and prints each email's resolved context.
  Never runs in CI.
- The ADC-fallback warning fires only when neither `CUBEJS_DB_BQ_CREDENTIALS`
  nor `GCP_POOL_AUDIENCE` is set, and its message names the keyless variables.
  This is a log line only; it gates nothing.
- Keep honoring `CUBEJS_DB_BQ_CREDENTIALS` when set, matching the BigQuery
  driver, so the code merges before the key comes off.

### Published guide (`docs/guides/cube.md`)

- Setup: replace the key variable with the keyless steps (pool, provider pinned
  to the prod deployment, `workloadIdentityUser` binding on the `cube_api`
  subject, self `serviceAccountTokenCreator`, token config with the component
  subject format, `GCP_POOL_AUDIENCE` and `GCP_SERVICE_ACCOUNT_EMAIL`).
- Replace the `CUBE_ACCESS_DATASET` section with how to run the fixture.
- Staging environments: they need the 2 `GCP_*` variables set, not a key.

### Rollout (user-run, after merge unless noted)

1. Any time: in Cube Cloud, turn off "Allow direct commits" and "Allow merging"
   on the production branch, so every change goes through GitHub review.
2. Merge this PR. Safe with the key still set.
3. Run the IAM commands (drafted for the user once the prod deployment id and
   project number are known).
4. In Cube Cloud: add the GCP token config with audience equal to the provider
   path and subject format
   `cube:deployment:{deployment_id}:component:{component}`; wait for it to
   propagate (up to 1 hour); set the 2 `GCP_*` variables.
5. Remove `CUBEJS_DB_BQ_CREDENTIALS` from prod. Run 1 query per view, check a
   scoped viewer's row-level access, and run 1 pre-aggregation build.
6. Remove the key from the sandbox and any staging environment, then delete the
   service account keys in Google Cloud. Close #6645.

### Configuration

The prod deployment id is `1` (from the Admin → Deployments list). The service
account is the one Cube uses today,
`cube-cloud@teamster-332318.iam.gserviceaccount.com`; it keeps its current data
roles.

Google Cloud (rollout step 3), run by the user:

```bash
project_id=teamster-332318
project_number=624231820004
deployment_id=1
sa=cube-cloud@teamster-332318.iam.gserviceaccount.com
subject="cube:deployment:${deployment_id}:component:cube_api"

gcloud iam workload-identity-pools create cube-pool \
  --project="${project_id}" --location=global \
  --display-name="Cube Cloud"

# Provider accepts only the prod deployment's cube_api token. No
# --allowed-audiences: the default audience is the provider's own resource
# name, which is what GCP_POOL_AUDIENCE carries.
gcloud iam workload-identity-pools providers create-oidc cube \
  --project="${project_id}" --location=global \
  --workload-identity-pool=cube-pool \
  --issuer-uri="https://kipptaf.cubecloud.dev" \
  --attribute-mapping="google.subject=assertion.sub,attribute.issuer=assertion.iss" \
  --attribute-condition="assertion.sub == '${subject}'"

# Only that subject may act as the service account.
gcloud iam service-accounts add-iam-policy-binding "${sa}" \
  --project="${project_id}" \
  --role=roles/iam.workloadIdentityUser \
  --member="principal://iam.googleapis.com/projects/${project_number}/locations/global/workloadIdentityPools/cube-pool/subject/${subject}"

# Lets the service account sign export-bucket links without a key.
gcloud iam service-accounts add-iam-policy-binding "${sa}" \
  --project="${project_id}" \
  --role=roles/iam.serviceAccountTokenCreator \
  --member="serviceAccount:${sa}"
```

Cube Cloud (rollout step 4):

- Admin → OIDC: add a GCP token config.
  - Audience:
    `//iam.googleapis.com/projects/624231820004/locations/global/workloadIdentityPools/cube-pool/providers/cube`
  - Subject claim format:
    `cube:deployment:{deployment_id}:component:{component}`
- Prod deployment → Settings → Environment variables: add `GCP_POOL_AUDIENCE`
  (same value as the audience, character for character) and
  `GCP_SERVICE_ACCOUNT_EMAIL=cube-cloud@teamster-332318.iam.gserviceaccount.com`.
  Keep `CUBEJS_DB_TYPE`, `CUBEJS_DB_BQ_PROJECT_ID`, and both
  `CUBEJS_DB_EXPORT_BUCKET*` variables. Remove `CUBEJS_DB_BQ_CREDENTIALS` in
  step 5, not here.

Key cleanup (rollout step 6), run by the user:

```bash
gcloud iam service-accounts keys list --iam-account="${sa}" --managed-by=user
gcloud iam service-accounts keys delete <KEY_ID> --iam-account="${sa}"
```

Failure signatures to expect if a piece is wrong: `invalid_grant` (audience
mismatch), `attribute condition ... evaluated to false` (wrong deployment id or
subject format not yet propagated), `iam.serviceAccounts.getAccessToken denied`
(missing `workloadIdentityUser` binding), and a `signBlob` permission error on a
pre-aggregation build (missing `serviceAccountTokenCreator`).

## Left to the builder

- Module and test file names, and how the fixture takes its inputs.
- Whether the fixture asserts expected groups or only prints the context.

## Revision 2026-12-08: sandbox deployment goes keyless too

The sandbox deployment (`teamster-cube-sandbox`, Cube deployment id `35`) reads
BigQuery as its own service account in its own project, so removing its key
(rollout step 6) would cut it off. It gets the same keyless setup, kept fully
separate from prod: its own pool and provider in its own project, pinned to its
own deployment, bound to its own service account. Neither deployment's trust
settings admit the other.

Google Cloud, run by the user before rollout step 6:

```bash
project_id=teamster-cube-sandbox
project_number=339419231494
deployment_id=35
sa=cube-cloud-sandbox@teamster-cube-sandbox.iam.gserviceaccount.com
subject="cube:deployment:${deployment_id}:component:cube_api"

gcloud iam workload-identity-pools create cube-pool \
  --project="${project_id}" --location=global \
  --display-name="Cube Cloud sandbox"

gcloud iam workload-identity-pools providers create-oidc cube \
  --project="${project_id}" --location=global \
  --workload-identity-pool=cube-pool \
  --issuer-uri="https://kipptaf.cubecloud.dev" \
  --attribute-mapping="google.subject=assertion.sub,attribute.issuer=assertion.iss" \
  --attribute-condition="assertion.sub == '${subject}'"

gcloud iam service-accounts add-iam-policy-binding "${sa}" \
  --project="${project_id}" \
  --role=roles/iam.workloadIdentityUser \
  --member="principal://iam.googleapis.com/projects/${project_number}/locations/global/workloadIdentityPools/cube-pool/subject/${subject}"
```

No `serviceAccountTokenCreator` grant: the sandbox builds no pre-aggregations,
so it never signs export links.

Cube Cloud:

- Admin → OIDC: a second GCP token config. Audience:
  `//iam.googleapis.com/projects/339419231494/locations/global/workloadIdentityPools/cube-pool/providers/cube`.
  Same subject claim format as prod.
- Sandbox deployment → Settings → Environment variables: `GCP_POOL_AUDIENCE` set
  to that audience, and
  `GCP_SERVICE_ACCOUNT_EMAIL=cube-cloud-sandbox@teamster-cube-sandbox.iam.gserviceaccount.com`.
  Then test 1 sandbox query before removing the sandbox key.

Unverified: that Cube Cloud allows a second GCP token config, and that it picks
the config whose audience matches each deployment's `GCP_POOL_AUDIENCE`. If it
allows only one audience, both deployments must share the prod provider: widen
its condition to
`assertion.sub in ['cube:deployment:1:component:cube_api', 'cube:deployment:35:component:cube_api']`,
skip the sandbox pool, and bind the sandbox service account to the deployment
`35` subject in the prod pool
(`projects/624231820004/.../cube-pool/subject/...`). Each service account still
trusts only its own deployment's subject, so the sandbox still cannot act as the
prod account.

## Revision 2026-12-08 (rollout): the sandbox shares the prod provider

The fallback above is what shipped. Cube Cloud allows one GCP token config per
tenant; a second one has to be a custom config, which does not feed the Google
SDK. So both deployments present the prod audience. The prod provider's
condition admits the deployment `1` and `35` `cube_api` subjects, and each
service account is bound to its own subject only. The sandbox-project pool was
created, never used, and removed. The old keys on both accounts were disabled
after both deployments passed a query on keyless auth.
