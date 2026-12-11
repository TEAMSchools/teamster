# Cube keyless BigQuery auth Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Cube code safe to run with no BigQuery key file: identity
reads can no longer be redirected at runtime, the dev-copy test moves into an
opt-in fixture, and the credentials warning knows about keyless auth.

**Architecture:** The identity read moves out of `cube.js` into a new
`identity.js` whose functions take the BigQuery client and the access-table
dataset as arguments. `cube.js` always passes `kipptaf_marts`; only the opt-in
live test passes a `zz_` dev copy. `CUBE_ACCESS_DATASET` and its gate are
deleted.

**Tech Stack:** Node (CommonJS), `node --test`, `@google-cloud/bigquery`.

**Spec:** `docs/superpowers/specs/2026-12-08-cube-keyless-bigquery-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/cbini/feat/claude-cube-keyless-bigquery`.
  Use `git -C <worktree>` and absolute paths on every call. Stage named files
  only.
- First, once: `npm ci` in `<worktree>/src/cube` (a fresh worktree has no
  `node_modules`). Test command: `npm test` in `<worktree>/src/cube`.
- `cube.js` exports stay exactly `driverFactory`, `contextToGroups`,
  `checkAuth`, `checkSqlAuth`, `canSwitchSqlUser`.
- Prod access dataset is the literal `kipptaf_marts`. `dim_locations` and
  `dim_staff_reporting_chain` are always read from `kipptaf_marts`.
- Dev dataset shape for the fixture: `^zz_[a-z0-9_]+$`.
- Keep honoring `CUBEJS_DB_BQ_CREDENTIALS` (base64 JSON) when set; otherwise ADC
  with `projectId` pinned to `CUBEJS_DB_BQ_PROJECT_ID`.
- Fail closed: any BigQuery error in `resolveAccess` still returns
  `access.buildSecurityContext(null, [])`.
- No PII in fixtures or commits: test emails are synthetic
  `*@apps.teamschools.org` strings, as the existing tests use.
- Commit messages end with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and say
  `Refs #6645`.

## Review Focus

1. `CUBE_ACCESS_DATASET=zz_x` left set on a deployment or in a local dotenv
   file: identity reads must still hit `kipptaf_marts`, with no override log.
   Pinned in Task 1.
2. A deployment with neither `CUBEJS_DB_BQ_CREDENTIALS` nor `GCP_POOL_AUDIENCE`:
   the fallback warning fires once and names both. Pinned in Task 2.
3. Transition state, key and `GCP_POOL_AUDIENCE` both set: key is used, no
   warning. Pinned in Task 2.
4. Fixture pointed at a non-`zz_` dataset (`kipptaf_marts`, another project's
   dataset): refuses before any BigQuery call. Pinned in Task 3.
5. Email with no row in the dev copy: default-deny context (`groups: []`), not a
   throw. Pinned in Task 1.

---

### Task 1: Extract `identity.js`, pin `cube.js` to prod, delete the override

**Files:**

- Create: `src/cube/identity.js`, `src/cube/identity.test.js`
- Modify: `src/cube/cube.js` (lines 10-42 override block; `loadUniverses`
  ~83-104; query body of `resolveAccess` ~168-236)
- Modify: `src/cube/access.js` (delete `resolveAccessDataset` and its comment
  block ~280-306, and its export at ~438)
- Modify: `src/cube/access.test.js` (delete the `resolveAccessDataset` block
  ~847-890)
- Test: `src/cube/cube.test.js`

**Interfaces:**

- Produces (`identity.js`, all exported):
  - `PROD_ACCESS_DATASET = "kipptaf_marts"`
  - `async loadUniverses(bq, accessDataset)` →
    `{ locations: [{ abbreviation, region_key }], deptGroups: string[] }`.
    Uncached. Locations from `kipptaf_marts.dim_locations`; dept groups
    `SELECT DISTINCT department_group FROM \`${accessDataset}.dim_staff_cube_access\`
    WHERE department_group IS NOT NULL`.
  - `async resolveIdentity(bq, email, universes, accessDataset)` → the
    `access.buildSecurityContext(...)` result, computed exactly as
    `resolveAccess` does today (same access-row query with `@email`, reporting
    chain from `kipptaf_marts`, the 2 `computeAllowedAbbreviations`, 2
    `unionAdditionalGrants`, 1 `computeAllowedDepartmentGroups`). Throws on a
    BigQuery error; does not catch or cache.
- `cube.js` keeps the client construction, the credentials warning, both caches
  (`loadUniverses` wrapper keeps `universeCache`), and the try/catch.

- [ ] **Step 1: Write failing tests in `identity.test.js`** with a fake `bq`
      whose `query(opts)` records `opts.query` and answers by substring as
      `stubBigQueryExports` in `cube.test.js` does.
  - `resolveIdentity: access row and department universe come from the given dataset; locations and reporting chain stay on kipptaf_marts`:
    call `loadUniverses(bq, "zz_dev_kipptaf_marts")` then `resolveIdentity` with
    the same dataset. Assert every recorded query naming `dim_staff_cube_access`
    contains `` `zz_dev_kipptaf_marts.dim_staff_cube_access` ``; every query
    naming `dim_locations` or `dim_staff_reporting_chain` contains
    `kipptaf_marts.` and not `zz_`.
  - `resolveIdentity: an email with no access row resolves to default-deny, not a throw`:
    fake returns `[[]]` for everything; assert result `deepEqual`
    `access.buildSecurityContext(null, [])`.
- [ ] **Step 2: Run `npm test`.** Expected: FAIL,
      `Cannot find module './identity'`.
- [ ] **Step 3: Implement `identity.js`** by moving the code, not rewriting it.
      Carry over the comments that explain the NULL `department_group` and the
      `additional_location_grants` union.
- [ ] **Step 4: Write the failing regression test in `cube.test.js`**, next to
      the ADC-fallback block, using `stubBigQueryExports` and `freshCubeModule`:
  - `resolveAccess: identity reads stay on kipptaf_marts even when CUBE_ACCESS_DATASET is set`:
    set `process.env.CUBE_ACCESS_DATASET = "zz_someone_kipptaf_marts"`, record
    queries, call `checkSqlAuth({}, "<synthetic>@apps.teamschools.org", "x")`.
    Assert at least one recorded query contains
    `kipptaf_marts.dim_staff_cube_access` and none contains `zz_`. Capture
    `console.warn` and assert no line contains `cube_access_dataset`. Delete the
    variable in `finally`.
- [ ] **Step 5: Run `npm test`.** Expected: the new test FAILS (queries hit
      `zz_someone_kipptaf_marts`).
- [ ] **Step 6: Rewire `cube.js`.** Delete `requestedAccessDataset`,
      `hasDeploymentCredentials`, `ACCESS_DATASET`, and both override log
      blocks. `loadUniverses(bq)` becomes a cache wrapper over
      `identity.loadUniverses(bq, identity.PROD_ACCESS_DATASET)`; the try body
      calls
      `identity.resolveIdentity(bq, email, universes, identity.PROD_ACCESS_DATASET)`.
      Delete `resolveAccessDataset` from `access.js` and its tests from
      `access.test.js`. Update the cube.js comment at ~line 70 that says cube.js
      owns the identity reads.
- [ ] **Step 7: Run `npm test`.** Expected: all pass, 0 failures. Then
      `rg -n "CUBE_ACCESS_DATASET|resolveAccessDataset|hasDeploymentCredentials" src/cube`
      returns only the new regression test.
- [ ] **Step 8: Commit** `identity.js`, `identity.test.js`, `cube.js`,
      `cube.test.js`, `access.js`, `access.test.js`:
      `refactor(cube): read identity from a fixed dataset, drop the CUBE_ACCESS_DATASET override`.

### Task 2: Keyless-aware credentials warning

**Files:**

- Modify: `src/cube/cube.js` (credentials block in `resolveAccess`, the comments
  above it that cite #4466/#4526)
- Test: `src/cube/cube.test.js` (ADC-fallback block ~428-560)

**Interfaces:**

- Consumes: Task 1's `cube.js` shape. No new exports.

- [ ] **Step 1: Update and add tests.**
  - In the 2 existing "unset" tests, also
    `delete process.env.GCP_POOL_AUDIENCE`.
  - In `the ADC-fallback warning is emitted once per process`, also assert
    `entry.message` includes `GCP_POOL_AUDIENCE` and `CUBEJS_DB_BQ_CREDENTIALS`.
  - New
    `resolveAccess: with GCP_POOL_AUDIENCE set and no key, no ADC-fallback warning is emitted`:
    `GCP_POOL_AUDIENCE = "//iam.googleapis.com/projects/0/locations/global/workloadIdentityPools/p/providers/p"`,
    key unset; assert captured warn lines `deepEqual []`; delete in `finally`.
  - New
    `resolveAccess: with both the key and GCP_POOL_AUDIENCE set, the key is used and no warning is emitted`:
    stub the BigQuery class to record its constructor options; assert
    `options.credentials.client_email === "test@example.iam.gserviceaccount.com"`
    and warn lines `deepEqual []`.
- [ ] **Step 2: Run `npm test`.** Expected: the message assertion and the
      `GCP_POOL_AUDIENCE` test FAIL.
- [ ] **Step 3: Implement.** Warn only when neither variable is set. Message:
      `"Neither CUBEJS_DB_BQ_CREDENTIALS nor GCP_POOL_AUDIENCE is set; identity reads are using ambient ADC. Expected locally. On a deployment, set GCP_POOL_AUDIENCE and GCP_SERVICE_ACCOUNT_EMAIL on THIS environment — branch environments do not inherit them."`
      Event name stays `cube_bq_credentials_fallback`. Rewrite the comment so it
      says keyless deployments rely on the ADC path (Cube writes a credential
      file the client library picks up) and the warning is a diagnostic only,
      gating nothing.
- [ ] **Step 4: Run `npm test`.** Expected: all pass.
- [ ] **Step 5: Commit** `cube.js`, `cube.test.js`:
      `fix(cube): treat GCP_POOL_AUDIENCE as configured BigQuery auth`.

### Task 3: Opt-in live fixture for a dev copy of the access table

**Files:**

- Create: `src/cube/identity.live.test.js`

**Interfaces:**

- Consumes: `identity.loadUniverses`, `identity.resolveIdentity` (Task 1).
- Inputs (test-only, read by nothing else): `CUBE_LIVE_ACCESS_DATASET`,
  `CUBE_LIVE_EMAILS` (comma-separated).

- [ ] **Step 1: Write the fixture.** One
      `test("live: resolve emails against a dev copy of dim_staff_cube_access", { skip }, ...)`
      where `skip` is a string naming both variables when
      `CUBE_LIVE_ACCESS_DATASET` is unset. In the body, before constructing any
      client: assert the dataset matches `^zz_[a-z0-9_]+$` and that
      `CUBE_LIVE_EMAILS` is non-empty, with messages that say what to set. Then
      `new BigQuery({ projectId: "teamster-332318" })` (ADC), load universes
      from the dev dataset, and for each email `console.log` one JSON line
      `{ email, groups, ...the allowed_* arrays and scope fields of the context }`.
      Add a header comment: run locally on ADC, never in CI, how to invoke.
- [ ] **Step 2: Verify the skip.** `npm test` passes, and its output lists the
      live test as skipped.
- [ ] **Step 3: Verify the refusal.**
      `CUBE_LIVE_ACCESS_DATASET=kipptaf_marts CUBE_LIVE_EMAILS=x@apps.teamschools.org node --test identity.live.test.js`
      (cwd `src/cube`). Expected: 1 failure whose message names the `zz_`
      requirement, and no BigQuery error in the output.
- [ ] **Step 4: Commit** `identity.live.test.js`:
      `test(cube): opt-in live fixture for a dev copy of dim_staff_cube_access`.

### Task 4: Published guide and conventions

**Files:**

- Modify: `docs/guides/cube.md`
  - ~line 111: branch environments need the BigQuery connection variables
    (`GCP_POOL_AUDIENCE`, `GCP_SERVICE_ACCOUNT_EMAIL`) set on that environment.
  - ~lines 255-272, "Testing a change to `dim_staff_cube_access` itself":
    replace the `CUBE_ACCESS_DATASET` instructions with the Task 3 fixture:
    build the mart into your dev schema, then the exact `node --test` command
    with both variables. Say it checks the resolved scope, not view queries, and
    that view-policy changes are tested against the prod table.
  - "Cube Cloud One-Time Setup" step 5 and 6 (~805-840): replace
    `CUBEJS_DB_BQ_CREDENTIALS` with the keyless setup from the spec's
    _Configuration_ section (pool, provider with the exact-subject condition,
    `workloadIdentityUser` binding, self `serviceAccountTokenCreator`, OIDC
    token config with the component subject format, the 2 `GCP_*` variables).
    Use placeholders `<PROJECT_NUMBER>` and `<DEPLOYMENT_ID>` in the guide, not
    this tenant's values. Step 7: add that export-link signing needs
    `GCP_SERVICE_ACCOUNT_EMAIL` and the self `serviceAccountTokenCreator` grant.
- Modify: `.claude/rules/cube-authoring.md` ~line 293: `identity.js` owns the
  identity read and takes the dataset as an argument; `cube.js` owns the client,
  caching, and the auth hooks.
- Modify: `src/cube/CLAUDE.md` layout block: add `identity.js`,
  `identity.test.js`, `identity.live.test.js` with one-line purposes.

- [ ] **Step 1: Make the edits.** Read the worktree copy of each file first.
- [ ] **Step 2: Sweep.**
      `rg -n "CUBE_ACCESS_DATASET|CUBEJS_DB_BQ_CREDENTIALS|resolveAccessDataset|cube_access_dataset" docs .claude src/cube --glob '!node_modules' --glob '!docs/superpowers/**'`.
      Expected: only `cube.js`/`cube.test.js` credential handling and the Task 1
      regression test. Fix any other hit.
- [ ] **Step 3: Lint.** From the worktree:
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix docs/guides/cube.md .claude/rules/cube-authoring.md src/cube/CLAUDE.md </dev/null`.
      Expected: no issues other than formatting (the commit hook formats).
- [ ] **Step 4: Run**
      `uv run pytest tests/cube/test_cube_schema.py 2>&1 | tail -n 5` from the
      worktree. Expected: pass, no skips from a missing `node_modules`.
- [ ] **Step 5: Commit** the 3 files:
      `docs(cube): document keyless BigQuery auth and the identity fixture`.
