# CLAUDE.md

## Never

- **Emit PII values** to git or GitHub — commits, PR comments, issues — or to
  scheduled-agent output, whose destination is not visible when you write it.
  Git history is permanent. Redact to `Student A` or column names first. The
  `#data_team` Slack channel, Asana, the terminal, and local scratch take
  unredacted values; for any other Slack channel, ask first. See _PII
  reference_.
- **Push to `main`.** Hand a main push to the user; do not retry. Editing and
  committing LOCAL `main` is allowed when the user asks.
- **Run a warehouse `DELETE`/`DROP` or a bulk `launch_multiple_runs`** unless
  the USER's own message names the operation and target ("delete rows where X
  from `dataset.table`"). Draft the statement and have them restate it or run it
  in their terminal. Warehouse DML/DDL always goes to the user's terminal: the
  BigQuery MCP is SELECT-only and `bq` credentials expire mid-session. Splitting
  a bulk launch into per-partition runs to dodge the classifier is not allowed;
  hand a partition-range backfill to the Dagster UI.
- **Touch a worktree through the main-checkout path.** Use `git -C <worktree>`
  and `/workspaces/teamster/.claude/worktrees/<branch>/<path>` on every call.
- **Run bare `python`, `dbt`, or `dagster`.** Always `uv run`.

## Read the nearest CLAUDE.md first

Read the relevant subdirectory CLAUDE.md before any work there (reading,
explaining, reviewing, or modifying). Project-wide conventions live here; domain
specifics live there.

Judging a proposed mart or domain `int_` in an issue, spec, or PR body opens no
model file, so the path-scoped dbt rules never load. Read
`.claude/rules/dbt-architecture.md` and `.claude/rules/dbt-marts.md` with the
Read tool before giving a verdict.

## Before you start

- Before writing a spec or plan: stop and ask the user whether to open a GitHub
  issue first. Do not write until they answer. Not required for quick fixes.
- Before creating a branch: ask worktree or branch switch. For a quick fix, also
  ask whether to anchor with an issue, and honor a decline.
- Before writing any file (spec, code, config): be on the feature branch.
- Open a bug issue only when a confirmed or plausible code fix in this repo
  exists. A problem with no repo change (a vendor outage, a revoked credential,
  an access request) becomes a task in the TEAMster Asana project with Type
  `Ad Hoc`. If the user asks for an issue anyway, say no code fix is known and
  confirm first. Feature requests for code changes still go to GitHub.
- Opening an issue via `mcp__github__issue_write`: the API applies no template.
  Read `.github/ISSUE_TEMPLATE/bug_report.md` or `feature_request.md` and match
  its structure, plain-language sections first and a "For Claude" fold-out last.
  Label with the conventional-commit type, source systems, and `dagster`/`dbt`
  when applicable.
- At the investigation-to-build pivot, ask whether to run
  `superpowers:brainstorming`. A design settled in conversation does not waive
  it.
- Before brainstorming a fix for a GitHub issue, re-run its diagnostic (row
  counts, reproduce queries, named files). Issue bodies drift.

## Branches

- Naming: [conventional commits](https://www.conventionalcommits.org/en/v1.0.0/)
  for commits and branches. Branch
  `<gh-username>/<commit-type>/claude-<brief-description>`; username from
  `mcp__github__get_me`. `gh issue develop --name` fails on names containing
  `log`, `auth`, or `secret`: rename and retry.
- Create, with an issue: `gh issue develop <number> --name <branch>` (add
  `--checkout` for a branch switch), then
  `git worktree add /workspaces/teamster/.claude/worktrees/<branch> <branch>`.
  The path must be absolute; a relative one nests one worktree inside another.
  Keep worktrees under `.claude/worktrees/`: `.claude/rules/worktrees.md` loads
  on the first read there and nowhere else. Merging a linked branch's PR closes
  the issue whatever the body says, so when the issue must outlive the PR (it
  tracks `standard-baseline.tsv` rows or deferred work), use the no-issue form
  below and write `Refs #N`.
- Create, without an issue (user declined):
  `git worktree add -b <branch> <abs-path> origin/main` or
  `git checkout -b <branch>`. Name `origin/main`; local `main` is often behind.
- Create, stacked: `gh issue develop <num> --name <branch> --base <parent>`,
  then `git worktree add`. Base other than `main` skips both `claude-review` and
  dbt Cloud CI; only Trunk runs (see `pr-ci-review`). Unset the upstream right
  after, per `.claude/rules/worktrees.md`.
- Work: stay in the main checkout and reach the worktree by absolute path. Never
  call `EnterWorktree` (`path` or `name`), even when a skill asks for a native
  worktree tool (it hides the session from the VS Code session list).
- Linking an existing remote branch to an issue: `mcp__github__create_branch`
  and GraphQL `createLinkedBranch` both no-op. Deleting the remote branch is
  classifier-blocked even with consent. Create the branch under a NEW name and
  `gh issue develop --name <new-name>`.
- The consent classifier reads only the assistant message before the tool call,
  never `AskUserQuestion` answers. After out-of-band consent
  (`git worktree add -b`, `git checkout -b`, bulk Asana `create_tasks`),
  re-confirm in plain text in the same turn.
- Before resuming a branch, merging `origin/main`, resolving a conflict, or
  diagnosing a CI failure in a file the branch never touched: invoke
  `resuming-a-branch`.

## Git hygiene

- Stage with `git add -u`. Naming protected paths triggers the hook; `-A` stages
  unrelated files.
- A model or column rename sweep includes `*.md`: `--include='*.{sql,yml,md}'`.
  CLAUDE.md examples and doc cross-refs otherwise go stale.

## Subagents

Decide these two things before every `Agent` call, including the first:

- Dispatch or stay inline. Dispatch when the task writes a lot, would flood your
  context with reading (builds, test runs, wide searches: `Explore`), can run in
  parallel, or needs a fresh reviewer, even on the same tier. Otherwise do it
  inline: a small edit with the files already loaded is cheaper on the main
  model than a cold subagent on a cheaper one.
- Which `model`. Pass the cheapest one you expect to finish on the first try;
  pick the capable model for judgment calls and reviews you will act on.

Model and effort rules, dispatch-prompt rules, and Workflow cleanup inject from
`.claude/context/agent.md` on the first `Agent` or `Workflow` call. Do not
accept a subagent's self-report without the checks there.

## Pull requests and CI

- On a feature branch, commit, push, and open the PR yourself once the work is
  verified. The _Never_ block covers `main` only: a feature-branch push and
  `create_pull_request` run on the same credentials as every other `git` and
  `gh` call in the session, so never hand them to the user as needing theirs.
- After opening a PR, offer two things: watch its CI and report back, and
  respond to the `claude-review` findings once they post. On a yes to either,
  invoke `pr-ci-review` and arm a Monitor in that turn.
- PRs merge with a merge commit, so every branch commit, message included, lands
  on `main`. PR body from `.github/pull_request_template.md`.
- Issue refs (`Refs #N`, `Closes #N`) in the body put the PR on project boards.
  Never `gh project item-add` a PR.
- Invoke `superpowers:receiving-code-review` before processing `claude-review`
  findings, and post a per-finding verdict as a PR comment. Everything else
  about review and CI: invoke `pr-ci-review`.
- A finding you do not fix is declined or deferred. A finding that cites a
  written rule (any rule in a `.claude/rules/` file: an A, S, or R ID, _Grain_,
  or another section) cannot be declined: fix it, or leave it open and name it
  in the verdict for the rule file's owner in `.github/CODEOWNERS` to decide. It
  is never deferred to an issue, since an open rule finding blocks the merge; an
  issue the rule itself requires (A2's mart-gap link) is part of the fix, still
  filed only with the user's go-ahead below. Decline any other finding on your
  own judgment: give the reason; nothing to record. A deferral is the user's
  call. Before you file, reuse, or link an issue for the work, ask with
  `AskUserQuestion` (fix in this PR / defer to an issue / decline) and wait.
  Filing an issue a rule requires (A2's mart-gap link) goes through that same
  ask. A reply that does not answer the question is not a decision; ask again.
  Verify each finding against the code or data before you ask, since a
  reviewer's minor can be wrong. A deferred finding links its record when you
  report it: an open issue, a comment on one, a `standard-baseline.tsv` row, or
  a `TODO(#N)`. If none covers it, file the issue first. "Out of scope",
  "backlog", or "left to the author" with no link drops the work, since the user
  reads the verdict as handled. This covers `claude-review` verdicts and
  executing-plans "Deferred minors", whose ledger is deleted at finish.

## Tooling

- Open a file under `src/dbt/` or `src/cube/`, any `CLAUDE.md`, or anything
  under `.claude/rules/`, `.claude/context/`, or `.claude/skills/` with the Read
  tool, never `cat`. Those paths carry `.claude/rules/*.md`, which load on a
  Read/Edit/Write path match and never on a Bash command string — `cat` returns
  the file and silently drops the conventions governing the edit you are about
  to make. Auto mode's Bash-first instruction does not override this: it scopes
  itself to work Bash can accomplish, and this is work Bash cannot.
- Use Read/Edit/Write for all other file I/O, and Bash for `git`, `uv run`,
  `gh`, `docker`, `trunk`, `ls`. On the native VS Code build Grep and Glob are
  absent as tools, so search with `rg`/`grep` via Bash.
- Bound foreground Bash output before it runs: `2>&1 | tail -n 30` on builds and
  tests, `git diff --stat` before a full diff. Every result is re-read on every
  later turn.
- Never pipe `Bash(run_in_background=true)` output through `head`/`tail`/`grep`.
  The pipe truncates the output file. Filter afterward.
- Never poll a `Bash(run_in_background=true)` job: its exit notifies you, and
  the output file holds the result. For any other process wait, never `pgrep -f`
  a string that also appears in your own command; the waiting shell matches
  itself and the loop never exits.
- IDE selection arrives only in `<ide_selection>` tags. If the user says "this"
  with no selection, ask for the snippet.
- One-off deps: `uv run --with <pkg> python script.py`, not `uv add --dev`.
- Credentialed one-offs run under pytest. The autouse session fixture in
  `tests/conftest.py` loads 1Password secrets, so live SFTP/API pulls, asset
  `materialize()`, and `dagster definitions validate` work there. Write a
  throwaway `tests/**/test_zz_*.py`, run `uv run pytest <path> -s`, delete it. A
  plain `uv run python` gets no secrets; do not read that failure as a missing
  credential, and do not call `op` (hook-blocked). See
  [tests/CLAUDE.md](tests/CLAUDE.md). A database behind an IP allowlist (Focus)
  is unreachable from the codespace even under pytest; its source's CLAUDE.md
  names the in-cluster route.
- Arm the Monitor in the same turn you say you will watch something. An exited
  monitor and a waiting one are both silent.
- The Claude CLI is not on `$PATH`. The user runs `claude` commands, including
  plugin and marketplace commands, in their terminal.

## Verification

- Smoke-test the runtime path: call the method against a mock or in a `try`
  block. `hasattr` and `import` pass when an SDK sub-resource is missing.
- Before claiming a harness artifact (rewritten output, phantom rendering,
  truncated literal), verify with a derived value: line length, `grep -c`, a
  checksum. A misread is far likelier than a rewriting pipeline.
- After any call that creates or updates a resource with string fields (issue
  title, PR body, commit message), check the returned values match intent.
  Malformed parameters succeed with the wrong payload.
- Verify third-party tool behavior from source or `--help` before describing it.

## Linting

- Do not run `trunk fmt` or `trunk check` as a routine. The commit hook only
  formats, so before pushing SQL, YAML, or markdown (specs and plans included),
  run
  `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <files> </dev/null`
  with cwd inside the edited checkout and fix lint findings; formatting is the
  hook's. `--force` is required or committed files are skipped and markdownlint
  under-reports.
- Suppress with `trunk-ignore(linter/rule): reason` on the line before the
  flagged line, never linter-native syntax.
- Binary paths, worktree invocation, CI-only markdownlint rules: invoke
  `trunk-lint`.

## Docs

"Docs" means the `docs/` folder (MkDocs), not CLAUDE.md files. "The docs" or
"the reference" means the published page in the `mkdocs.yml` nav, not the specs
and plans under `docs/superpowers/`. When asked whether docs are stale, audit
the published page against shipped code. A stale spec is expected; a wrong
published page is a bug.

## PII reference

`config.meta.contains_pii: true` in model YAML is authoritative but incomplete;
untagged columns can still be PII. The definition (34 CFR §99.3 verbatim), the
column decision procedure, and the surrogate-key and small-cell rules are in
`.claude/rules/ferpa-pii.md`, which loads on the first read of dbt YAML or a
Cube file. Read it before tagging, before answering a raw-warehouse question,
and before posting query rows to git, GitHub, or agent output. Short form:
names, contact, `student_number` and other school-facing ids, birth data, free
text about a person, and student-level grades, attendance, or status flags are
PII; database surrogate keys (`studentid`, `dcid`) and aggregates without small
cells are not. Surrogate keys go untagged, except on a mart Cube reads, where a
student or staff key is `true` and a reference key `false`; all are still
redacted on outbound surfaces.

## Superpowers skill overrides

- Branch creation always goes through _Before you start_ and _Branches_,
  including inside `superpowers:brainstorming` ("Where it goes"),
  `superpowers:writing-plans` ("Save plans to:"), and
  `superpowers:using-git-worktrees`. Pause the skill, run the flow, then write
  the spec or plan on the new branch. The flow's `git worktree add` satisfies
  `using-git-worktrees` Step 1a; do not call its native tool (see _Work_).
- After committing a spec, push it and comment its branch URL
  (`.../blob/<branch>/docs/superpowers/specs/...`, never a commit SHA) on the
  issue. `superpowers:brainstorming` stops at commit, and Phase 2 step 5 of
  `docs/guides/superpowers.md` never loads into context.
- `superpowers:brainstorming` "Size the Work": when unsure which size a request
  is, including whether it is a quick, clear task, ask the user before acting.
- "The project's suite" (TDD, `finishing-a-development-branch`,
  `using-git-worktrees` baseline) means `uv run pytest <touched tests>` plus
  `uv run dbt build --select <model>+` for modified models. Never bare
  `uv run pytest`: `tests/` holds live integration tests against real source
  systems. Setup is `uv sync`, never the skills' `poetry install` /
  `pip install`.
- Ponytail yields to superpowers process skills. It governs the size of what
  gets built inside them, not whether they run.
- executing-plans: a task's ledger line is not a stopping point. Run task-start
  for the next task in the same turn; only the skill's four stop conditions end
  the run.

## Compact Instructions

When summarizing the conversation, always preserve:

- The original task/request verbatim, plus constraints and scope decisions the
  user stated ("don't touch X", "we decided against Y", and why).
- Worktree state: the absolute worktree path, branch name, and which checkout
  (main vs worktree) each pending change lives in; what is committed vs
  uncommitted; open PR/issue numbers.
- Verification state: which tests/builds/lints ran and their results; what is
  verified working vs not yet checked.
- Unresolved items: open questions awaiting the user, known failures not yet
  fixed, and the agreed next step.
- Exact identifiers over descriptions: file paths, model/column names, run IDs,
  verbatim error messages.
- Dead ends already tried, gotchas discovered, and workarounds applied this
  session.
- Corrected conclusions in their corrected form only, with one line naming what
  they replaced. Never carry both versions forward.
- During plan execution (executing-plans or subagent-driven-development): the
  plan file path, the ledger path, which tasks are complete, and that execution
  continues through every remaining task without check-ins. The next step names
  the remaining task range, not only the current task.

Discard freely: full file contents already on disk, verbose tool output, and
exploration that led nowhere (keep only the conclusion).

## MCP servers

- Outages: if an MCP tool returns "server disconnected" or an expected tool is
  missing from ToolSearch, surface it to the user before falling back to `gh` or
  BigQuery.
- Subprocess logs:
  `~/.cache/claude-cli-nodejs/-workspaces-teamster/mcp-logs-<name>/<ts>.jsonl`.
  Retries append to the same file; read the newest file's tail. Keys: `debug`,
  `error`.
- Per-server gotchas auto-inject from `.claude/context/<server>.md` on the first
  use of `mcp__<server>__*` (and again after compaction). Edit that file to
  change them.

### Tool selection

- Natural-language analytics questions (students, attendance, grades,
  enrollment, staff): start with `cube`, `meta` then `load`. Cube enforces
  row-level access and PII defaults; raw-warehouse paths bypass them. Query
  shape: [src/cube/CLAUDE.md](src/cube/CLAUDE.md). If
  `dbt:answering-natural-language-questions-with-dbt` auto-loads, do not follow
  it; there is no dbt Semantic Layer here.
- BigQuery MCP (`execute_sql_readonly`): warehouse inspection (raw rows, schema
  diffs, `INFORMATION_SCHEMA`), engineering tasks, and ad-hoc SQL only after
  `cube meta` shows no view covers the columns.
- Google Sheet contents (a `src_google_sheets__*` source, an Ops sheet fix):
  `mcp__claude_ai_Google_Sheets__get_values`, not BigQuery. The BigQuery MCP
  cannot read sheet-backed externals, and the prod `stg_` table is frozen at its
  last build.
- dbt MCP `show`: only when `ref()`/`source()` resolution is needed.
- Dagster: `dagster-plus` first. Homebrew `dagster` only for automation
  (sensors, schedules, ticks, condition evaluations), backfills, asset history,
  compute logs, and infrastructure; a denied `mcp__dagster__*` tool means
  `dagster-plus` owns that job. `launch_multiple_runs` and `set_sensor_cursor`
  are off entirely. Details: `.claude/context/dagster-plus.md`.
- GitHub: read and write issues, PRs, comments, and statuses with
  `mcp__github__*`. The tools are deferred; load the ones you need in one
  ToolSearch `select:` call. An issue body or its comments: `issue_read` (`get`,
  `get_comments`). A PR's state, body, status, or files: `pull_request_read`.
  `gh` via Bash is limited to the list below, by endpoint. Anything else,
  including a `gh api` GET of an issue, PR, comment, or branch, is forbidden.
  - `gh issue develop`
  - `gh project item-edit` / `item-add` and `gh api graphql` for ProjectV2
    fields
  - `gh pr checks <n> --json name,bucket,state`
  - `gh run *`, `gh workflow *`, `gh repo edit`
  - `gh api` writes MCP lacks: PATCH an existing comment or PR body
    (`-F body=@<file>`), POST a PR review-thread reply, create/add labels
  - `gh api` reads MCP lacks: a file at a pinned SHA with the raw Accept header,
    a PR body's exact bytes (`--jq .body`), `-X GET search/issues`
  - Inside a Monitor script only, which cannot call MCP: `gh api` GET of a PR's
    issue comments, its head commit's status, and `pulls/<n>` (`merged`)

  Mechanics and failure modes: `.claude/context/github.md`.
