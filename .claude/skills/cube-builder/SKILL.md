---
name: cube-builder
description:
  'Use when asked to build a dashboard in Cube, add a dashboard field, measure
  or dimension to Cube, or find what Cube lacks for a dashboard: "build
  <dashboard> in Cube", "recreate <dashboard> in Cube", "add <field> to Cube",
  "what''s missing from Cube for <dashboard>", or a gap catalog row marked
  `mart-ready`, `mart-missing` or `workbook-only`.'
---

# cube-builder

The builder inventories what a dashboard needs from Cube, plans the missing
pieces in tiers, and builds them as pull requests, each checked against the
dashboard (a rebuild check, then `compare`) before it merges. Each dashboard has
2 GitHub issues: the build issue, `feat(cube): build <dashboard> in Cube`, which
holds the inventory, the sheet map, the disagreements and the plan (the planned
PRs); and the validate issue, `test(cube): validate <dashboard> in Cube`, for
the validation. Nothing else opens as an issue for the build: a planned PR is a
row in the build issue's plan until it opens, then its own PR and synced Asana
task.

The commands live in `scripts/cube_validation/`. `members`, `rebuild-sheet` and
`compare` need credentials: run them through the `cube-validation` skill's
"Running a command" runner. `inventory-workbook` and `inventory` need none:
`uv run python -m scripts.cube_validation <command> ...` from the checkout that
holds the package. Keep the builder's working files in
`~/.cache/cube-validation/<slug>/`, never in git.

## Who owns what

- `cube-builder` (this skill) owns kickoff through plan approval, each PR's
  build check before it merges, the same comparison against production after it
  merges, _Sweep_ and _Close-out_.
- `cube-validation` owns whole-sheet validation: explain, decide, the owner
  review comment and the approval subtasks.
- The table under "2 checks: build check and validation" in
  `docs/guides/cube-dashboard-build.md` tells the 2 checks apart.

## Rules

- Claude posts and edits only what the analyst approved: the build and validate
  issues, comments, Asana tasks and dependencies, pull requests.
- Asana mirrors the approved plan. Under the dashboard's task in "Data Marts +
  Semantic Layer" (`1213735218595734`):
  - the **build task** (`#NNNN | feat(cube): build …`), which depends on every
    PR task nested under it. Under it:
    - the **PR tasks**, 1 per open or merged build PR (a shared one: _Items
      shared across dashboards_), each with the rows its PR ships. A Cube PR
      task depends on its dbt PR task.
    - the rows of a planned PR that has not opened yet.
    - the **decisions task** (`Type: Decision`), created the first time the
      dashboard needs one, always under the build task, never under a PR task:
      `asana_sync.py` reports a decisions task under a PR task. Under it, 1
      approval subtask per open question.
  - the **validate task** (`#NNNN | test(cube): validate …`), which depends on
    the build task and on each open owner approval subtask (line 2 starts with
    `Q`).
  - the **fixes task** (the validation file's `tasks.dashboard_fix`).
  - rows Cube already has and deferred rows, directly under the dashboard's
    task.

  Show each change first (the plan's in the build issue draft, a sweep's in its
  report) and make it after the analyst approves. Asana MCP mechanics:
  `.claude/context/claude_ai_Asana.md`.

- Never create a placeholder task for a planned PR, and never a "Confirm" task:
  a planned PR is a row in the build issue's plan until it opens.
- Claude never runs `scripts/asana_sync.py`. The analyst runs it in their own
  terminal with their own `ASANA_PAT`.
- GitHub and Asana text carries field and member names and counts, never a
  student's or staff member's name, number or row; counts under 10 read `<10`.
- A new student-level column (a tier, a bucket, a flag) is PII: tag it
  `config.meta.contains_pii: true` in its dbt YAML
  (`.claude/rules/ferpa-pii.md`).
- Tableau calls share one token with other sessions: make one Tableau call at a
  time, never in parallel.

## Items shared across dashboards

An Asana subtask has 1 parent, so each item has 1 home and every other dashboard
references it.

- A row: 1 per Cube member, under the PR task of the PR that builds it (under
  the build task while the PR is only planned), or, when Cube already has it,
  directly under the task of the first dashboard that needed it. Its `Used by:`
  line names every dashboard it serves; `asana_sync.py` and the status page
  count it for each, wherever it sits.
- A PR several dashboards need: its task nests under the build task of the
  earliest-due dashboard that needs it (tie: the build issue opened first), and
  that PR's `Refs` names that build issue. Every other dashboard's plan lists it
  by reference (a planned row of the home build issue, or `#<PR>`), its build
  task depends on the shared PR task, and its rows' `Used by:` lines gain that
  dashboard. _Sweep_ step 4 adds the dependency.
- A cross-dashboard epic issue: its task stays top-level in TEAMster, under no
  dashboard. Each slice is a PR placed by the rule above.
- A deferral is per dashboard. A row no other dashboard needs sits directly
  under the deferring dashboard's task with a `Deferred:` line. A row another
  dashboard needs stays with that dashboard's work: drop the deferring dashboard
  from its `Used by:` line and note the deferral in the deferring build issue's
  plan.

## Kickoff

Run when a build starts, before _Inventory_.

1. Find the dashboard's task: a top-level task tagged `dashboard` in "Data
   Marts + Semantic Layer". Its gid is the `<dashboard gid>` that
   `asana_sync.py --only` takes.
2. Search open issues for "build <dashboard> in Cube" and "validate <dashboard>
   in Cube"; reuse the build or validate issue if one exists. An older
   `Validate <dashboard> in Cube: wave …` issue is closed into the validate
   issue (as Literacy's 2 waves closed into #6671) after the analyst approves. A
   work issue stays open until its PR merges. An older
   `…: owner review <YYYY-MM-DD>` issue with no recorded answers has its
   questions asked again through `ask-owner`'s comment and approval subtasks.
   Open no new wave, work or owner review issues.
3. Draft each missing issue with the title from the intro and show the drafts;
   open them after approval. Both bodies link the dashboard's Asana task, and
   the validate issue's body names the build issue. The build issue body starts
   as a stub: the dashboard, the Asana link, and what comes next (inventory,
   then plan). _Plan_ adds the rest.
4. Run _Sweep_: it puts the synced build and validate tasks under the
   dashboard's task. They stay in TEAMster.

## Inventory

1. Read the dashboard's domain skill when one exists (DDI Suite: `ddi-stack`,
   which covers buckets and DDI tiers).
2. `members` writes `~/.cache/cube-validation/members.json`: each member's name,
   view, description, compiled SQL and fact.
3. Download the workbook's XML through the runner, with the `download_twb`
   snippet from the `cube-validation` runbook step 2 in place of its `cli.main`
   call, and write it to `~/.cache/cube-validation/<slug>/<slug>.twb`. It
   downloads without the extract, so no student data lands on disk.
4. `inventory-workbook <twb> > ~/.cache/cube-validation/<slug>/review.json`
   lists every field: caption, role (`measure`, `cut`, `filter`, `parameter`),
   formula with code groups expanded, sheets, and `presentation`.
5. Dispatch one fresh reviewer subagent with the `.twb`, `review.json` and
   `members.json` paths only: never the gap catalog, the Asana task, or your own
   guesses, so it is not anchored on them. It reports fields the JSON misses or
   gives the wrong role, and sorts each field into one group:
   - in Cube under another name: reuse it;
   - a plain `rpt` column Cube lacks;
   - a workbook calculation with business logic;
   - presentation only (a parameter, a URL, a permission field): ignored.

   Add the fields it found to `review.json` with the same keys, and show the
   analyst where it and the command disagree.

6. Read the rows at any depth below the dashboard's task: under PR tasks, under
   the build task (rows of a planned PR), and directly under the dashboard (rows
   Cube already has, and deferred rows), plus its retired notes. Rows another
   dashboard holds whose `Used by:` line links this one are its rows too. A
   dashboard not laid out yet (no PR tasks or rows under a build task) also has
   rows on table tasks whose `Used by:` line links it and under its blocked-by
   builds: read those too. Write `asana.json` as
   `[{"field": ..., "status": ...}]` with status `deferred` for a deferred row
   and `open` for every other row; leave retired items out.
7. Find the catalog file holding the dashboard's section:
   `rg -l '<slug>' docs/superpowers/plans -g '2026-10-02-cube-gap-catalog-*.md'`
   (the glob skips the index file, which names every slug) (DDI Suite:
   `2026-10-02-cube-gap-catalog-assessments.md`, slug `ddi_suite`).
8. `inventory <catalog file> <slug> --review review.json --asana asana.json`
   prints a markdown table (field, kind, member, sources, disagreement), then
   JSON. The member column is today's Cube; a catalog status is only where the
   catalog stood. The analyst decides every row with a disagreement.

## Sheet map

Build it right after _Inventory_. It says which sheets wait on a planned PR and
which need a decision, and goes in the build issue draft (_Plan_ step 3).

1. List every sheet on the dashboard's published dashboards. Sheets of the
   workbook's unpublished dashboards get one line naming them, as out of scope.
2. Write one row per sheet, grouped by dashboard:
   `| Sheet | Measure needed | View | Validation file | State |`. View is each
   Cube view the sheet reads; validation file follows the `cube-validation`
   naming rule. State is one of:
   - `comparable now`: one view carries the sheet's measure, dims and
     restricting filters. It means the comparison can be written, not that it
     will match.
   - `blocked by <planned PR row>` (or `blocked by #<PR>` for an open PR): the
     row in the build issue's plan that ships the missing piece, never an issue.
     Before _Plan_ lists the PRs, name the missing piece; the plan swaps in the
     row.
   - `needs a decision`: the question, for the analyst or domain owner.
3. Every sheet on the map ends as a comparison or a `not_compared` entry in a
   validation file; `validate` checks it.
4. _Close-out_ keeps the map current as PRs merge.

## No duplicates

Run these before the plan calls anything missing.

1. An empty member cell is not yet "missing". `/meta` shows views only, so a
   member on a cube no view exposes never reaches `members.json`. Search
   `src/cube/model/**/*.yml` for the field's name, its column and words from its
   meaning: `rg -n -i '<term>' src/cube/model`.
2. A same-named member on another cube or view is a candidate, not a match. Show
   the analyst what it counts (the key it counts, its table's grain, its
   filters) beside what the dashboard counts, and propose one verdict:
   - same population, already in the dashboard's view: reuse it, build nothing;
   - same population, on a cube the view does not include: add that cube to the
     view (tier 2), never a copy of the measure;
   - different population: a new measure, named for the students it counts,
     whose description says how it differs from the others.

   The analyst confirms each verdict before the plan is written.

Dimensions take both steps. A new measure also gets the same-SQL check in
_Build_ step 4.

## Plan

1. Put each missing piece in the shallowest tier that builds it. Deferred Asana
   items are listed, not planned (deferral is per dashboard: _Items shared
   across dashboards_).

   | Tier | What it needs                                           |
   | ---- | ------------------------------------------------------- |
   | 1    | Nothing new: a comparison and its rebuild check         |
   | 2    | New Cube members over columns a mart already has        |
   | 3    | New columns on an existing fact or dimension, then 2    |
   | 4    | A new cube over an existing mart                        |
   | 5    | A new fact table: a new dbt mart, then everything above |

   Before placing a field in tier 2, confirm a mart has its column:
   `rg -n '<column>' src/dbt/kipptaf/models/marts`, plus words from its meaning,
   since a mart may have renamed it. A catalog `mart-ready` is not proof. A
   column found only in an `rpt_` or `int_extracts__` model is tier 3 or deeper:
   its logic moves into the domain `int_` both read (A12), and it goes on the
   fact or dimension whose grain it varies at (`dbt-marts.md` _Grain_). Moving a
   default or a mapping changes counts, so the domain owner confirms it. A dbt
   PR adds the column, a Cube PR adds the dimension, and a comparison slices an
   existing measure by it.

   The catalog's `mart-missing` `nj_student_tier`, for one, is in the marts as
   `ela_bucket` and `math_bucket` on `dim_student_enrollment_status`.

2. Split the plan into planned PRs, 1 per PR type and table or view. A dbt PR is
   `feat(dbt): <what> · <table or view>`; a YAML or Cube PR is
   `feat(cube): <what> · <table or view>`, and a Cube PR that changes only a
   view names the view. A dbt PR comes before the Cube PR that reads its
   columns. Give each a suggested owner, a due date that fits the dashboard
   task's due date, and the fields it ships.

   First search open issues and PRs for each planned piece: by table, view and
   member name, and every issue or PR the build issue body references. An open
   PR that builds a piece is adopted as that planned PR: its body gains
   `Refs #<build issue>` after the analyst approves (never `Closes`). An open
   issue that covers a piece is read for what it says and linked from the plan;
   it does not become a work issue. Plan new PRs only for pieces nothing covers.

   A build several dashboards need is planned once; _Items shared across
   dashboards_ says where it lives. When another dashboard's build issue already
   holds it, this plan lists it by reference instead of planning it again.

3. Draft the build issue body: the `inventory` table, the sheet map, each
   disagreement with the analyst's decision, each duplicate verdict, the plan by
   tier, the planned PRs (type, table or view, owner, due date, fields,
   blocked-by; adopted PRs marked with their number), and the Asana changes that
   steps 5 and 6 make. Show the draft; update the build issue only after
   approval. The analyst approves owners and due dates with the plan.
4. Swap each `blocked by` in the sheet map for the planned PR row (or `#<PR>`)
   that ships the piece.
5. A sheet that `needs a decision` gets an approval subtask under the decisions
   task (created first if the dashboard has none, under the build task), created
   after the analyst approves the plan:
   - `create_tasks` with `resource_subtype: approval`, assigned to the person
     who decides.
   - Title: the proposed answer, with no label. Description line 1: the reason;
     line 2: `Plan · <sheet> · #<build issue>`; line 3: the link to the build
     issue. Line 2 starts with `Plan`, so `cube-validation` step 9 never reads
     it.
   - Its answer reaches the build issue's plan (an edit Claude drafts once
     `approval_status` is `approved`; never read `completed`), not a validation
     file. Give the description as plain `notes` (lines separated by newlines),
     and refer to the subtask by its `permalink_url` as `get_task` returns it.
6. Once _Sweep_ has put the build task under the dashboard's task, give the rows
   of each planned PR a home under the build task:
   - A row is moved, never copied: 1 field has 1 row. A row that already exists
     (on a table task, directly under the dashboard, under a blocked-by build)
     moves, keeping its `measure` or `dimension` tag, `Use:` and `Used by:`
     lines and member names.
   - A row moved off a table task gets a `Needs: data` or `Needs: cube` line
     matching the status its table's open stages gave it, and loses its links to
     the `mart:`, `cube:` and `view:` stages. Close a table task with no rows
     left.
   - A field with no row anywhere gets a new row under the build task.
   - When a planned PR opens, _Sweep_ moves its rows under its PR task, and the
     analyst sets the PR task's assignee and due date from the plan row.

   Then ask for the `asana_sync.py --apply` run in _Sweep_ step 7.

## Build

Build shallowest tier first, one PR type at a time. Every PR body says
`Refs #<build issue>`, never `Closes`, and its branch takes the root CLAUDE.md
no-issue form (`git worktree add -b <branch> <path> origin/main`): a branch
linked to the build issue with `gh issue develop` closes it when the PR merges.
Run _Sweep_ after each PR opens or merges.

Comparisons, explanations and decisions go in the dashboard's validation file
for the view the sheet reads (the sheet map's validation file column; naming in
`cube-validation`), on the dashboard's own validation branch, never in a builder
PR. Base that branch on the branch that carries the validator: `origin/main`
once the validator has merged, else the validator's branch. The runner's `PKG`
is the `scripts/cube_validation` of that branch's checkout.

| PR type | What it changes                           | Reviewer           |
| ------- | ----------------------------------------- | ------------------ |
| YAML    | New measures over members already present | simple review      |
| Cube    | New dimensions, joins, a new cube         | analytics engineer |
| dbt     | New columns or a new mart                 | data engineer      |

**A dbt PR merges before the Cube PR that reads its column.**

1. dbt PR: invoke `dbt-local-dev`, then
   `uv run dbt build --select <model>+ --project-dir src/dbt/kipptaf --target dev`
   builds the column into `zz_<user>_kipptaf_marts`.
2. Start a local Cube over the PR's model, per _Testing a model variant locally_
   in the `cube-ops` skill: the copy comes from the PR's worktree, and the
   server runs from the main checkout's `src/cube`. `cube-ops` covers starting
   it in the background. Use a Cube Cloud Dev Mode deployment only when the
   analyst asks for it.
   - Start the server with a throwaway `CUBEJS_API_SECRET=<local value>`.
   - In the runner, `monkeypatch.setenv` `CUBE_API_SECRET` to that same value
     and `CUBE_REST_URL` to `http://localhost:4000/cubejs-api/v1`.
3. While the column exists only in the dev build, redirect the copy's
   `sql_table` to `zz_<user>_kipptaf_marts` (never the working tree) and pass
   `--fact-dataset zz_<user>_kipptaf_marts` to `rebuild-sheet`, `compare`,
   `sort` and `explain`: each reads that build's run, kept apart from
   production's. Add `--keep-also-fact <table>` for each `also_facts` table the
   dev build lacks.
4. Before relying on the local Cube, copy
   `~/.cache/cube-validation/members.json` aside, then run `members` against it:
   the new members must be listed before any query bills. For a new measure, a
   `same SQL: <new>, <other>` line means it is `<other>` under another name:
   confirm in `members.json`, drop the new one and reuse `<other>`. Keep the
   local `members.json` through step 6, since `read-sheet` reads it; then
   restore the copy, or rerun `members` against Cube Cloud, before any later
   `inventory`.
5. On the validation branch, add the comparison that checks the piece by the
   `cube-validation` runbook steps 2 and 3. A new dimension is checked by
   slicing an existing measure by it (the new dimension mapped under `dims`).
   Give the comparison a `rows:` block whose grain leaves out the new dimension:
   otherwise a differing cell can never be covered and stays open. Slicing an
   existing measure brings back that measure's known causes; read them in the
   view's validation file before calling a difference a bug in the new piece.
6. Run the `cube-validation` runbook steps 4 and 5: `read-sheet`,
   `rebuild-sheet`, then `compare --comparison <id>`.
7. The PR description says what was checked, the moment, the branch, and the
   `Cube:` and `Fact:` lines `compare` printed.
8. After the PR merges and production has built it (the dbt production build, or
   the Cube Cloud deploy), run the same comparison against production:
   `validate <file> --comparison <id> --local-main` (the piece's comparison),
   without `--fact-dataset`. `--comparison` is required: a mart is a dbt table
   read as data, so its SQL change moves no fingerprint, and a plain `validate`
   would call everything current and rewrite verdicts from the pre-merge run.
   The run reads the production marts through `main`'s model; read the
   `Cube Cloud` line at the end, which says whether Cube Cloud serves that
   model, before writing the production result into the PR description. Commit
   the updated `src/cube/validation/verdicts/<key>.json` on the dashboard's
   validation branch and update the PR description. That run writes verdicts for
   the piece's members right away; _Finish_ still validates whole sheets.

## Sweep

Run at the start of each builder session for a dashboard and at the end of each
step (_Kickoff_, plan approval, each PR opened or merged). It goes through the
Asana and GitHub MCPs and needs no token. It is deterministic: the inputs below
decide every placement and dependency, so a scheduled job could copy the steps
unchanged. Only the analyst-approval gate is Claude's.

1. List, open, closed or merged: the build and validate issues; every issue and
   PR whose title or body refs either (search for `#<number>`), a Cube-fix issue
   (`Refs #<validate>`) included; and the PRs the build issue's plan names by
   reference, whose bodies may not ref it. Closed and merged items are listed so
   a PR merged between sessions is still placed. Also list the decisions task's
   subtasks (the approval subtasks, with `opt_fields`
   `approval_status,notes,permalink_url`): step 4's validate-task dependencies
   read them.
2. Find each one's synced `#NNNN |` task in TEAMster. Its Type field tells a PR
   task (`Pull Request`) from an issue task (`Issue`); the title's type and
   scope never do, since the build issue, `#B | feat(cube): …`, is an issue. For
   a task with no parent, propose one:
   - the build or validate task: the dashboard's task;
   - a PR that refs the build issue, or that the plan names by reference: the
     build task of the dashboard whose build issue the PR refs (a shared PR:
     _Items shared across dashboards_);
   - a Cube-fix issue: the validate task of the first validate issue it refs;
   - a planned PR that has opened: propose the plan row it matches (by PR type
     and table or view) and, on the analyst's approval, write `#<PR>` into that
     row of the build issue's plan. From then on match the PR to its row by that
     number only; a Cube PR row's blocked-by `#<dbt PR>` gives its dependency;
   - anything else: the build task (or the validate task, for what refs the
     validate issue).

   A task that already has a parent is never moved, so a hand move is never
   undone. A decisions task found under a PR task goes under the build task. A
   synced task that does not exist yet: retry within the session, then report
   it.

3. Rows: a row under the build task or a table task that the plan assigns to a
   PR (by its member names) moves under that PR's task once the PR is open. A
   row is moved, never copied. Rows directly under the dashboard's task stay.
4. Dependencies, each added once, with `update_tasks` `add_dependencies`:
   - the build task depends on each PR task nested under it;
   - a Cube PR task depends on its dbt PR task (the plan row's blocked-by);
   - the validate task depends on the build task and on each open approval
     subtask (`approval_status: pending`) whose line 2 starts with `Q`;
   - another dashboard's build task depends on the shared PR task it lists by
     reference.
5. Complete the task of each merged PR. Propose completing the build task only
   when every PR task under it is complete and the build issue is closed, and
   the validate task only when the results PR has merged.
6. Report the placements, rows moved, dependencies to add, tasks to complete and
   what could not be placed; list each approved `Plan ·` subtask whose answer is
   not yet in the build issue's plan, with the drafted edit; and name each PR
   task's assignee and due date as the analyst's to set. Make the changes after
   the analyst approves.
7. When rows were created or moved (plan approval, a hand fix), ask the analyst
   to run
   `uv run --with requests python scripts/asana_sync.py --only <dashboard gid>`
   to preview, then again with `--apply`. The status page reads each row's
   status tag, and only that run resets it from the row's new parent; until it
   runs, a moved row shows its old status.

## Midway check

Run it when the analyst asks where a dashboard stands, and before validation
starts. Work outside the build issue changes what validation compares: another
builder's PR on the same fact, an issue that never refs the build issue, a
decision that moved a field to another PR. The check finds those before
validation does.

1. Run _Sweep_ step 1.
2. List what the dashboard reads: each Cube view its validation files name (or
   the build issue's sheet map names), the cubes in each view's `join_path`s,
   the `kipptaf_marts` table each cube reads, and every dbt model up to 3 levels
   upstream of those marts (`depends_on` in
   `src/dbt/kipptaf/target/prod/manifest.json`).
3. Open PRs, whoever opened them: list them with
   `mcp__github__list_pull_requests`, then
   `git diff --name-only $(git merge-base origin/main origin/<head>) origin/<head>`
   for each, after `git fetch origin`. Report each PR that changes a file from
   step 2, split into: changes a view, cube or the marts the dashboard reads;
   changes a model upstream of them. A change to a model's properties YAML alone
   (a materialization, a test) is missed by the file list; name the PRs the
   sweep already knows of that do this.
4. Open issues not in the sweep: search open issues for each mart, each view,
   and the dashboard's domain words (`mcp__github__search_issues`, or
   `gh api -X GET search/issues` with `in:title,body`). Keep the ones whose work
   changes a field a sheet shows.
5. Today's Cube: what `origin/main`'s `src/cube` has for each field the sheet
   map marks as built or waiting, read from the model files (a member on `main`
   may not be deployed yet; _Close-out_ step 2 says how to tell).
6. Report, per sheet group: what is built on `main`; what is in flight (PR,
   who); what is planned (a row in the build issue, who, and what blocks it);
   and what is needed with no PR or row. Then name the drift: the build issue's
   plan naming a merged or closed PR, missing a PR, or disagreeing with a
   decision recorded since; a validation file that sits on an unmerged branch or
   under another name.

Make the follow-ups after the analyst approves:

- An open PR found that builds a piece becomes a nested PR task (the sweep
  places it once its body refs the build issue; propose adding the `Refs`).
- A need with no PR becomes a planned-PR row in the build issue's plan, or, when
  it is a question, an approval subtask (_Plan_ step 5).

A sheet group with a needed field that has no PR or row is not ready for
validation; take it to the analyst first.

## Close-out

1. Run `members` through the runner against production Cube, never a local one:
   it refreshes `~/.cache/cube-validation/members.json` from production
   `/v1/meta`.
2. Ask the analyst to preview
   `uv run --with requests python scripts/asana_sync.py --only <dashboard gid> --members ~/.cache/cube-validation/members.json`,
   show them its report, then run it again with `--apply`. It ticks a row done
   when every member its notes name is on a view in that list, and unticks a
   done row that is not. It stops on a `members.json` that `members` wrote
   against any other Cube, or before it recorded the host: rerun step 1. Never
   tick a row through the Asana MCP: the tick rule lives only in
   `asana_sync.py`. After the validation's `sort`, or after its recorded
   answers, run this step again once the validation work has merged to `main`:
   the sync reads the committed verdicts from `origin/main` and tags each row
   `validated` or removes the tag (`docs/guides/cube-validation.md`, section
   "The steps", says how verdicts are written). A PR's verdicts come from
   _Build_ step 8's production `validate` after it merges, never from the local
   check before it. A shared row stays untagged while any of its dashboards'
   comparisons on it fail (`want_validated` in `scripts/asana_sync.py`).
3. The dashboard is recreated when every Cube-bound row (every row neither
   deferred nor staying in Tableau) is ticked done and `validated`: report it
   then. Relay the report's "Not live yet under a PR task" section, each row
   with the members it misses: merged on `main` but not in production means the
   Cube Cloud deploy has not caught up or failed.
4. For each merged PR, draft the sheet map edit in the build issue body: its
   `blocked by` rows turn `comparable now` when no other blocker is left. Update
   the build issue after approval.
5. When the last build PR has merged and the sheet map is complete, report the
   dashboard ready for _Finish_. The analyst closes the build issue by hand.

## Finish

1. Run _Midway check_. Then, once, after the last build PR merges, run every
   sheet through the `cube-validation` runbook, `validate` included. There are
   no waves: a sheet is validated after the last build that changes what it
   reads, never before and again after. Each PR's own check (_Build_ steps 5
   to 8) already ran when it merged. The owner answers with the
   `cube-validation-answers` skill, and `cube-validation` step 9 records the
   approved answers.
2. The validate issue closes with the results PR (`Closes #<validate>`), per
   `cube-validation` step 9. With the analyst's approval, record the validation
   result on the dashboard's task in the Asana project "Data Marts + Semantic
   Layer".
