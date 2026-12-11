# Cube MCP gotchas

**`cube` MCP path**: The `cube` MCP is served from Cloud Run (`teamster-mcp`
project) and reached as a `claude.ai` Custom Connector (and by data-team
Codespaces via `npx mcp-remote`) — there is no `cube` entry in the repo
`.mcp.json`. OAuth identity is verified by WorkOS AuthKit federating to Google
Workspace; no `CUBE_USER_EMAIL` env var is needed. First use opens a browser tab
for the OAuth flow; subsequent sessions use the refresh token silently.

Stdio dev mode (`scripts/cube-rest-mcp-launch.sh`) is retained for iterating on
`src/cube/mcp/server.py` itself. Dev-mode email resolution: `CUBE_USER_EMAIL`
environment variable → `~/.config/teamster/cube-user-email` cache file →
`ctx.elicit()` prompt. The VS Code extension swallows elicit prompts; in dev
mode, set `CUBE_USER_EMAIL` before launching or write the cache file with the
`# userEmail` system-context value.

**After a `CUBEJS_API_SECRET` rotation every tool call fails** (403, bad
signature), because the server signs each request's JWT with its own copy of
that secret. The user restores it in their terminal; the value never passes
through Claude:

1. Add the new value as a version of Secret Manager secret `cube-api-secret` in
   `teamster-mcp`. Pipe it in with `tr -d '\n'`: a trailing newline breaks every
   signature.
2. Force a new revision of Cloud Run service `cube-mcp` (`us-central1`), for
   example `gcloud run services update ... --update-labels=...`. Instances read
   `cube-api-secret:latest` only at startup.
3. Update the 1Password item `scripts/cube-rest-mcp-launch.sh` reads; only stdio
   dev mode uses it.
4. Verify with `meta(force_refresh=True)`; without it a cached catalog hides the
   failure.

A `CUBEJS_SQL_PASSWORD` rotation does not affect this server: every tool,
`cubesql` included, uses REST. It breaks SQL API clients (Superset), which need
the new password. WorkOS is independent of both secrets.
