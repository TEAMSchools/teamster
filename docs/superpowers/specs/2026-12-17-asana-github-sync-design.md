# Design: GitHub-to-Asana sync as a GitHub Action

**Date:** 2026-12-17 **Status:** Approved **Issue:** #3468

Replaces the 2026-03-17 design, which covered task creation only and dropped the
`#N |` task-name prefix that repo tooling now keys on.

## Why

Charlie is losing access to Zapier. Today a Zap creates a TEAMster Asana task
for each new GitHub issue and PR. Without a replacement, new work stops showing
up in Asana. The replacement also fixes what the Zap never did reliably: close
the task when the work closes, for everyone's items, not only Charlie's.

## Goals

- No gap: every issue and non-draft PR gets a task, named and filed the way
  tooling expects.
- Closed work leaves Backlog on its own.
- A PR's task sits under its issue's task without anyone moving it.
- A missed event heals itself within a week instead of drifting silently.

## Non-goals

- Syncing title edits, labels, GitHub assignees, or due dates (the PR template
  asks a person to set the due date and assignee).
- Asana-to-GitHub sync.
- Posting the Asana link back to GitHub.
- Re-nesting a PR task when `Refs #N` is added to its body after it opens.

## Anti-goals

- Completing or re-parenting a task that is not the item's own task. Every write
  targets a task whose name starts with exactly `#N |`; anything looser is a
  failure even if it usually works.
- Silent failure that leaves the board wrong for weeks.

## Current behavior (what the Zap does, observed from task history)

| Event        | Zap behavior                                                                                                                                                |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Issue opened | Task `#N \| <title>` in TEAMster Backlog; notes `<url>\n<login>`; assignee = opener; `Type` = `Issue`                                                       |
| PR opened    | Same, notes `<url>\nOpened By: <login>`, `Type` = `Pull Request`; dependabot skipped                                                                        |
| Closed       | Not done by the Zap. Tasks for items Charlie closes end up completed in Ready by some other tool; others stay open in Backlog. Completing twice is harmless |

Tasks are created as Charlie (the Zap runs on Charlie's Asana account).

## Behavior

All writes go to TEAMster (`1205971774138578`, workspace `913513768672`).

### Finding an item's task

GitHub numbers issues and PRs in one sequence, so `#N` names one item. A task is
the item's task when its name starts with exactly `#<number> |` (`#12 |` never
matches `#123 |`) and its notes contain the item's `html_url`. The URL check
guards against a hand-made task that reuses a number. Search the whole
workspace, not only TEAMster: a task nested under a Cube dashboard task in
another project can still be the item's task. _Builder's call: the URL match and
workspace-wide scope._

### Sections and manual placement

The sync moves tasks between Backlog, In progress, and Ready when its events
fire, even if a person placed the task elsewhere. TEAMster has only these 3
sections. _Builder's call._

### Opened

Triggers: `issues: opened`, `pull_request: opened` (non-draft),
`pull_request: ready_for_review`. Skip when the item's author is
`dependabot[bot]`.

Create a task:

- `name`: `#<number> | <title>`
- `notes`: `<html_url>\nOpened By: <login>` for issues and PRs alike (issue
  notes change from the Zap's bare login; nothing parses the notes)
- `assignee`: the opener's Asana user from `USER_MAP`; key omitted when the
  login has no entry (log a warning naming the login)
- `memberships`: TEAMster, section Backlog (`1205971774138580`)
- custom field `Type` (`1206105656565586`): `Issue` (`1206105656565588`) or
  `Pull Request` (`1206105656565587`)
- custom field commit type (`1209611337484662`): the option matching the title's
  conventional-commit prefix (`feat(x): …` → `feat ✨`); left unset when the
  title has no recognized prefix or the option is missing (skip, never fail).
  _Builder's call, added during design; the Zap leaves this field blank._
  Options: `refactor` `1209611337484663`, `fix` `1209611337484664`, `feat`
  `1209611337484665`, `build` `1209611337484666`, `chore` `1209611337484667`,
  `ci` `1209611337484668`, `perf` `1209611337484669`, `docs` `1209611337484670`,
  `style` `1209611337484671`, `test` `1209611337484672`, `revert`
  `1209611337484673`.

Idempotency: before creating, look for an existing `#<number> |` task. If one
exists (a draft PR marked ready, then back to draft and ready again; a re-run),
do not create a second.

### PR nesting and In progress (PR opened or ready for review)

Find the related issue:

1. The first issue in the PR's closing references (`Closes #N` and the like, and
   the issue a `gh issue develop` branch is linked to, if GitHub lists it there;
   verify before relying on it).
2. Otherwise the first `Refs #N` in the PR body.
3. Otherwise none: the task stays top-level.

When the issue's `#N |` task exists and has `Type` = `Issue`:

- Set it as the PR task's parent. The PR task keeps its TEAMster Backlog
  membership.
- Move the issue's task to In progress (`1205971774138589`) unless it is
  completed.

When the number is a PR, or no task matches: leave the PR task top-level, log a
warning.

A PR closed without merging leaves its issue's task in In progress; nothing
moves it back. _Builder's call: rare, and a person fixes it in one drag._

### Closed

Triggers: `issues: closed`, `pull_request: closed` (merged or not). Every task
whose name starts with exactly `#<number> |`: mark complete and move to Ready
(`1205971774138588`). No match: log a warning, pass.

### Reopened

Triggers: `issues: reopened`, `pull_request: reopened`. Every matching task:
mark incomplete, move to Backlog.

### Cleanup and weekly reconcile

The same workflow with `workflow_dispatch` (run once at cutover) and a weekly
`schedule`. Both:

- Complete and move to Ready every incomplete TEAMster `#N |` task whose GitHub
  item is closed. Backlog holds many of these today (Zap tasks for items closed
  by anyone but Charlie).
- Create the task for each open issue or non-draft PR opened in the last 30 days
  that has none, skipping `dependabot[bot]` as the event path does (no nesting
  or In progress moves; the event path owns those). _Builder's call: the 30-day
  window keeps the first run from filing tasks for years-old items._

GitHub is the source of truth. A task someone reopens in Asana while its item
stays closed on GitHub is completed again on the next run; to keep working,
reopen the GitHub item.

Scale: TEAMster holds about 700 incomplete tasks. Throttle and paginate to stay
under Asana's rate limit; no batching design is needed.

The reconcile reads open TEAMster tasks from the project task list, not search,
and paginates through all of them. Its run summary lists what it changed. A run
that fails (a revoked token, an Asana outage) fails the job, which is how a dead
token surfaces.

Dispatch input `dry_run` (default `true` on dispatch, `false` on schedule):
report the changes without writing, so the first cleanup can be reviewed.

## Approaches

1. **One workflow, inline JavaScript in `actions/github-script`** (chosen). No
   dependencies, starts in seconds. Logic lives in the workflow file without
   unit tests; the exact-prefix match keeps a wrong match from completing the
   wrong task.
2. Workflow running a Python script in `scripts/` with pytest. Tested, but each
   run spends about 20 seconds on uv setup.
3. Store the Asana task ID on GitHub at creation (hidden comment) and read it at
   close. Does not cover tasks the Zap already created; dropped.

## Constraints

- Token: Charlie's Asana PAT as repository secret `ASANA_PAT`. Tasks show
  Charlie as creator, as today.
- Project, section, field, and option IDs are constants in the workflow (not
  secret). `USER_MAP` (GitHub login → Asana user GID) is a constant in the
  workflow, reviewed in PRs.
- `GITHUB_TOKEN` scoped read-only (`contents: read`, `issues: read`,
  `pull-requests: read`); the job never writes to GitHub.
- Asana search may lag task creation by seconds. A PR can merge minutes after it
  opens and can open right after its issue. Lookups must tolerate that (measure
  the lag; retry briefly, or read the project task list).
- Asana's task search is a premium feature; the workspace has it.
- All PRs come from branches in this repo, so `pull_request` events get the
  secret. A fork PR would fail the job; there are none.

## Cutover

1. Add `ASANA_PAT`; merge.
2. Turn the Zap off the same day. Until it is off, both create tasks; expect
   duplicates during any overlap.
3. Run the cleanup with `dry_run: true`, review, then run it for real.

## Docs to change with the code

- `.claude/context/claude_ai_Asana.md`: the sync now nests a PR task under its
  issue's task, completes on close, and is a GitHub Action, not Zapier.
- Any other mention of the Zapier sync (`rg -i zapier`).
- The issue body of #3468: point at this spec.

## Left to the builder

- Search vs. project-list lookup for the event path, after measuring lag.
- Whether a draft PR closed without ever being ready needs special handling (the
  closed path already warns and passes).
- Building `USER_MAP` from current openers (Charlie, Anthony Walters, Cristina
  Baldor, Casey Gibson, and anyone else who opened an item this year).
