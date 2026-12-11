# Moving a dashboard to Cube

Moving a dashboard to Cube rebuilds, in Cube, every measure and dimension that a
Tableau dashboard uses. Then it shows that each one matches the dashboard. This
page walks through every step, so you know what to expect before you start.
Claude does the work with 2 skills: `cube-builder` plans and builds, and
`cube-validation` checks the numbers. The [Cube Validation](cube-validation.md)
guide covers the validator in depth.

**Jump to:** [The process at a glance](#the-process-at-a-glance) ·
[2 checks](#2-checks-build-check-and-validation) · [Kickoff](#kickoff) ·
[Plan](#plan) · [Build](#build) · [Midway check](#midway-check) ·
[Validate a wave](#validate-a-wave) ·
[Verdicts and the Asana sync](#verdicts-and-the-asana-sync) ·
[What you will see in GitHub](#what-you-will-see-in-github) ·
[What you will see in Asana](#what-you-will-see-in-asana) ·
[Commands you run yourself](#commands-you-run-yourself)

## Who is involved

- The analyst runs both skills with Claude, approves every plan and post, and
  runs the Asana sync.
- The data engineer owns and reviews the dbt work: new columns or a new mart. An
  analytics engineer reviews Cube pull requests (PRs) that add dimensions, joins
  or a cube.
- The dashboard owner answers the questions only they can settle, in their own
  Claude Code session.

## Where the work shows up

- GitHub: each dashboard has a hub issue and a validate issue. Under the hub
  sits 1 work issue per planned PR. Under the validate issue sit at most 2 wave
  issues, "comparable now" and "after builds", and under each wave its owner
  review issues. A dashboard whose sheets are all of one kind has no wave
  issues, and its owner reviews sit under the validate issue.
- Asana: the dashboard's task in "Data Marts + Semantic Layer" holds the synced
  task of each issue and PR, plus 1 row per measure or dimension.
- Git: the validation files in `src/cube/validation/`, 1 per Cube view the
  dashboard reads, and their committed verdicts in
  `src/cube/validation/verdicts/`.
- The semantic layer status page counts the rows "ready" in Cube (ticked done)
  and shades the ready metrics tagged `validated` as "Ready and validated".

Claude posts and edits only what you approve. Text in GitHub and Asana names
fields, Cube members and counts, never a student or a staff member. A count
under 10 reads `<10`.

## The process at a glance

| Step                           | What Claude does                                                                                                                        | What you decide or approve                                                      | What it creates or changes                                                                                          |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| 1. Kickoff                     | Finds the dashboard's Asana task and any open hub or validate issue, and drafts the missing ones                                        | The issue drafts                                                                | The hub and validate issues, and their Asana tasks under the dashboard task                                         |
| 2. Inventory and duplicates    | Lists every field the workbook uses, has a fresh reviewer check the list, matches each field to Cube, and searches Cube for look-alikes | Each disagreement in the inventory, and each duplicate verdict                  | Working files in `~/.cache/cube-validation/<slug>/`, never in git                                                   |
| 3. Sheet map                   | Maps each published sheet to the Cube view it reads, its validation file and its state                                                  | Each sheet marked `needs a decision`                                            | A table for the hub issue                                                                                           |
| 4. Plan                        | Sorts the missing pieces into tiers, adopts open issues and PRs, splits the rest into work issues, and groups the sheets into waves     | The whole plan: tiers, work issues with owners and due dates, waves, Asana rows | Work issues under the hub, wave issues under the validate issue, the hub body, and rows under work issue tasks      |
| 5. Build                       | Opens 1 PR per work issue, dbt before Cube, checks each piece against a local Cube, and checks it again in production after it merges   | Each PR before it opens                                                         | PRs that close their work issues, and comparisons and verdicts on the dashboard's validation branch                 |
| 6. Sweep                       | Lists every issue and PR tied to the hub and validate issues, and proposes a parent for each Asana task that has none                   | The placements and blocked-by links                                             | Asana parents and blocked-by links                                                                                  |
| 7. Validate a wave             | Runs `validate` against production, explains each difference with you, drafts decisions, and drafts the owner review                    | Each explanation, each batch of decisions, and the owner review draft           | Explanations and decisions in the validation file, and an owner review issue under the wave (or the validate issue) |
| 8. Verdicts and the Asana sync | Commits the verdicts with the decisions, and refreshes the member list from production Cube                                             | You merge the validation work, then preview and apply the sync                  | Rows ticked done and tagged `validated` in Asana                                                                    |
| 9. Close-out and finish        | Proposes completing finished tasks, updates the sheet map, reports wave 2 groups ready to run, and records the result                   | Each completion, and the final result on the dashboard task                     | Completed Asana tasks, an updated hub, and a closed validate issue                                                  |

## 2 checks: build check and validation

Each piece of work gets 2 checks. They answer different questions, so do not
read a build check as validation.

|                       | Build check                                                                         | Validation                                                                               |
| --------------------- | ----------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| When                  | Before the PR merges                                                                | After the PR merges, for that piece; and per wave, for whole sheets                      |
| The question          | Is this change right?                                                               | Does production match the dashboard?                                                     |
| What runs             | A rebuild check and `compare` of the piece, against a dev dbt build or a local Cube | `validate` against the production marts and production Cube                              |
| Where the result goes | The PR description, as the `Cube:` and `Fact:` lines                                | Committed verdicts, which become the `validated` tag and the "Ready and validated" shade |
| Verdicts              | Never: a dev build or a local Cube never writes verdicts                            | Yes                                                                                      |

When the build check passes and validation fails, production differs from what
Claude tested. That is real news: tell Claude, and find out why.

## Kickoff

Start by asking Claude to "build `<dashboard>` in Cube".

What Claude does:

- It finds the dashboard's task: a top-level task tagged `dashboard` in "Data
  Marts + Semantic Layer". The task's gid (Asana's id for it) is the
  `<dashboard gid>` you pass to the sync.
- It searches open issues for the hub and the validate issue, and reuses any it
  finds.
- It drafts each missing issue: the hub,
  `feat(cube): build <dashboard> in Cube`, and the validate issue,
  `test(cube): validate <dashboard> in Cube`.

What you approve: the drafts. The hub body starts short: the dashboard, a link
to its Asana task, and what comes next. The plan fills in the rest.

What it leaves: 2 issues. After the [sweep](#sweep), their synced Asana tasks
sit under the dashboard task. They also stay in the TEAMster project.

## Inventory and duplicate checks

What Claude does:

- It reads the dashboard's domain skill when one exists, such as `ddi-stack` for
  DDI Suite.
- It saves Cube's member list with `members`. It downloads the workbook's XML
  without its extract, so no student data lands on disk.
- `inventory-workbook` lists every field in the workbook with its role: measure,
  cut, filter or parameter.
- A fresh reviewer agent reads the workbook and the 2 lists, and nothing else,
  so Claude's guesses do not steer it. It sorts each field into 1 group: in Cube
  under another name, a plain `rpt` column Cube lacks, a workbook calculation
  with business logic, or presentation only.
- Claude reads every Asana row below the dashboard task, at any depth.
- `inventory` joins all of this with the dashboard's section of the gap catalog
  into 1 table: field, kind, Cube member, sources and disagreement.

Before it calls any field missing, Claude searches the Cube model files. The
member list shows views only, so a member on a cube that no view exposes does
not appear there. A member with the same name is a candidate, not a match.
Claude shows what it counts beside what the dashboard counts, and proposes 1
verdict:

- the same students, already in the dashboard's view: reuse it;
- the same students, on a cube the view does not include: add that cube to the
  view;
- different students: a new measure, named for the students it counts.

What you decide: every inventory row with a disagreement, and each duplicate
verdict.

What it leaves: working files in `~/.cache/cube-validation/<slug>/`, never in
git. Claude posts nothing in this step.

## Sheet map

Claude lists every sheet on the dashboard's published dashboards. Sheets on
unpublished dashboards get 1 line, as out of scope. Each sheet gets 1 row:
`| Sheet | Measure needed | View | Validation file | State |`. The state is 1 of
3:

- `comparable now`: 1 Cube view carries the sheet's measure, dimensions and
  filters. Claude can write the comparison, but it may still not match.
- `blocked by #<work issue>`: a missing piece. Before the plan opens issues, the
  row names the piece.
- `needs a decision`: a question for you or the dashboard owner.

The validation file follows the [naming rule](cube-validation.md#who-does-what):
1 file per Cube view the dashboard reads.

Every sheet on the map ends as a comparison or a `not_compared` entry, and
`validate` checks it (see [Sheet coverage](cube-validation.md#sheet-coverage)).

What you decide: each `needs a decision` row.

What it leaves: a table that goes into the hub body. Close-out keeps it current.

## Plan

Claude puts each missing piece in the shallowest tier that builds it. Deferred
Asana rows are listed, not planned.

| Tier | What it needs                                           |
| ---- | ------------------------------------------------------- |
| 1    | Nothing new: a comparison and its rebuild check         |
| 2    | New Cube members over columns a mart already has        |
| 3    | New columns on an existing fact or dimension, then 2    |
| 4    | A new cube over an existing mart                        |
| 5    | A new fact table: a new dbt mart, then everything above |

Claude confirms that a mart has a column before it places a field in tier 2. A
column found only in an `rpt_` or `int_extracts__` model is tier 3 or deeper.
Its logic moves upstream, which can change counts, so the dashboard owner
confirms the move.

Then Claude:

- searches open issues and PRs for each planned piece, and adopts each one that
  builds it as a work issue;
- splits the rest into work issues, 1 per PR type and table or view, each with a
  suggested owner, a due date that fits the dashboard's due date, and the fields
  it ships;
- plans a build that several dashboards need once (see
  [Items shared across dashboards](#items-shared-across-dashboards));
- splits the sheet map's rows into at most 2 waves, across every view. Wave 1,
  "comparable now", holds every sheet Cube can already answer that no planned
  build touches, and runs before any build. Wave 2, "after builds", holds every
  other sheet, grouped by blocker; each group runs once its blockers close. A
  sheet Cube can answer today but whose view or marts a planned build changes
  goes to wave 2, so it is validated once, after that build. A dashboard whose
  sheets are all of one kind gets no wave issues: the validate issue holds its
  sheets.

What you approve: the hub draft. Claude posts nothing until you approve. The
draft holds:

- the inventory table;
- the sheet map;
- your decisions;
- the plan by tier;
- the work issues, with owners and due dates;
- the wave issues, if any;
- the Asana changes.

After you approve, Claude:

- opens each new work issue as a sub-issue of the hub, assigned to its owner;
- opens each wave issue as a sub-issue of the validate issue;
- after the sweep, sets each work issue task's assignee and due date in Asana,
  and links each Cube work issue task as blocked by its dbt work issue task;
- moves each row under the work issue task whose PR ships it. That is the Cube
  work issue when a dbt one comes first. A row moves and is never copied, so 1
  field has 1 row.

What you run: the [Asana sync](#commands-you-run-yourself), first as a preview,
then with `--apply`. Until it runs, a moved row shows its old status.

## Build

Claude builds the shallowest tier first, 1 PR type at a time. Each PR body says
`Closes #<work issue>`. A dbt PR merges before the Cube PR that reads its
column.

| PR type | What it changes                           | Reviewer           |
| ------- | ----------------------------------------- | ------------------ |
| YAML    | New measures over members already present | simple review      |
| Cube    | New dimensions, joins, a new cube         | analytics engineer |
| dbt     | New columns or a new mart                 | data engineer      |

For each PR, Claude:

1. builds a dbt change into your dev dataset, `zz_<user>_kipptaf_marts`;
2. starts a local Cube over the PR's model and points it at that dev build;
3. checks that the new members appear. A `same SQL` line means a new measure
   repeats an existing one, so Claude drops it and reuses the existing one;
4. adds a comparison to the dashboard's validation file, on the dashboard's own
   validation branch, never in the builder PR;
5. runs `read-sheet`, `rebuild-sheet` and `compare` for that comparison;
6. writes the PR description: what it checked, the moment, the branch, and the
   `Cube:` and `Fact:` lines that `compare` printed.

Those steps are the build check, and they never write verdicts. After the PR
merges and production has built it, Claude validates the piece:

1. It runs `validate <file> --comparison <id> --local-main` for the same
   comparison against the production marts on `main`'s model. `--comparison`
   forces it: a mart's SQL change moves no fingerprint, so a plain `validate`
   would report everything current. Claude reads the run's `Cube Cloud` line,
   which says whether Cube Cloud serves that model, before it writes the
   production result.
2. It commits the updated verdict file on the dashboard's validation branch.
3. It updates the PR description with the production result.

That run writes verdicts for the piece's members right away. Validation still
checks whole sheets.

A PR or issue that no work issue covers says `Refs #<hub>`. Claude keeps its
branch unlinked from the hub, since a linked branch closes the hub when its PR
merges.

What you approve: each PR before Claude opens it. The reviewer in the table
merges it.

## Sweep

The sweep keeps Asana in step with GitHub. Claude runs it at the start of each
builder session and at the end of each step: kickoff, plan approval, and each PR
opened or merged. It also runs before `ask-owner` runs and after the owner
review posts. It uses no token of yours.

Claude lists these items, open, closed and merged:

- the hub and validate issues, and their sub-issues;
- the work issues the hub's plan names by reference;
- the owner review issues;
- the PRs that close or ref each work issue;
- anything else that refs the hub or the validate issue.

Then it finds each one's synced `#NNNN |` task in TEAMster and proposes a parent
for any task that has none.

| Synced task                           | Proposed parent                                           |
| ------------------------------------- | --------------------------------------------------------- |
| Hub issue or validate issue           | The dashboard task                                        |
| Work issue                            | Its home hub's task, which can be another dashboard's hub |
| A PR that closes or refs a work issue | That work issue's task                                    |
| Wave issue                            | The validate task                                         |
| Owner review issue                    | Its parent's task: a wave, or the validate issue          |
| Cross-dashboard epic                  | None: it stays at the top of TEAMster                     |
| Anything else                         | The hub task or the validate task                         |

Claude never moves a task that already has a parent, so a move you made by hand
stays. It also reports each blocked-by link that a wave task lacks.

What you approve: the placements and the links.

What you run: the sync, when rows were created or moved.

When the sweep finds a closed work issue whose task is not complete, it also
runs [close-out](#close-out-and-finish).

## Midway check

Ask Claude "where does `<dashboard>` stand?" at any point in the build. Claude
also runs it before each wave starts. It finds work that changes what a wave
will compare but never refs the hub: another builder's PR on the same fact, an
issue filed from another project, or a decision that moved a field to another
issue.

Claude checks 4 things:

- the sweep's issues and PRs;
- every open PR, whoever opened it, that changes a view, cube or mart the
  dashboard reads, or a dbt model up to 3 levels upstream of those marts;
- open issues that name those marts or views, or the dashboard's subject;
- which fields are on `main` in Cube today.

It reports, for each wave sheet group: what is built, what is in flight and who
has it, what waits on an issue, and what is needed with no issue or PR. It also
names where the hub's plan or a wave's blockers no longer match what happened.

What you approve: the edits to the hub and wave issues that the report implies.
A sheet group with a needed field that has no issue or PR waits for your call
before its wave runs.

## Validate a wave

Wave 1 runs before any build. Wave 2 (or, with no wave issues, the validate
issue's sheet groups) runs 1 group at a time: close-out reports each group whose
blockers have closed. Each sheet is validated once, after the last build that
changes what it reads. The work goes on the dashboard's validation branch.

Claude runs [the validator's steps](cube-validation.md#the-steps) with you:

1. It finds each sheet's field, reads the sheet, writes the comparison and
   rebuilds the sheet.
2. It runs `validate` against production.
3. It explains each difference with you, 1 cluster of rows at a time. It stops
   to ask you after 2 failed guesses or about $0.50 spent on 1 cluster. It shows
   you each explanation and waits for your OK.
4. It drafts a reason for every item, and you approve them as 1 batch, such as
   "approve all but 2 and 6". [Decisions](cube-validation.md#decisions) lists
   the calls.
5. It drafts the owner review. `ask-owner` writes the questions file, which
   Claude commits and pushes, then prints the issue body for you to read.
6. It posts the owner review,
   `Validate <dashboard> in Cube: owner review <YYYY-MM-DD>`, as a sub-issue of
   the wave issue (or the validate issue, when there are no waves), with
   `Refs #<validate>`.
7. The owner answers in their own session by saying "walk me through issue #N".
   See [the owner's side](cube-validation.md#the-owners-side).
8. You tell Claude to "pick up the answers on #N" and name the owner's comment.
   Claude shows you the changes, and writes them after you confirm.

An issue opened for a fix, such as a source data issue or a Cube fix, says
`Refs #<validate>`. The `describe` step drafts a sentence for each measure that
differs on purpose, and its PR also says `Refs #<validate>`.

Runbook step 9 of the
[`cube-validation` skill](https://github.com/TEAMSchools/teamster/blob/main/.claude/skills/cube-validation/SKILL.md)
says when each owner review, wave and validate issue closes. A wave closes when
every comparison in it passes or is settled by a decision and its owner reviews
are closed.

Commands that need Tableau or Cube credentials run through a short test file
that Claude writes in the main checkout and deletes. You do not run them.

## Verdicts and the Asana sync

A verdict is a pass or a fail for a Cube member. `sort`, `decide`,
`record-answers` and `reapply` write the verdicts to
`src/cube/validation/verdicts/<key>.json`. The file holds member names,
comparison ids and decision calls, never rows.

- Only a production run writes the file. A dev build or a local Cube does not
  change it.
- A production `compare` marks the file out of date until the next `sort`, and
  an out-of-date file fails every member. `validate` runs the `sort` after its
  `compare`.
- The validation file needs an `asana_dashboard: <gid>` key, the dashboard
  task's gid. The sync tags rows only from files that have it.
- How a member passes or fails is in
  [the validator's steps](cube-validation.md#the-steps).

The steps run in this order:

1. Claude commits the verdict file on the validation branch: with the decisions
   after a wave, or alone after a piece's production check.
2. You merge the validation work. The sync reads verdicts from `origin/main`
   only.
3. Claude runs `members` against production Cube.
4. You run the sync with `--members` as a preview. Claude shows you its report.
5. You run it again with `--apply`.

The sync ticks a row done when every member the row names is on a view in
production Cube. It tags the row `validated` when the verdicts show Cube matches
the dashboard. A row shared by several dashboards stays untagged while any of
their comparisons on it fail. Claude never ticks a row through Asana itself:
that rule lives only in `scripts/asana_sync.py`.

## Close-out and finish

Close-out runs for each closed work issue, and again after verdicts merge.
Claude:

1. refreshes the member list from production Cube, never a local one;
2. asks you to preview and apply the sync with `--members`;
3. proposes completing each work issue task whose issue is closed and whose rows
   are all done;
4. relays each row that is "Not live yet". A row merged on `main` but not in
   production means the Cube Cloud deploy is behind or failed;
5. drafts the sheet map edit: a `blocked by` row turns `comparable now` when no
   other blocker is left. It reports each wave 2 group whose blockers are all
   closed;
6. reports the dashboard ready to finish when every work issue task under the
   hub is complete.

To finish, Claude runs each remaining wave 2 group as its blockers close. The
dashboard is recreated in Cube when every row bound for Cube is ticked done and
tagged `validated`. A row bound for Cube is any row that is not deferred and not
staying in Tableau. When the validate issue closes, Claude records the result on
the dashboard's Asana task after you approve.

What you approve: each completion, each hub edit, and the final result.

## What you will see in GitHub

| Issue        | Title                                                                           | Parent                                                        |
| ------------ | ------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| Hub          | `feat(cube): build <dashboard> in Cube`                                         | None                                                          |
| Validate     | `test(cube): validate <dashboard> in Cube`                                      | None                                                          |
| Work issue   | `feat(dbt): <what> · <table or view>` or `feat(cube): <what> · <table or view>` | The hub                                                       |
| Wave 1       | `Validate <dashboard> in Cube: wave 1, comparable now`                          | The validate issue                                            |
| Wave 2       | `Validate <dashboard> in Cube: wave 2, after builds`                            | The validate issue                                            |
| Owner review | `Validate <dashboard> in Cube: owner review <YYYY-MM-DD>`                       | Its wave issue, or the validate issue when there are no waves |

A dashboard gets both waves only when it has sheets Cube can answer now and
sheets that wait on a build. Otherwise it gets none, and the validate issue
lists its sheets.

They nest as GitHub sub-issues:

```text
#H  feat(cube): build <dashboard> in Cube
├── #D  feat(dbt): <what> · <table>
└── #C  feat(cube): <what> · <view>
#V  test(cube): validate <dashboard> in Cube
├── #W1 Validate <dashboard> in Cube: wave 1, comparable now
│   └── #O  Validate <dashboard> in Cube: owner review <YYYY-MM-DD>
└── #W2 Validate <dashboard> in Cube: wave 2, after builds
```

A work issue that already has another GitHub parent stays there. See
[Items shared across dashboards](#items-shared-across-dashboards).

Each body links back with 1 of these lines:

- A work issue: `Refs #<hub>`.
- A planned PR: `Closes #<work issue>`.
- An unplanned PR or issue for the build: `Refs #<hub>`.
- Wave 2: 1 `Blocked by #<work issue>` line per blocker.
- An owner review, a fix issue from validation, or the `describe` PR:
  `Refs #<validate>`.

## What you will see in Asana

After kickoff and plan approval, the dashboard task in "Data Marts + Semantic
Layer" looks like this:

```text
<dashboard>                                        tag: dashboard
├── #H | feat(cube): build <dashboard> in Cube     hub
│   ├── #D | feat(dbt): <what> · <table>           work issue: owner, due date
│   │   └── #P | <PR title>                        the PR that closes #D
│   ├── #C | feat(cube): <what> · <view>           blocked by #D
│   │   ├── #Q | <PR title>                        the PR that closes #C
│   │   ├── <row>                                  tag: measure
│   │   └── <row>                                  tag: dimension
│   └── #R | <PR title>                            an unplanned PR that refs #H
├── #V | test(cube): validate <dashboard> in Cube  validate
│   ├── #W1 | Validate <dashboard> in Cube: wave 1, comparable now
│   │   └── #O | Validate <dashboard> in Cube: owner review <date>
│   ├── #W2 | Validate <dashboard> in Cube: wave 2, after builds   blocked by its work issues
│   └── #F | <fix issue title>                     an issue that refs #V
├── <row>                                          Cube already has it: ticked
└── <deferred row>
```

- A row is 1 measure or dimension the dashboard needs. It sits under the work
  issue task whose PR ships it, and it stays there when the PR opens.
- A row Cube already has sits directly under the dashboard task, ticked. So does
  a deferred row, which is not planned.
- An open row takes the tag `needs-data` or `needs-cube` from the work above it.
- A ticked row is "ready": every Cube member it names is live. The status page
  counts these as "ready in Cube".
- A row tagged `validated` passed validation: the committed verdicts pass every
  member it names. The status page shows a ready metric with this tag as "Ready
  and validated", and shows no validated state for a dimension.

## Items shared across dashboards

An Asana task has 1 parent, and so does a GitHub issue. So each shared item has
1 home, and every other dashboard points to it.

- A shared row: there is 1 row per Cube member. It sits under the work issue
  task that builds it, or, when Cube already has it, directly under the first
  dashboard that needed it. Its `Used by:` line names every dashboard it serves,
  and the sync and the status page count it for each one.
- A shared work issue: its task sits under the hub task of the dashboard due
  first. Each other dashboard's plan lists it by reference. The sweep links each
  of their waiting wave tasks to it as blocked by it, after you approve.
- A cross-dashboard epic: its task stays at the top of TEAMster, under no
  dashboard. Each slice of it is a work issue, placed by the rule above.
- A deferral counts for 1 dashboard only. A row no other dashboard needs sits
  under the deferring dashboard's task with a `Deferred:` line. A row another
  dashboard needs stays with that dashboard's work. Claude removes the deferring
  dashboard from the row's `Used by:` line, and the deferring hub's plan notes
  the deferral.

## Commands you run yourself

The Asana sync is the only command that needs your own credentials. It needs
your Asana personal access token, `ASANA_PAT`. Run it in your terminal, from a
teamster checkout, since it fetches `origin/main`. Load the token without
showing it or saving it to your history:

```bash
read -rs ASANA_PAT && export ASANA_PAT
```

After rows move, such as at plan approval, preview the change, then apply it:

```bash
uv run --with requests python scripts/asana_sync.py --only <dashboard gid>
uv run --with requests python scripts/asana_sync.py --only <dashboard gid> --apply
```

At close-out and after verdicts merge, Claude first runs `members` against
production Cube. Then preview and apply with the member list it wrote:

```bash
uv run --with requests python scripts/asana_sync.py --only <dashboard gid> --members ~/.cache/cube-validation/members.json
uv run --with requests python scripts/asana_sync.py --only <dashboard gid> --members ~/.cache/cube-validation/members.json --apply
```

The `--members` run stops before any change when the member list came from a
Cube other than production. Ask Claude to run `members` again.

## Starting from a dashboard already in progress

- Existing issues: kickoff reuses an open hub or validate issue. A wave issue or
  an owner review issue is a sub-issue, not the validate issue.
- Existing issues and PRs that build a planned piece: the plan adopts each one
  as a work issue. A PR that closes no issue gets a new work issue, and Claude
  adds `Closes #<work issue>` to its body. An issue that already has a GitHub
  parent, such as another dashboard's hub or a cross-dashboard epic, stays
  there, and the plan lists it by reference.
- A validation file named for its Cube view: rename it once to the dashboard's
  name, with its explanations, review files and run cache. Follow _Renaming an
  existing validation file_ in the
  [`cube-validation` skill](https://github.com/TEAMSchools/teamster/blob/main/.claude/skills/cube-validation/SKILL.md).
  Run `compare` again before `explain` or `sort`.
- A run saved before verdict files existed: run a fresh production `validate`
  before any verdicts can be written.
- Rows on older tasks: the inventory reads rows at any depth, including rows on
  table tasks and under earlier build tasks. At plan approval each row moves
  under its work issue task and keeps its tag, its `Use:` and `Used by:` lines
  and its member names. A row that leaves a table task gets a `Needs: data` or
  `Needs: cube` line. Claude closes a table task with no rows left.
- Claude never creates `PR (dbt|Cube): …` placeholder tasks or "Confirm" tasks.
  Each planned PR is a work issue.

## Where to go next

- How the validator works, step by step: [Cube Validation](cube-validation.md)
- The builder's runbook:
  [`.claude/skills/cube-builder/SKILL.md`](https://github.com/TEAMSchools/teamster/blob/main/.claude/skills/cube-builder/SKILL.md)
- The analyst's validation runbook:
  [`.claude/skills/cube-validation/SKILL.md`](https://github.com/TEAMSchools/teamster/blob/main/.claude/skills/cube-validation/SKILL.md)
- The owner's runbook:
  [`.claude/skills/cube-validation-answers/SKILL.md`](https://github.com/TEAMSchools/teamster/blob/main/.claude/skills/cube-validation-answers/SKILL.md)
- The Asana sync:
  [`scripts/asana_sync.py`](https://github.com/TEAMSchools/teamster/blob/main/scripts/asana_sync.py)
- Building and testing Cube models: the [Cube](cube.md) guide
