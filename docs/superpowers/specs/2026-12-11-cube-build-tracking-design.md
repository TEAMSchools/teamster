# Cube dashboard builds: GitHub and Asana tracking

Design for a project. Refs #6716; built in PR #6744. Proposal page (reviewed
with Charlie): "Cube dashboard builds: steps for analysts + GitHub and Asana
organization" (claude.ai artifact `YNnehmqEL4b8aVw3484tqP`).

## Intent

A dashboard build in Cube opens too many GitHub issues, and GitHub and Asana
drift apart. Today cube-builder opens a build issue (the "hub"), a validate
issue, 1 work issue per planned PR, up to 2 wave issues, and 1 owner review
issue per `ask-owner` round. On Literacy the work issues multiplied as PRs
split, and the hub and Asana disagreed. Owner questions lived in GitHub, where
nobody sees who still owes an answer.

The change: each dashboard gets exactly 2 GitHub issues. Everything else is a
pull request, a decision or a fix, and lives in Asana under the dashboard's
task, with dependencies, so the blockers show. Asana holds what is still open;
the repo holds what was decided and why.

Why now: STAT and CARAT are next, and the team wants the new shape in place
before they start.

### Goals

- Exactly 2 issues per dashboard, opened at kickoff:
  `feat(cube): build <dashboard> in Cube` (the build issue) and
  `test(cube): validate <dashboard> in Cube` (the validate issue).
- Owner questions post as 1 comment on the validate issue, and each question
  gets 1 Asana approval subtask assigned to the person who decides.
- An approved subtask reaches the repo only through a PR, and the format is
  fixed so a later scheduled job can copy it with no judgment calls.
- The 3 skills (`cube-builder`, `cube-validation`, `cube-validation-answers`)
  and the 2 guides they cite describe this flow and nothing else.

### Non-goals

- The GitHub/Asana automation (the proposal page's "Automation that would
  replace the hand sweep") and the scheduled job that records approved answers.
  Where it lives is an open question for Charlie. Claude's _Sweep_ does that
  work by hand until then.
- Migrating dashboards already in flight (STAT's wave issues #6679 and #6680,
  open work issues). See _In-flight dashboards_.
- Any change to how decisions hold, the sort, or `validate`.

### Anti-goals

- A decision written to the repo before the decider approves it. Request changes
  or Reject writes nothing.
- A planned PR that exists as an Asana placeholder task before it opens.
- Student or staff detail in a subtask, comment or reason: the same masking as
  today's review issue.

## Approaches

Decided with Cristina and Charlie; the 5 how-choices below were approved by
Cristina on 2026-12-11.

- **Where owner questions live.** A: a separate owner review issue per round
  (today). B: a comment on the validate issue plus 1 Asana approval subtask per
  question (picked). C: Asana only, with the evidence in the subtask. B keeps
  the masked evidence and the questions JSON in git and GitHub, where the
  owner's Claude session reads them, and puts the "who owes an answer" in Asana,
  where it blocks. C would move masked evidence into Asana with no review.
- **How an approved answer is recorded.** A: a new command that reads Asana. B:
  `record-answers` keeps its fenced-JSON input, built by copying from the
  approved subtask, with a new required `approval` link (picked). B needs no
  Asana credentials in the validator and keeps one write path for answers.
- **What tracks a planned PR.** A: a work issue (today). B: a row in the build
  issue's plan until the PR opens, then the PR's own synced task (picked). The
  PR is the tracked item; a work issue duplicated it.

## The tracking model

### GitHub

| Item           | Title                                      | Opens                                                 | Closes                                                                                         |
| -------------- | ------------------------------------------ | ----------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Build issue    | `feat(cube): build <dashboard> in Cube`    | kickoff                                               | by hand, once the last build PR merges and the sheet map is complete                           |
| Validate issue | `test(cube): validate <dashboard> in Cube` | kickoff                                               | by the results PR (`Closes #<validate>`)                                                       |
| Build PR       | any                                        | when built                                            | merges; its body says `Refs #<build issue>`, never `Closes`                                    |
| Cube-fix issue | bug template                               | the first time a domain's file needs `tasks.cube_fix` | its fix PR; 1 standing issue per domain, as today (DDI's is #6417); it says `Refs #<validate>` |

Both kickoff issues link the dashboard's Asana task in their body, and the
validate issue names the build issue. Nothing else opens: no work issues, no
wave issues, no owner review issues, no issues for questions.

### Asana ("Data Marts + Semantic Layer", plus TEAMster for synced tasks)

Under the dashboard's task (`dashboard` tag):

- **Build task** (`#NNNN | feat(cube): build …`). Depends on every PR task
  nested under it.
  - **PR tasks**, 1 per open or merged build PR, each with the field rows that
    PR ships. A Cube PR task depends on its dbt PR task.
  - **Decisions task**, `Type: Decision`, created the first time the dashboard
    needs one. Under it, 1 **approval subtask** per open question
    (`resource_subtype: approval`), assigned to the decider.
- **Validate task** (`#NNNN | test(cube): validate …`). Depends on the build
  task, and on each open owner approval subtask (`Q` line 2), so pending answers
  show as its blockers (Cristina, 2026-12-11).
- **Fixes task**: the file's `tasks.dashboard_fix`. A "fix the dashboard"
  answer's `task` is this task itself, as today. A "fix the source" answer gets
  its own subtask here, whose link is that answer's `task`.
- Rows Cube already has, and deferred rows, sit directly under the dashboard's
  task, as today. Rows for a planned PR sit under the build task until the PR
  opens, then move under its PR task.

A PR serving 2 dashboards nests under the first dashboard's build task; the
second dashboard's build task depends on it. "First" keeps today's rule for
shared items: the earliest-due dashboard, tie broken by the build issue opened
first.

### Decisions: Asana holds what is open, the repo what was decided

Charlie's state-testing pattern: 1 decisions task, 1 approval subtask per
question, assigned to the decider.

| Stage                      | Asana                                                                           | Repo                                                                     |
| -------------------------- | ------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| Open                       | approval subtask, `approval_status: pending`                                    | a `domain_owner` decision with no answer; its `task` is the subtask link |
| Approved                   | the decider approves; Asana completes it                                        | a PR records the answer with `record-answers`, linking the subtask       |
| Changes requested/Rejected | the decider's note on the subtask; the analyst proposes a new subtask if needed | nothing is written                                                       |

Asana marks an approval task complete on approve, reject and request changes
alike, so "approved" is read from `approval_status`, never from `completed`.

The analyst's own calls (`deliberate`, `fix_*` made in step 7) stay
terminal-approved in the validation file, with no subtask. A sheet the build
plan marks `needs a decision` also gets an approval subtask under the decisions
task; its answer reaches the build issue's plan or a PR, not a validation file.
Its title is the proposed answer with no label, and its line 2 reads
`Plan · <sheet> · #<build issue>` (Claude's call), so step 9 and a later job
read only subtasks whose line 2 starts with `Q`.

## The approval subtask format (choice 1)

Fixed, so a later job copies it with no judgment calls.

- **Title**: the proposed answer in policy words, ending in exactly 1 label:
  `(deliberate)`, `(fix the dashboard)`, `(fix Cube)` or `(fix the source)`. The
  label maps 1 to 1 onto `call`: `deliberate`, `fix_dashboard`, `fix_cube`,
  `fix_source`. Example: "Half-days count as absences, so the dashboard is wrong
  (fix the dashboard)".
- **Description**, 3 lines (4 for `(fix the source)`):
  1. The reason for the proposed answer. It becomes `note`, so it follows the
     reason rules (`NOTE_REFUSALS`): no name, email, ID or phone number.
  2. `Q<n> · <decision ids, comma-separated> · <validation file paths, comma-separated>`,
     exactly as `ask-owner`'s draft prints it.
  3. The link to the owner-review comment on the validate issue.
  4. `(fix the source)` only: the link to the fix-source task. The analyst
     creates it under the fixes task when proposing the subtask, so the owner
     sees which fix follows and a later job only reads Asana (Cristina,
     2026-12-11). It becomes the answer's `task`.

Line 2's decision ids are the key; `Q<n>` is the question's number when the
subtask was made and is a label only.

## Code changes (`scripts/cube_validation/`)

### `ask-owner` (choice 3): a comment, not an issue

- `report.render_review_issue` becomes `render_owner_comment` (same arguments).
  The body is a comment on the validate issue:
  - It opens with `## <domain> owner review <YYYY-MM-DD>` (`--domain` and the
    run date from `now`), the marker the owner's skill finds it by. A dashboard
    with 2 deciding domains has 1 comment per domain (Claude's call).
  - The feature-request framing goes (`## What and why`,
    `## Proposed approach`); the content stays: the questions, "Still with the
    analyst", "Notes", "Also decided", definitions, moments, hand checks, the
    questions-JSON link, and the "For Claude" counts fold.
  - The closing ask changes to: each question has an approval subtask in Asana
    assigned to you; approve it, or request changes with a note.
  - Each question line keeps `_with_task`: once its decisions carry the subtask
    link, a re-render links the subtask beside the question.
- The 65,536-character cap and the follow-up comments for Reproduce blocks are
  unchanged (GitHub caps a comment like a body). Messages say "the comment", not
  "the issue".
- The questions JSON and the open items' file stay in `reviews/`, committed and
  linked as today.
- New: `ask-owner` writes 1 subtask draft per question to
  `<cache>/<first file's key>/owner-subtasks.md` and names it on stderr. Each
  draft carries the title template with the 4 labels to choose from, a line 1
  placeholder for the reason, line 2 filled in, a line 3 placeholder for the
  comment link, and a line 4 placeholder used only with `(fix the source)`. The
  analyst and Claude fill in the proposed answer and reason.
- The stderr reminder and `report.py`'s "Fill in `task` once the review issue
  posts" become: once the subtasks exist, set each question's decisions' `task`
  to its subtask link. `report.untasked` keeps its rule (a `domain_owner`
  decision with no task).
- Comments and docstrings that say "review issue" (`config.py` near `CALLS`,
  `decisions.decisions_fingerprint`, `sort.py`, `compare.py`, `review.py`,
  `answers.py`) are updated to the comment and the subtask.

### `record-answers` (choice 2)

- Input: unchanged shape, 1 fenced `json` block, a list of
  `{question, decisions, call, note, approval, task?}`. Claude builds it in the
  session scratchpad by copying from approved subtasks: `question` and
  `decisions` from line 2, `call` from the title's label, `note` from line 1,
  `approval` from the subtask's link, and `task` from line 4 of a
  `(fix the source)` subtask.
- `approval` is required on every answer: an `https://app.asana.com/` link.
- `note` is required on every answer (line 1 always exists).
- `call` must be 1 of the 4 labelled calls; `domain_owner` is refused, since an
  approved subtask always proposes 1 of the 4.
- The reason written is `<old reason> Owner: <note> (approved: <link>)`; the
  "already recorded" check compares against that whole suffix.
- `task` is unchanged: `tasks.cube_fix` for `fix_cube`, `tasks.dashboard_fix`
  for `fix_dashboard`, the answer's own `task` for `fix_source` (required, an
  `https://` link or `#<issue>`; now usually a subtask under the fixes task),
  and the decision's own task (the approval subtask) for `deliberate`.
- CLI: `--comment <file>` becomes `--answers <file>`; `--author` is dropped (who
  approved is in Asana, and the reason links it). The printed header names the
  answers file instead of the author.
- `answers.answered` is unchanged: it writes `call`, `reason`, `task`, and
  `answer` on a cause or formula decision.

### `config`

No rule change: `TASK_REF` already accepts any `https://` link. New test: a
`domain_owner` decision whose `task` is an Asana task link loads. The
`test_domain_owner_task_can_wait_for_the_review_issue` test is renamed for the
subtask.

### `asana_sync.py`

No logic change expected: a row's nearest work item is already any synced
`#NNNN |` task with a type scope, so a row under a PR task under the build task
reads its status from that PR. The builder confirms this with a test, and
updates the "work issue" wording in its docstring and its "Not live yet under a
work issue" report line to "PR task". Run `test_asana_sync.py` if it changes.

### Tests

Update the tests that assert on the owner review issue (`test_report.py`'s
`test_review_issue_*` and `test_a_review_*`, `test_cli.py`'s
`test_ask_owner_says_which_tasks_to_fill_in` and `record-answers` tests,
`test_answers.py`'s `parse_answers`/`answer_changes` tests) and add tests for:
the comment marker and closing ask; the subtask drafts file; `approval` required
and Asana-only; `domain_owner` refused; the reason suffix and its idempotence;
`--answers` and no `--author`.

Suite: `uv run --with duckdb pytest tests/scripts/cube_validation -q`, plus
`uv run pytest tests/scripts/test_asana_sync.py -q` if `asana_sync.py` changes.

## Skill and guide changes

### `cube-validation`, steps 7 to 9

- Step 7: an issue opened for a call is only a Cube-fix issue
  (`Refs #<validate>`); a `fix_source` call gets a subtask under the fixes task,
  not a GitHub issue.
- Step 8: `ask-owner` prints the comment. Commit and push the `reviews/` files,
  show the analyst the draft, post it with `mcp__github__add_issue_comment` on
  the validate issue. Then fill in each subtask draft with the analyst, create
  the decisions task if missing and 1 approval subtask per question under it
  (`create_tasks`, `resource_subtype: approval`, assigned to the owner; for a
  `(fix the source)` proposal, its fix-source task under the fixes task first),
  make the validate task depend on each, set each question's decisions' `task`
  to its subtask link, commit, re-render and edit the comment so each question
  links its subtask (`gh api -X PATCH .../issues/comments/<id>`). A later round
  for the same domain edits that domain's comment in place.
- Step 9: on request, list the decisions task's subtasks with
  `approval_status: approved` that are not yet recorded (no `(approved: <link>)`
  in their decisions' reasons), build the answers file from them, run
  `record-answers` without `--yes`, show the changes, then with `--yes`, and
  draft the PR (a commit on the dashboard's open validation PR, else a new PR
  with `Refs #<validate>`). Write these steps so a scheduled job could later
  follow them unchanged. A subtask with changes requested or rejected: tell the
  analyst; nothing is written. An approved subtask is skipped when every
  decision on its line 2 already carries its `(approved: <link>)`. One whose
  decision ids are gone or no longer `domain_owner` (re-decided since) is never
  recorded: it is listed for the analyst, every run, until they close it out by
  hand (Claude's call).
- Closing: no wave issues and no owner review issues; the validate issue closes
  with the results PR once every question is recorded and nothing is left with
  the analyst or uncovered.

### `cube-validation-answers` (choice 4)

The owner reads the latest `## Owner review` comment on the validate issue and
the questions JSON it links, walks through each question as today, then sees the
matching approval subtask's proposed answer. Per subtask: approve, or request
changes with a note saying what they want instead. Claude sets `approval_status`
and adds the note through the Asana MCP on the owner's confirmation, or the
owner does it in Asana. A different answer becomes a new subtask from the
analyst; the owner's session never creates one. The answers comment and step 5's
`fix_source` GitHub issue go away. Legacy: an older owner review issue with an
answers comment is still read as today.

### `cube-builder` (choice 5)

- Kickoff: opens the 2 issues; both link the dashboard's Asana task; the
  validate issue names the build issue. "Hub" is renamed "build issue".
- Plan: no work or wave issues. The build issue's body holds the inventory, the
  sheet map, and the planned PRs (type, table or view, owner, fields). A sheet
  marked `needs a decision` gets an approval subtask.
- Build: each PR says `Refs #<build issue>`; branches use the no-issue form.
- Sweep: nest each PR task under its build task, move its rows under it, and set
  the dependencies of _The tracking model_; complete a merged PR's task. Written
  so a scheduled job could later copy it.
- Midway check: an open PR found becomes a nested PR task; a need with no PR
  becomes a planned-PR row in the build issue, or a decision subtask.
- Close-out and Finish: no work issue tasks and no waves; validate runs once,
  after the last build PR merges. Today's wave 1 (validating sheets comparable
  before any build) is dropped on purpose; each build PR's own check (_Build_
  steps 5 to 8) stays.
- _Items shared across dashboards_: "work issue" becomes "PR".

### Guides and catalogs

`docs/guides/cube-dashboard-build.md` (sections from _Where the work shows up_
to _Starting from a dashboard already in progress_, including _Validate a wave_
and the GitHub and Asana sections), `docs/guides/cube-validation.md` (_The
owner's side_, _Decisions_), and `scripts/CLAUDE.md`'s `cube_validation/` row
(`ask-owner` drafts the owner comment and subtasks).

### In-flight dashboards

The guides' _Starting from a dashboard already in progress_ says: close open
wave issues into the validate issue (as Literacy's 2 waves closed into #6671),
leave open work issues until their PRs merge, and use the new flow from the next
step on. Doing that for STAT, CARAT, APM and Literacy is an analyst action after
this merges, not part of this PR.

## Commits and process

- Skill and guide edits and code and test changes go in separate commits.
- #6716's body gains this scope (Cristina approved the edit; she sees the draft
  first).
- Merge `origin/main` before pushing. Show Cristina the diff before pushing.
  Nothing posts to GitHub or Asana without her OK.

## Left to the builder

- Function and helper names inside `report.py` and `review.py` beyond
  `render_owner_comment`.
- The exact wording of the comment's closing ask and of the drafts file, within
  the format above.
- Test names, and whether existing review tests are edited or replaced.
