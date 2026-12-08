# CLAUDE.md — `src/cube/`

Cube semantic layer. BigQuery driver; cubes read from `kipptaf_marts` tables
produced by [`src/dbt/kipptaf/`](../dbt/kipptaf/). Setup, env vars, and Cube
Cloud deployment: [`docs/guides/cube.md`](../../docs/guides/cube.md).

Authoring conventions, view access policies, and the `cube.js` security model
load from `.claude/rules/cube-authoring.md` on the first read of a model file or
`cube.js`. Local testing, row-level-security verification, diagnostics, and
spend profiling: invoke the `cube-ops` skill.

## Layout

```text
src/cube/
  cube.js                   # Auth, group resolution, sql-user gating
  package.json              # Cube server + bigquery driver + googleapis
  .env.example              # Hook-blocked for Claude — but its local values are
                            # documented verbatim in docs/guides/cube.md, so read
                            # them there instead of asking the user to paste
  access.js                 # Pure access + emulation logic (unit-tested)
  access.test.js            # node --test
  identity.js               # Identity read; dataset is an argument
  identity.test.js          # node --test — fake BigQuery client
  identity.live.test.js     # Opt-in: resolve emails against a zz_ dev copy
                            # (skipped unless CUBE_LIVE_ACCESS_DATASET is set)
  cube.test.js              # node --test — hook tests, CUBE_GROUP_MAP-stubbed
  model/
    cubes/
      <domain>/<name>.yml   # Fact and dim cubes — private at cube level
      conformed/            # Shared dims joined from multiple fact cubes
    views/
      <domain>/<name>.yml   # Analyst-facing views — the only public surface
```

One cube or view per file. New cubes go under `cubes/<domain>/`; cross-domain
shared dims (dates, regions, locations, terms, school_calendars) go in
`cubes/conformed/`.

## MCP access (cube)

The `cube` MCP wraps Cube Cloud's REST API. Auth path that works:

- Mint HS256 JWT locally per request from `CUBE_API_SECRET` (1P:
  `op://Data Team/Cube Cloud REST API/credential`).
- The **entire JWT payload is `securityContext`** — top-level `email` claim
  flows into `cube.js`'s `checkAuth`, which resolves it via `resolveAccess` into
  the enriched `securityContext` every view's `access_policy` reads. Not nested
  under `u`/`securityContext`/`userContext`.
- `Authorization` header is raw token — **no `Bearer` prefix** (Cube Cloud
  Metadata API exception per docs is a footnote, not the norm).
- Cube Cloud "Personal Core Data API Token" (PAT) returns 403 against `/meta`
  even with the right format — labeled "for SQL API connections" and behaves
  that way. JWT-from-secret is the only reliable path.
- Cube SQL API `SET sql_user TO '...'` lasts only for its connection, and a
  stateless tool call opens a fresh one. REST is the right abstraction for
  stateless tool calls.

## Operational notes

- **Never use the Cube Playground Models tab.** It overwrites YAML in
  `model/cubes/` and `model/views/` with auto-generated content, discarding
  hand-authored definitions.
- **No manual deploy command.** Production redeploys are triggered by merges to
  `main` in Cube Cloud; do not propose a deploy step.
