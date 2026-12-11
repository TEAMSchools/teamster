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
2 GitHub issues: the hub, `feat(cube): build <dashboard> in Cube`, which holds
the inventory, the sheet map, the disagreements and the plan; and the validate
issue, `test(cube): validate <dashboard> in Cube`, for the validation. Each
planned PR is a work issue, a sub-issue of the hub, and the validate issue has
at most 2 wave issues under it (_Plan_ step 3), so each piece of work has 1
issue and 1 synced Asana task.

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
- `cube-validation` owns whole-sheet validation by wave: explain, decide, owner
  review.
- The table under "2 checks: build check and validation" in
  `docs/guides/cube-dashboard-build.md` tells the 2 checks apart.

## Rules

- Claude posts and edits only what the analyst approved: the hub, validate, work
  and wave issues, Asana edits, pull requests.
- Asana mirrors the approved plan. Under the dashboard's task in "Data Marts +
  Semantic Layer" (`1213735218595734`) sit the hub and validate tasks; under the
  hub task, the work issue tasks (a shared one: _Items shared across
  dashboards_); under each work issue task, the rows its PR ships; under the
  validate task, the wave tasks if any; under each wave task (the validate task
  when there are none), its owner review task. Rows Cube already has and
  deferred rows sit directly under the dashboard's task. Show each change first
  (the plan's in the hub draft, a sweep's in its report) and make it after the
  analyst approves. Asana MCP mechanics: `.claude/context/claude_ai_Asana.md`.
- Never create `PR (dbt|Cube): …` placeholder tasks or "Confirm" tasks: each
  planned PR is a work issue.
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

An Asana subtask has 1 parent and a GitHub issue 1 parent, so each item has 1
home and every other dashboard references it.

- A row: 1 per Cube member, under the work issue task that builds it, or, when
  Cube already has it, directly under the task of the first dashboard that
  needed it. Its `Used by:` line names every dashboard it serves;
  `asana_sync.py` and the status page count it for each, wherever it sits.
- A work issue several dashboards need: its task goes under the hub task of the
  earliest-due dashboard that needs it (tie: the hub opened first). Each other
  dashboard's plan lists it by reference, and its rows' `Used by:` lines gain
  that dashboard. On GitHub it keeps any parent it already has (another hub, a
  cross-dashboard epic); otherwise it is a sub-issue of its home hub. _Sweep_
  step 3 links each waiting wave task of every dashboard to its task.
- A cross-dashboard epic: its task stays top-level in TEAMster, under no
  dashboard. Each slice is a work issue placed by the rule above.
- A deferral is per dashboard. A row no other dashboard needs sits directly
  under the deferring dashboard's task with a `Deferred:` line. A row another
  dashboard needs stays with that dashboard's work: drop the deferring dashboard
  from its `Used by:` line and note the deferral in the deferring hub's plan.

## Kickoff

Run when a build starts, before _Inventory_.

1. Find the dashboard's task: a top-level task tagged `dashboard` in "Data
   Marts + Semantic Layer". Its gid is the `<dashboard gid>` that
   `asana_sync.py --only` takes.
2. Search open issues for "build <dashboard> in Cube" and "validate <dashboard>
   in Cube"; reuse the hub or validate issue if one exists. A
   `Validate <dashboard> in Cube: wave …` or `…: owner review <YYYY-MM-DD>`
   issue is a sub-issue of the validate issue (an owner review, of a wave issue
   under it or of the validate issue itself), not the validate issue.
3. Draft each missing issue with the title from the intro and show the drafts;
   open them after approval. The hub body starts as a stub: the dashboard, a
   link to its Asana task, and what comes next (inventory, then plan). _Plan_
   adds the rest.
4. Run _Sweep_: it puts the synced hub and validate tasks under the dashboard's
   task. They stay in TEAMster.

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

6. Read the rows at any depth below the dashboard's task: under work issue
   tasks, under the hub task, and directly under the dashboard (rows Cube
   already has, and deferred rows), plus its retired notes. Rows another
   dashboard holds whose `Used by:` line links this one are its rows too. A
   dashboard not laid out yet (no work issue tasks under a hub) also has rows on
   table tasks whose `Used by:` line links it and under its blocked-by builds:
   read those too. Write `asana.json` as `[{"field": ..., "status": ...}]` with
   status `deferred` for a deferred row and `open` for every other row; leave
   retired items out.
7. Find the catalog file holding the dashboard's section:
   `rg -l '<slug>' docs/superpowers/plans -g '2026-10-02-cube-gap-catalog-*.md'`
   (the glob skips the index file, which names every slug) (DDI Suite:
   `2026-10-02-cube-gap-catalog-assessments.md`, slug `ddi_suite`).
8. `inventory <catalog file> <slug> --review review.json --asana asana.json`
   prints a markdown table (field, kind, member, sources, disagreement), then
   JSON. The member column is today's Cube; a catalog status is only where the
   catalog stood. The analyst decides every row with a disagreement.

## Sheet map

Build it right after _Inventory_. It decides the waves (_Plan_ step 3) and goes
in the hub draft (_Plan_ step 4).

1. List every sheet on the dashboard's published dashboards. Sheets of the
   workbook's unpublished dashboards get one line naming them, as out of scope.
2. Write one row per sheet, grouped by dashboard:
   `| Sheet | Measure needed | View | Validation file | State |`. View is each
   Cube view the sheet reads; validation file follows the `cube-validation`
   naming rule. State is one of:
   - `comparable now`: one view carries the sheet's measure, dims and
     restricting filters. It means the comparison can be written, not that it
     will match.
   - `blocked by #<work issue>`: before _Plan_ opens the work issues, name the
     missing piece; the plan swaps in the issue number.
   - `needs a decision`: the question, for the analyst or domain owner.
3. Every sheet on the map ends as a comparison or a `not_compared` entry in a
   validation file; `validate` checks it.
4. _Close-out_ keeps the map current as work issues land.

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

2. Split the plan into work issues, 1 per PR type and table or view. A dbt PR's
   work issue is titled `feat(dbt): <what> · <table or view>`; a YAML or Cube
   PR's, `feat(cube): <what> · <table or view>`, and a Cube PR that changes only
   a view names the view. A dbt work issue comes before the Cube work issue that
   reads its columns. Give each a suggested owner, a due date that fits the
   dashboard task's due date, and the fields it ships.

   First search open issues and PRs for each planned piece: by table, view and
   member name, and every issue or PR the hub body references. Each one that
   builds a piece is adopted as its work issue (a PR through the issue it
   closes; for a PR that closes none, draft a work issue and add
   `Closes #<work issue>` to the PR body). Plan new work issues only for pieces
   nothing covers.

   A build several dashboards need is planned once; _Items shared across
   dashboards_ says where it lives. When another dashboard's hub or an epic
   already holds it, this plan lists it by reference instead of planning it
   again.

3. Split the sheet map's rows into at most 2 waves, across every view:
   - wave 1, `Validate <dashboard> in Cube: wave 1, comparable now`: every
     `comparable now` sheet that no planned work issue touches (its view, the
     view's cubes, or a mart or model under them); it runs before any build;
   - wave 2, `Validate <dashboard> in Cube: wave 2, after builds`: every blocked
     sheet, grouped in its body by blocker, with one `Blocked by #<work issue>`
     line per blocker. Each group runs once its blockers close.

   A `comparable now` sheet that a planned work issue touches goes to wave 2,
   blocked by that work issue: each sheet is validated once, after the last
   build that changes what it reads, never before and again after.

   Each body names, per sheet group, its view and validation file. Open both
   waves only when the dashboard has sheets of both kinds. Otherwise open none:
   the validate issue lists the sheets itself, and owner reviews go directly
   under it. A sheet that `needs a decision` joins the wave its other blockers
   put it in, with the question in that wave's body.

4. Draft the hub body: the `inventory` table, the sheet map, each disagreement
   with the analyst's decision, each duplicate verdict, the plan by tier, the
   work issues (title, owner, due date, fields, blocked-by; adopted ones
   marked), the wave issues, and the Asana changes that step 6 makes. Show the
   draft; update the hub only after approval. The analyst approves owners and
   due dates with the plan.
5. After approval, open each new work issue as a GitHub sub-issue of the hub
   (`issue_write` with `parent_issue_number`), assigned to its owner, with
   `Refs #<hub>` in its body, and add each adopted issue as a sub-issue of the
   hub (`sub_issue_write`) unless it already has a parent. Open each wave issue
   as a sub-issue of the validate issue.
6. Once _Sweep_ has put the work issue tasks under the hub task, set each one's
   Asana assignee and due date, add a blocked-by link from each Cube work issue
   task to its dbt work issue task, and give it its rows. A row goes under the
   work issue whose PR ships it (the Cube one when a dbt one comes first) and
   stays there when the PR opens.
   - A row is moved, never copied: 1 field has 1 row. A row that already exists
     (on a table task, directly under the dashboard, under a blocked-by build)
     moves, keeping its `measure` or `dimension` tag, `Use:` and `Used by:`
     lines and member names.
   - A row moved off a table task gets a `Needs: data` or `Needs: cube` line
     matching the status its table's open stages gave it, and loses its links to
     the `mart:`, `cube:` and `view:` stages. Close a table task with no rows
     left.
   - A field with no row anywhere gets a new row under its work issue task.

   Then ask for the `asana_sync.py --apply` run in _Sweep_ step 4.

7. Once the plan is approved and the wave issues are open, start wave 1, when
   there is one, with the `cube-validation` runbook, before any build.

## Build

Build shallowest tier first, one PR type at a time. A planned PR's body says
`Closes #<work issue>`. A PR or issue no work issue covers says `Refs #<hub>`
and takes the root CLAUDE.md no-issue branch form
(`git worktree add -b <branch> <path> origin/main`): a branch linked to the hub
with `gh issue develop` closes the hub when its PR merges. Run _Sweep_ after
each PR opens or merges.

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
   the piece's members right away; the waves in _Finish_ still validate whole
   sheets.

## Sweep

Run at the start of each builder session for a dashboard and at the end of each
step (_Kickoff_, plan approval, each PR opened or merged). It goes through the
Asana and GitHub MCPs and needs no token.

1. List, open, closed or merged: the hub and validate issues themselves; their
   sub-issues; the work issues the hub's plan names by reference, whose bodies
   may not ref the hub; owner review issues, under a wave issue or the validate
   issue; for each work issue, the PRs that close or ref it; and any other issue
   or PR whose body refs the hub or the validate issue. Closed items are listed
   so a PR merged between sessions is still placed and a closed work issue
   reaches _Close-out_.
2. Find each one's synced `#NNNN |` task in TEAMster. Its Type field tells a PR
   task (`Pull Request`) from an issue task (`Issue`); the title's type and
   scope never do, since the hub, `#H | feat(cube): …`, is an issue. For a task
   with no parent, propose one:
   - the hub or validate task: the dashboard's task;
   - a PR that closes or refs a work issue: that work issue's task;
   - a wave issue: the validate task;
   - an owner review issue: its parent issue's task (a wave, or the validate
     issue when the dashboard has no waves);
   - a work issue: its home hub's task (_Items shared across dashboards_), which
     for a work issue this plan names by reference may be another dashboard's
     hub; a cross-dashboard epic: none;
   - anything else: the hub (or validate) task.

   A task that already has a parent is never moved, so a hand move is never
   undone. A synced task that does not exist yet: retry within the session, then
   report it.

3. Report the placements, what could not be placed, and each blocked-by link a
   wave task lacks: one to the task of each work issue its body's
   `Blocked by #<work issue>` lines name, a shared one under another dashboard's
   hub included. Set the parents and add the links after the analyst approves.
4. When rows were created or moved (plan approval, a hand fix), ask the analyst
   to run
   `uv run --with requests python scripts/asana_sync.py --only <dashboard gid>`
   to preview, then again with `--apply`. The status page reads each row's
   status tag, and only that run resets it from the row's new parent; until it
   runs, a moved row shows its old status.

When step 1 lists a closed work issue whose task is not complete, the sweep also
runs _Close-out_.

## Midway check

Run it when the analyst asks where a dashboard stands, and before each wave
starts. Work outside the hub changes what a wave compares: another builder's PR
on the same fact, an issue that never refs the hub, a decision that moved a
field to another issue. The check finds those before validation does.

1. Run _Sweep_ step 1.
2. List what the dashboard reads: each Cube view its validation files name (or
   the hub's sheet map names), the cubes in each view's `join_path`s, the
   `kipptaf_marts` table each cube reads, and every dbt model up to 3 levels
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
   changes a field a wave sheet shows.
5. Today's Cube: what `origin/main`'s `src/cube` has for each field the sheet
   map marks as built or waiting, read from the model files (a member on `main`
   may not be deployed yet; _Close-out_ step 2 says how to tell).
6. Report, per wave sheet group: what is built on `main`; what is in flight (PR,
   who); what waits with an issue (who, and what blocks it); and what is needed
   with no issue or PR. Then name the drift: the hub's plan or a wave's
   `Blocked by` lines naming a closed issue, missing a blocking issue, or
   disagreeing with a decision recorded since; a validation file the wave names
   that sits on an unmerged branch or under another name.

Draft the hub and wave edits the report implies, and make them after the analyst
approves. A sheet group with a needed field that has no issue or PR is not ready
for its wave; take it to the analyst before the wave runs.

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
   `asana_sync.py`. After a wave's `sort`, or after its recorded answers, run
   this step again once the validation work has merged to `main`: the sync reads
   the committed verdicts from `origin/main` and tags each row `validated` or
   removes the tag (`docs/guides/cube-validation.md`, section "The steps", says
   how verdicts are written). A PR's verdicts come from _Build_ step 8's
   production `validate` after it merges, never from the local check before it.
   A shared row stays untagged while any of its dashboards' comparisons on it
   fail (`want_validated` in `scripts/asana_sync.py`).
3. Propose completing each work issue task whose GitHub issue is closed and
   whose rows are all done; complete it after approval. The dashboard is
   recreated when every Cube-bound row (every row neither deferred nor staying
   in Tableau) is ticked done and `validated`: report it then. Relay the
   report's "Not live yet under a work issue" section, each row with the members
   it misses: merged on `main` but not in production means the Cube Cloud deploy
   has not caught up or failed.
4. For each closed work issue, draft the sheet map edit in the hub body: its
   `blocked by` rows turn `comparable now` when no other blocker is left. Report
   each wave 2 sheet group whose blockers are now all closed as ready to run.
   Update the hub after approval.
5. When every work issue task under the hub is complete, report the dashboard
   ready for _Finish_.

## Finish

1. Run _Midway check_ before each wave. Then run the sheets through the
   `cube-validation` runbook, `validate` included: wave 1 before any build, and
   each wave 2 group (or, with no waves, each sheet group in the validate issue)
   as _Close-out_ reports its blockers closed (`cube-validation` runbook step 9
   says which issue closes when); the owner answers with the
   `cube-validation-answers` skill.
2. When the validate issue closes, with the analyst's approval, record the
   validation result on the dashboard's task in the Asana project "Data Marts +
   Semantic Layer".
