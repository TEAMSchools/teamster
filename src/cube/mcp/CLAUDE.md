# CLAUDE.md — `src/cube/mcp/`

Custom MCP server wrapping Cube Cloud's REST API. Deployed to Cloud Run
(`teamster-mcp` GCP project) and reached by `claude.ai` Custom Connectors and by
data-team Codespaces via `npx mcp-remote`.

## Files

- `server.py` — `MCPServer` (mcp SDK's `mcp.server.mcpserver`, PEP 723 inline
  deps). Tools: `meta`, `load`, `sql`, `dry_run`, `cubesql`, `convert_query`,
  `graphql_to_json`. Every read-only Cube REST endpoint has one; the excluded
  ones and why are in
  `docs/superpowers/specs/2026-10-15-cube-mcp-rest-coverage-design.md`.
- `Dockerfile` — Python 3.14-slim; bare `python` entrypoint (uv installs PEP 723
  deps at build time).

## Transport modes

- `TRANSPORT=stdio` (default) — for dev iteration via
  `scripts/cube-rest-mcp-launch.sh`. Email resolution: `CUBE_USER_EMAIL`
  environment variable → cache file at `~/.config/teamster/cube-user-email` → a
  `MissingUserEmailError` that names both.
- `TRANSPORT=http` — Cloud Run runtime. Requires `AUTHKIT_DOMAIN` and
  `PUBLIC_URL`. Email resolution: verified `email` claim on the
  `CubeAccessToken` returned by `JWKSTokenVerifier`.

## When to edit

- Tool descriptions or the `MCPServer` `instructions=` string: edit `server.py`.
  Redeploy is required for changes to reach `claude.ai` users. **Put
  load-bearing model guidance in the per-tool docstrings, not `instructions=`**
  — the `instructions=` block is dropped by the claude.ai connector and
  truncated in Claude Code, whereas tool descriptions reach the model on every
  surface. Keep `instructions=` to a slim orientation.
- Tool surface changes (add/remove tools): edit `server.py` and add tests in
  `tests/cube/test_mcp_server.py`.
- Validate that an `instructions=`/tool change actually helps the model with the
  `eval/` harness (model-in-the-loop, scored). Its Claude-Agent-SDK runner
  (`run_eval_cc.py`, subscription auth) MUST be hermetic — `tools=[]`,
  `strict_mcp_config=True`, `setting_sources=[]`, custom `system_prompt`.
  Without these the agent leaks into Bash/ToolSearch and the live
  `mcp__claude_ai_Cube__*` connector (`allowed_tools` is permission-only, not an
  availability gate). See `eval/README.md`.
- A field in the call record: each tool call logs 2 lines. Edit
  `CALL_RECORD_FIELDS` (event `cube_mcp_call`, built by
  `_CallRecord.call_row()`) or `CALL_TEXT_FIELDS` (event `cube_mcp_call_text`,
  built by `text_row()`) in `server.py`. `tests/cube/test_mcp_server.py` pins
  the logged keys to each tuple. dbt staging model `stg_cube__mcp_calls` must
  match `CALL_RECORD_FIELDS`, and `stg_cube__mcp_call_text` must match
  `CALL_TEXT_FIELDS`. Keep each field's JSON type fixed, with `null` for absent,
  never `""` or `[]`: the BigQuery sink drops an entry whose type disagrees with
  its column. Sink setup: `docs/guides/cube.md`, _MCP call record_.
- Container changes (Python version, system deps): edit `Dockerfile`.

## Local testing

Run the test suite:

```bash
uv run pytest tests/cube/ -v
```

Stdio mode (uses `CUBE_USER_EMAIL`):

```bash
bash scripts/cube-rest-mcp-launch.sh
```

HTTP mode local smoke (no real OAuth — just verifies the server boots):

```bash
docker build -t cube-mcp-local:dev -f src/cube/mcp/Dockerfile src/cube/mcp/
docker run --rm -p 8080:8080 \
  -e TRANSPORT=http \
  -e CUBE_REST_URL=... \
  -e CUBE_API_SECRET=... \
  -e AUTHKIT_DOMAIN=... \
  -e PUBLIC_URL=http://localhost:8080 \
  cube-mcp-local:dev
```

## Deploy

GitHub Actions workflow `.github/workflows/deploy-cube-mcp.yaml` builds and
deploys on push to `main` when `src/cube/mcp/**` changes. Target project:
`teamster-mcp`. Secrets: `cube-api-secret` in Secret Manager (referenced by the
Cloud Run service via `--set-secrets`).

- **`--min-instances=0`** when the server is stateless. The `=1` pin only pays
  off when there's in-memory session state to preserve across idle periods.
- **Cloud Run request timeout defaults to 300s** (no `--timeout` set). It
  governs the underlying connection; the tool budget is below.
- **After a deploy that changes tool signatures or descriptions, refresh the
  connector's tool list on the client.** claude.ai Custom Connector sessions
  cache the tool list and keep serving the old schema indefinitely — a new
  parameter or an edited description is invisible to the model until the user
  reconnects / refreshes the connector (settings → the cube connector). The
  server has the change immediately; the client does not.

## MCP SDK gotchas

- **Raise `ToolError` for any failure the caller should read.** The SDK replaces
  every other exception's text with "Error executing tool <name>", so a
  `RuntimeError` from Cube hides the reason from the model. Keep `RuntimeError`
  for real crashes, such as a startup misconfiguration.
- **Verified bearer-token claims** live behind `get_access_token()` from
  `mcp.server.auth.middleware.auth_context`. `ctx.request_context.user` does not
  exist on `Context`.
- **SDK 2.0 (`mcp>=2.0`) renamed `FastMCP` → `MCPServer` and moved it from
  `mcp.server.fastmcp` to `mcp.server.mcpserver`.** `Context` moved with it.
  `mcp.server.auth.*` and `mcp.types` imports are unaffected by the rename.
- **`host` / `port` / `stateless_http` moved from constructor kwargs to `run()`
  kwargs** in SDK 2.0 (the reverse of SDK 1.x, where they were constructor-only
  and read back via `mcp.settings.host`/`.port`). `mcp.settings` no longer
  carries them at all — pass them to
  `mcp.run(transport="streamable-http", host=..., port=..., stateless_http=...)`
  and don't try to introspect them off the server object afterward.
- **Mark every tool `annotations=READ_ONLY`.** An unmarked tool defaults to
  `readOnlyHint=false` and `destructiveHint=true` in the MCP spec, so clients
  treat it as one that writes.
- **A token's `aud` reaches the SDK through `AccessToken.resource`.**
  `JWKSTokenVerifier` copies it there. With `validate_token_resource=True` the
  SDK refuses a token whose resource is not `PUBLIC_URL`; every app in the
  WorkOS environment shares the issuer and signing key, so that check is the
  only thing that tells our tokens apart. The flag is `False` and the verifier
  logs `is not PUBLIC_URL` for each mismatch until #6784 confirms real tokens
  carry the right `aud`.
- **`lifespan=` with `stateless_http=True` is safe in SDK 2.0**, because the
  lifespan is entered once per manager. `_lifespan()` creates and closes the
  httpx client. `lifespan=` is still a constructor kwarg.
- **`PyJWKClient` defaults are uncached** (`cache_keys=False`, `lifespan=300`).
  For hot-path verifiers pass `cache_keys=True, lifespan=3600`.
- **Total tool wall-clock must stay under 60s** (Claude Code default per-tool
  timeout). httpx timeout + polling-loop deadline both fit inside that budget.
- **`stateless_http=True`** on `mcp.run(transport="streamable-http", ...)` for
  any multi-instance Cloud Run deploy. `StreamableHTTPSessionManager` holds
  session state per-instance, so rollovers return 404 "Session not found".
  Stateless mode disables subscriptions, progress, sampling, and elicitation —
  this server uses none.

## Cube REST quirks

- `/load` and `/dry-run` take POST with a JSON body. `sql` uses GET (the method
  proven against Cube Cloud) with `query` as a JSON-string param; adding
  `format=sql` makes `query` a SQL API string instead of a query object.
- `/cubesql` returns newline-delimited JSON (schema line, then `data` chunks),
  not one object; `_request(raw=True)` returns the text for
  `_parse_cubesql_stream`.
- `/graphql-to-json` answers a parse error with HTTP 200 and
  `{"jsonQuery": null}`.
- `/sql`'s `canUseTransformedQuery` is dev/Playground-only in the gateway
  (`getSqlQueriesInternal`); do not build on it. `/dry-run` always returns that
  data as `transformedQueries`.

## WorkOS quirks

- Staging (`environment_01KRKXNKQ43HDNS42FZQB91AQ3`, a sandbox environment) is
  the live AuthKit environment for this server and for staff apps. Production
  was never activated: it has no billing, no Google provider, and no JWT
  template, so an app created there cannot sign anyone in. Read and change
  Staging unless the user says production has been turned on.
- Two token kinds, two issuers. The OAuth tokens this server verifies come from
  the AuthKit domain (`AUTHKIT_DOMAIN`). An app's sign-in session tokens carry
  `iss` = `https://api.workos.com/user_management/<default app client id>` and
  verify against `https://api.workos.com/sso/jwks/<default app client id>`. Both
  are shared by every app in the environment, so never build the issuer from an
  app's own client id; the `client_id` claim names the app.
- Staging allows Google sign-in only. Its Google OAuth client lives in
  `teamster-mcp` with audience Internal, which limits sign-in to KTAF Workspace
  accounts (every domain in the Workspace, `kippmiami.org` included).
  Re-enabling password or another provider lets non-staff accounts get tokens.
  The audience is readable only in the GCP console (Google Auth Platform →
  Audience); the `gcloud iap oauth-brands` API is shut down.
- Access tokens omit `email` by default. Add a JWT template at Authentication →
  Features → JWT Template: `{"email": "{{ user.email }}"}`. The environment has
  one template shared by every application, so another app's claims get merged
  in beside `email`, never replace it.
- DCR/CIMD lives at Connect → Configuration → MCP Auth (tenant-wide toggle), not
  per-application. The advertised `registration_endpoint` returns
  `dynamic_client_registration_disabled` until the toggle is on.
- Google OAuth provider is under Authentication → Providers (Authentication →
  Connections is enterprise SSO).
- MCP resource indicators (RFC 8707) live at Connect → Configuration → MCP
  resource indicators. This server's `PUBLIC_URL` must be listed there. Once
  audience enforcement is on (#6784), the server refuses any token whose `aud`
  is not that URL, so a missing or changed entry locks every user out.
