# GitHub-to-Asana Sync Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** A GitHub Actions workflow that creates, nests, completes, reopens, and
reconciles TEAMster Asana tasks for this repo's issues and PRs, replacing the
Zapier sync.

**Architecture:** `.github/workflows/asana-sync.yaml` runs
`actions/github-script`, which `require`s a CommonJS module in
`.github/scripts/asana-sync/`. Pure logic (`logic.js`) and a thin Asana REST
client (`asana.js`) are unit-tested with `node --test` against fakes; `main.js`
routes each event to a handler.

**Tech Stack:** Node 24 (built-in `fetch`, `node:test`), `actions/github-script`
v9.0.0, Asana REST API 1.0, GitHub REST + GraphQL via the injected `github`
client.

**Spec:** `docs/superpowers/specs/2026-12-17-asana-github-sync-design.md`

## Global Constraints

- No npm dependencies. No `package.json`.
- Every write targets a task whose name starts with exactly `#<number> |` and
  whose notes contain the item's `html_url`.
- GitHub is the source of truth for open/closed state.
- Token: repository secret `ASANA_PAT` (Charlie's). `GITHUB_TOKEN` read-only:
  `contents: read`, `issues: read`, `pull-requests: read`.
- Pins: `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1`,
  `actions/github-script@3a2844b7e9c422d3c10d287c895573f7108da1b3 # v9.0.0`.
- Job gates on `github.actor != 'dependabot[bot]'` (`.github/CLAUDE.md`), and
  skips items authored by `dependabot[bot]`.
- IDs (constants, `constants.js`): workspace `913513768672`; project TEAMster
  `1205971774138578`; sections Backlog `1205971774138580`, In progress
  `1205971774138589`, Ready `1205971774138588`; field `Type` `1206105656565586`
  with `Issue` `1206105656565588`, `Pull Request` `1206105656565587`;
  commit-type field `1209611337484662` with `refactor` `1209611337484663`, `fix`
  `1209611337484664`, `feat` `1209611337484665`, `build` `1209611337484666`,
  `chore` `1209611337484667`, `ci` `1209611337484668`, `perf`
  `1209611337484669`, `docs` `1209611337484670`, `style` `1209611337484671`,
  `test` `1209611337484672`, `revert` `1209611337484673`.
- Reconcile creation window: 30 days. Dispatch input `dry_run` defaults `true`;
  the schedule runs with `false`.

## Review Focus

1. A task created seconds ago is not yet in Asana search (PR merged minutes
   after opening): the close path retries, then scans TEAMster's incomplete
   tasks. Test: `findItemTasks falls back to project scan when search is empty`
   (Task 2).
2. `#12 |` must never match `#123 |`, and a hand-made task reusing a number but
   not the URL must not match. Test:
   `isItemTask rejects prefix collisions and foreign URLs` (Task 1).
3. A draft PR marked ready twice, or a re-run job, must not create a second
   task. Test: `onOpened skips when the item already has a task` (Task 3).
4. A PR referencing a number that is itself a PR, or an issue with no task: PR
   task stays top-level, run passes. Test:
   `onOpened leaves PR top-level when the related task is not an Issue` (Task
   3).
5. An Asana 429 or 5xx during reconcile: a 429 waits `Retry-After` and retries
   once; any other non-2xx fails the job with the status and Asana's error
   message. Test: `request retries once on 429 and throws on 500` (Task 2).

---

### Task 1: Pure logic and constants

**Files:**

- Create: `.github/scripts/asana-sync/constants.js`
- Create: `.github/scripts/asana-sync/logic.js`
- Test: `.github/scripts/asana-sync/logic.test.js`

**Interfaces:**

- Produces (`constants.js`): `WORKSPACE`, `PROJECT`, `SECTIONS`
  (`{backlog, inProgress, ready}`), `TYPE_FIELD`, `TYPE_OPTIONS`
  (`{issue, pr}`), `COMMIT_FIELD`, `COMMIT_OPTIONS` (`{feat: gid, …}`),
  `USER_MAP` (`{githubLogin: asanaGid}`), `WINDOW_DAYS = 30`.
- Produces (`logic.js`):
  - `taskName(number: number, title: string) -> string` → `#6861 | <title>`
  - `taskNotes(url: string, login: string) -> string` →
    `<url>\nOpened By: <login>`
  - `commitTypeOption(title: string) -> string | null` — prefix regex
    `^(\w+)(\([^)]*\))?!?:`, lowercase, look up `COMMIT_OPTIONS`
  - `parseTaskNumber(name: string) -> number | null` — `^#(\d+) \|`
  - `isItemTask(task: {name, notes}, number: number, url: string) -> boolean`
  - `relatedIssueNumber(closingNumbers: number[], body: string | null) -> number | null`
    — first closing number, else first `Refs #N` (case-insensitive), else null
  - `planReconcile({tasks, items, now, windowDays}) -> {complete: Task[], create: Item[]}`
    where `Task = {gid, name, notes}` (incomplete TEAMster tasks) and
    `Item = {number, html_url, title, state, login, created_at, is_pr, draft}`

- [ ] **Step 1: Write the failing tests** (`node:test`, `node:assert/strict`)
  - `taskName and taskNotes match the Zap shape`:
    `taskName(6861, "feat(x): y") === "#6861 | feat(x): y"`;
    `taskNotes("https://github.com/TEAMSchools/teamster/issues/6861", "anthonygwalters") === "https://github.com/TEAMSchools/teamster/issues/6861\nOpened By: anthonygwalters"`
  - `commitTypeOption maps prefixes`: `"feat(fldoe): x"` → `"1209611337484665"`;
    `"fix!: x"` → `"1209611337484664"`; `"Feat: x"` → `"1209611337484665"`;
    `"Bump foo"` → `null`; `"wip(x): y"` → `null`
  - `isItemTask rejects prefix collisions and foreign URLs`: task
    `{name: "#123 | a", notes: "…/issues/123\nOpened By: x"}` is false for
    `(12, ".../issues/12")`; `{name: "#12 | a", notes: "manual"}` is false for
    `(12, ".../issues/12")`; true when both match
  - `parseTaskNumber`: `"#6858 | x"` → 6858; `"Check VPC-SC"` → null
  - `relatedIssueNumber prefers closing refs`: `([6829], "Refs #1")` → 6829;
    `([], "Fixes nothing.\n\nRefs #3710")` → 3710; `([], null)` → null
  - `planReconcile completes closed items and creates recent missing ones`: a
    task for closed #10 → in `complete`; a task for open #11 → not; a task whose
    notes lack #10's URL → not; open issue #12 created 5 days ago with no task →
    in `create`; open #13 created 40 days ago → not; open draft PR #14 → not;
    open #15 by `dependabot[bot]` → not
- [ ] **Step 2: Run** `node --test .github/scripts/asana-sync/` — expect FAIL
      (module not found)
- [ ] **Step 3: Implement `constants.js` and `logic.js`.** `USER_MAP`: start
      with `cbini` `6657200933414`, `anthonygwalters` `167465498720650`,
      `cristinabaldor` `1200890350131533`, `CGibson17` `1201480941855502`. Then
      list every other author of an issue or PR in this repo since 2025-12-17
      (`mcp__github__search_pull_requests` / `search_issues` with `fields`
      `user`), resolve each to an Asana user with
      `mcp__claude_ai_Asana__search_objects` (`resource_type: user`; the
      workspace spans `teamschools.org`, `kippteamandfamily.org`, `kippnj.org`),
      and add the matches. Logins with no Asana match stay out; list them in the
      PR body.
- [ ] **Step 4: Run** `node --test .github/scripts/asana-sync/` — expect PASS
- [ ] **Step 5: Commit**
      `git -C <wt> add .github/scripts/asana-sync/{constants,logic,logic.test}.js && git -C <wt> commit -m "feat(asana-sync): task naming, matching and reconcile planning"`

### Task 2: Asana client and task lookup

**Files:**

- Create: `.github/scripts/asana-sync/asana.js`
- Test: `.github/scripts/asana-sync/asana.test.js`

**Interfaces:**

- Consumes: `isItemTask`, constants (Task 1).
- Produces:
  - `createAsana(token: string, {fetchImpl = fetch, sleep} = {}) -> Asana` with
    `request(method, path, body?) -> data`, `createTask(data) -> {gid}`,
    `updateTask(gid, data)`, `addToSection(sectionGid, taskGid)` (POST
    `/sections/{gid}/addTask`), `setParent(taskGid, parentGid)` (POST
    `/tasks/{gid}/setParent`), `searchByNumber(number) -> Task[]` (GET
    `/workspaces/{WORKSPACE}/tasks/search?text=<number>`),
    `listIncompleteProjectTasks() -> Task[]` (GET
    `/projects/{PROJECT}/tasks?completed_since=now&limit=100`, follow
    `next_page.offset`). Every task read asks `opt_fields`
    `name,notes,completed,custom_fields.gid,custom_fields.enum_value.gid`.
  - `findItemTasks(asana, number, url, {retries = 3, delayMs = 10000, sleep}) -> Task[]`
    — search, filter with `isItemTask`; on empty, sleep and retry up to
    `retries`; still empty → scan `listIncompleteProjectTasks()` and filter.
- Base URL `https://app.asana.com/api/1.0`; `Authorization: Bearer <token>`;
  bodies wrapped as `{data: …}`, responses unwrapped from `.data`.

- [ ] **Step 1: Write the failing tests** with a fake `fetchImpl` that records
      calls and returns queued responses, and a no-op `sleep`:
  - `request retries once on 429 and throws on 500`: 429 with `Retry-After: 2`
    then 200 → returns data, `sleep` called with 2000; a 500 with
    `{errors: [{message: "boom"}]}` → rejects with a message containing `500`
    and `boom`
  - `listIncompleteProjectTasks follows next_page`: two pages → all tasks
    returned, second call carries `offset`
  - `findItemTasks filters search results`: search returns `#12 |` and `#123 |`
    tasks → only `#12 |`
  - `findItemTasks falls back to project scan when search is empty`: search
    empty 4 times → `listIncompleteProjectTasks` result filtered; `sleep` called
    3 times
- [ ] **Step 2: Run** `node --test .github/scripts/asana-sync/` — expect the new
      tests FAIL
- [ ] **Step 3: Implement `asana.js`**
- [ ] **Step 4: Run** — expect PASS
- [ ] **Step 5: Commit** `feat(asana-sync): Asana client with lookup fallback`

### Task 3: Event handlers and reconcile

**Files:**

- Create: `.github/scripts/asana-sync/main.js`
- Test: `.github/scripts/asana-sync/main.test.js`

**Interfaces:**

- Consumes: Tasks 1 and 2.
- Produces:
  `module.exports = async function run({github, context, core, asana, dryRun, sleep})`
  routing:
  - `issues` / `pull_request` with action `opened` or `ready_for_review` →
    `onOpened`
  - action `closed` → `onClosed`; `reopened` → `onReopened`
  - `schedule` / `workflow_dispatch` → `reconcile`
  - Item fields come from `context.payload.issue` or
    `context.payload.pull_request`: `number`, `title`, `html_url`, `user.login`,
    `draft`, `body`.
- `onOpened`: skip `dependabot[bot]` author and draft PRs; skip if
  `findItemTasks(…, {retries: 0})` finds one. Create with `name`, `notes`,
  `assignee` (only if in `USER_MAP`, else `core.warning`), `projects` omitted
  and `memberships: [{project: PROJECT, section: SECTIONS.backlog}]`,
  `custom_fields` (`TYPE_FIELD` always; `COMMIT_FIELD` only when
  `commitTypeOption` is not null). For a PR: read closing refs with
  `github.graphql`
  (`repository(owner,name){pullRequest(number){closingIssuesReferences(first:10){nodes{number}}}}`),
  pick `relatedIssueNumber`, find its task with `findItemTasks` (issue URL
  `https://github.com/<owner>/<repo>/issues/<n>`), require its `TYPE_FIELD` enum
  value to be `TYPE_OPTIONS.issue`, then `setParent` and, if the parent is not
  completed, `addToSection(SECTIONS.inProgress, parent)`. Any miss →
  `core.warning`, no throw.
- `onClosed`: each `findItemTasks` match → `updateTask({completed: true})`,
  `addToSection(SECTIONS.ready)`. None → `core.warning`.
- `onReopened`: `findItemTasks(…, {retries: 0})` →
  `updateTask({completed: false})`, `addToSection(SECTIONS.backlog)`.
- `reconcile`: items from
  `github.paginate(github.rest.issues.listForRepo, {owner, repo, state: "all", per_page: 100})`
  mapped to `Item` (`is_pr` from `pull_request` key, `draft` from `draft`);
  tasks from `listIncompleteProjectTasks()`; `planReconcile`; write a
  `core.summary` table of planned completions and creations; apply only when
  `!dryRun`, creating without nesting.

- [ ] **Step 1: Write the failing tests** with a fake `asana` (records calls,
      canned lookups), fake `github` (`graphql`, `paginate`, `rest`), fake
      `core` (records `warning`, chainable `summary`):
  - `onOpened creates an issue task in Backlog with both Type fields`
  - `onOpened skips when the item already has a task`
  - `onOpened skips dependabot and draft PRs`
  - `onOpened omits assignee for an unmapped login and warns`
  - `onOpened nests a PR under its closing issue and moves it to In progress`
  - `onOpened falls back to Refs in the body`
  - `onOpened leaves PR top-level when the related task is not an Issue`
  - `onOpened does not move a completed parent`
  - `onClosed completes and moves every match to Ready`
  - `onClosed warns and passes when no task matches`
  - `onReopened marks incomplete and moves to Backlog`
  - `reconcile dry run writes the summary and changes nothing`
  - `reconcile applies completions and creations when not a dry run`
- [ ] **Step 2: Run** `node --test .github/scripts/asana-sync/` — expect FAIL
- [ ] **Step 3: Implement `main.js`**
- [ ] **Step 4: Run** — expect PASS (all files)
- [ ] **Step 5: Commit** `feat(asana-sync): event handlers and weekly reconcile`

### Task 4: Workflow and docs

**Files:**

- Create: `.github/workflows/asana-sync.yaml`
- Modify: `.github/CLAUDE.md` (_Workflows_ list: one line for `asana-sync.yaml`
  and its `node --test` command)
- Modify: `.claude/context/claude_ai_Asana.md` (lines on the sync: a GitHub
  Action, nests a PR task under its issue's task, completes on close, weekly
  reconcile; drop "Zapier" and "does not nest")
- Modify: `docs/CONTRIBUTING.md:18`, `docs/guides/codespaces.md:20` (Zapier →
  the `asana-sync` workflow)
- Modify: `docs/superpowers/specs/2026-12-17-asana-github-sync-design.md` status
  line → `Approved`

**Interfaces:** consumes `run` from Task 3.

Workflow shape:

```yaml
on:
  issues:
    types: [opened, closed, reopened]
  pull_request:
    types: [opened, ready_for_review, closed, reopened]
  schedule:
    - cron: 0 11 * * 1
  workflow_dispatch:
    inputs:
      dry_run:
        type: boolean
        default: true
concurrency:
  group:
    asana-sync-${{ github.event.issue.number || github.event.pull_request.number
    || 'reconcile' }}
  cancel-in-progress: false
```

One job, `if: github.actor != 'dependabot[bot]'`, `runs-on: ubuntu-latest`, the
read-only permissions above. Steps: sparse checkout of `.github/scripts`;
`github-script` with `env: ASANA_PAT: ${{ secrets.ASANA_PAT }}` and a script
that `require`s `${{ github.workspace }}/.github/scripts/asana-sync/main.js` and
`asana.js`, then calls `run` with
`dryRun: context.eventName === 'workflow_dispatch' && context.payload.inputs.dry_run !== 'false' && context.payload.inputs.dry_run !== false`.

- [ ] **Step 1: Write the workflow and doc edits**
- [ ] **Step 2: Lint**
      `/workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed files> </dev/null`
      (cwd inside the worktree) — expect no issues (actionlint, prettier,
      markdownlint)
- [ ] **Step 3: Run** `node --test .github/scripts/asana-sync/` — expect PASS
- [ ] **Step 4: Commit** `feat(asana-sync): workflow, docs and spec status`

### Task 5: Live check and PR

- [ ] **Step 1:** Ask Charlie to add repository secret `ASANA_PAT` and stop.
      Continue only once Charlie confirms it exists.
- [ ] **Step 2:** Push and open the PR (body from
      `.github/pull_request_template.md`, `Closes #3468`, unmapped logins from
      Task 1, the cutover steps from the spec). Opening it fires the workflow
      from this branch.
- [ ] **Step 3: Verify** with `gh run list --workflow asana-sync.yaml` and the
      Asana MCP: a `#<PR> | …` task exists with `Opened By:`, both Type fields,
      and is nested under `#3468`'s task, which is now in In progress. The Zap
      also creates one; delete the Zap's copy (the one without a commit-type
      value) after Charlie confirms.
- [ ] **Step 4: Verify idempotency:** convert the PR to draft and back to ready
      (`mcp__github__update_pull_request` `draft`) — the run logs a skip and no
      second task appears.
- [ ] **Step 5:** Report what to do after merge: turn the Zap off; dispatch the
      workflow with `dry_run: true`, review the summary, then dispatch with
      `false`.
