# Per-dashboard validation files and Asana homes for Cube builds: design

Issue: #6648. Replaces the layout in #6472 (draft PR, folded in here and
closed).

## Intent

Moving a Tableau dashboard to Cube runs through 2 tools: the `cube-builder`
skill builds what the dashboard lacks, and the validator
(`scripts/cube_validation/`, run by the `cube-validation` skill) proves Cube
matches the dashboard. 2 problems slow that down.

1. **The validator keys everything by the Cube view.** DDI Suite, the Literacy
   Dashboard and the State Testing Analysis Tool (STAT) all read
   `student_assessment_scores_view`, each with a different owner. Today they
   would share 1 validation file, 1 run history and 1 owner review. Literacy's
   first validation wave is blocked on this.
2. **Every build has 2 sets of tasks.** The Asana project "Data Marts + Semantic
   Layer" holds hand-made planning tasks (`PR (dbt|Cube): …`, "Confirm" items),
   while the GitHub-to-Asana sync creates the real `#NNNN | title` issue and PR
   tasks in the TEAMster project. The team keeps confusing the two.

The new workflow: someone says "let's recreate the Literacy Dashboard in Cube".
That first step opens a build hub issue and a validate issue in GitHub. Their
synced tasks stay in TEAMster and also sit under the dashboard's task. Every PR
or development issue tied to the hub becomes a subtask of the hub, so each piece
of work has exactly 1 task. The semantic layer build status page
(`docs/launch/semantic-layer/`) keeps counting measures and dimensions
throughout.

## Goals

- Several validation files can name the same `view:`. Each keeps its own runs,
  sort progress, explanations, decisions and owner review.
- The kickoff of a dashboard build opens the hub and validate issues before any
  gap analysis, and places both synced tasks under the dashboard task.
- Every PR and development issue tied to a hub ends up under the hub task; every
  one tied to a validate issue ends up under the validate task.
- The plan is split into PR-sized work issues, each with an owner and a due
  date, so teammates can take pieces in parallel. A work issue is a real GitHub
  issue, so it has exactly 1 task.
- Each measure and dimension row sits under the task of the work issue that
  ships it, and its status comes from that work (dbt or Cube).
- When a work issue closes, its rows are checked against production Cube and
  ticked done once their members are live there.
- The status page shows every dashboard's rows, with the right status, before,
  during and after the change.

## Non-goals

- Changing the GitHub-to-Asana sync. It is not a GitHub Action in teamster: its
  tasks are created by Charlie Bini's Asana account, most likely by a Zap there.
  Making it place tasks at creation is tracked as an Ad Hoc task in TEAMster
  ("GitHub-to-Asana sync: place new Cube build tasks under their hub task when
  they are created").
- Running anything on a schedule. `asana_sync.py` stays a manual run with the
  analyst's own `ASANA_PAT`; no token is stored in teamster.
- Moving the existing CARAT, Literacy, STAT and DDI Suite layouts to the new
  shape. That is a follow-up, run dashboard by dashboard with a preview, after
  this merges. Until then the readers must still understand the old layout.
- Moving the status page generator into teamster (#5794).
- Changing the domain milestone tasks or how the page reads them.

## Anti-goals

- A validation run, sort, explanation or review for one dashboard reads or
  overwrites another dashboard's.
- The status page drops a row or shows a wrong status at any point.
- A field's status lives in 2 places that can disagree.
- An analyst has to remember to move a synced task by hand.
- Student or staff data reaches Asana or GitHub. Asana text carries field names,
  member names and counts only.

## Current state

### Validator

- `config.load_view_config(path)` loads a YAML file by path; the CLI takes the
  path. The `view:` value is the only identity. The file name is never read.
- State keyed by the view name:
  - run cache: `~/.cache/cube-validation/<view>/<stamp>/` (`report.run_dir`)
    with `run.json`, `result.md`, checkpoints, `sort.json`,
    `sort-progress.json`; the formula-check store at `<view>/latest/`; review
    comment and rebuild-failure files at `<view>/`;
  - explanations: `explanations/<view>/<comparison>__<bucket>.sql` beside the
    validation file (`explain.explanations_dir`);
  - review: `reviews/<view>.json` and `reviews/<view>-still-with-analyst.md`
    (`review.py:191-198`);
  - BigQuery scratch tables in `cube_validation_scratch`: name
    `<view>__<stamp>__<comparison>_<hash>` and label `view` (`saved.py`);
  - in-memory dicts in `review.py`, `answers.py` and `report.py` keyed by
    `run.view` / `cfg.view`.
- Decisions live inside each YAML file, so they are already per file.
- `members.json`, `view-history.json` and the spend ledger sit at the cache root
  and cover all of Cube.
- About 30 places use `cfg.view` to build Cube member names. Those are queries,
  not state.
- No validation file is on `main`. The files that exist: DDI Suite's
  `student_assessment_scores_view.yml` with 26 explanations and its reviews
  (branch `cristinabaldor/test/claude-ddi-fresh-validation`, uncommitted edits
  in its worktree); Literacy's `student_assessment_expectations_view.yml` and
  `student_assessment_goals_view.yml` with 1 explanation and 1 review (branch
  `cristinabaldor/test/claude-lit-dashboard-validation`); CARAT's
  `student_assessment_scores_student_scoped_view.yml`, never committed (its
  worktree only); 7 cached runs under
  `~/.cache/cube-validation/student_assessment_scores_view/`.

### Asana and the status page

- Dashboard tasks are tagged `dashboard` and sit top-level in a domain section
  of "Data Marts + Semantic Layer" (1213735218595734).
- The generator (`generate_dashboard.py` in
  `cristinabaldor/semantic-layer- dashboard`, refreshed every 4 hours) reads a
  dashboard task's subtasks and their subtasks: 2 levels. It counts rows tagged
  `measure` or `dimension` directly under the dashboard, under a table task
  whose `Used by:` links the dashboard, and under a dashboard's PR task or
  holder (`Already in Cube`, `Deferred`). A row counts for every dashboard its
  `Used by:` line links.
- `scripts/asana_sync.py` (on #6472's branch) ticks a row done when its Cube
  members are on a public view on `main`, tags open rows `needs-data` or
  `needs-cube` (from the parent PR's type: an open dbt PR gives `needs-data`, or
  from a `Needs: data|cube` line), and tags rows by kind. It reads rows under
  `PR (dbt|Cube): …` placeholders and synced `#NNNN | <type>(<scope>): …` tasks
  directly under a dashboard.
- `scripts/asana_migrate.py` (also on #6472's branch) moves rows off table tasks
  onto `PR (dbt|Cube): …` placeholders.
- The sync creates `#NNNN | title` tasks top-level in TEAMster about a minute
  after an issue or PR opens. Notes carry only the issue link and author. It
  does not nest a PR under the issue it refs (#6280, "Refs #6192", arrived
  top-level). It completes a task when its PR merges. A task moved by hand keeps
  its parent through later syncs.
- CARAT, Literacy and STAT were hand-arranged on Dec 8: dashboard → hub task →
  issue and PR tasks, plus a validate task.

## Approaches

### Track A: what identifies a validation file

- **The file name (picked).** `ddi_suite.yml` and `lit_dashboard.yml` both say
  `view: student_assessment_scores_view`. Existing files keep working. Renaming
  a file starts its history over unless its folders move with it.
- A new `dashboard:` key in the file. Survives a rename, but is 1 more line to
  fill in and can drift from the file name.

### Track B: who places tasks in Asana

- **A. Cube-builder places them at each step; nothing scheduled (picked).** No
  stored token and no sync change; extends #6472's sweep. Tasks without a parent
  wait until the next builder step.
- B. The sync places them at creation. Immediate, but it lives in Charlie's
  account and is hard to test. Recorded as the Ad Hoc task above; it can be
  added on top of A later.
- C. A scheduled sweep (GitHub Action or cloud agent). Needs a stored Asana
  token, which #6472 dropped on purpose.

### Track B: how the work is split for teammates

The placeholder PR tasks existed to split a build into PR-sized pieces, each
with an owner and a due date. Something has to keep doing that.

- **Each planned PR is a GitHub work issue (picked).** A sub-issue of the hub,
  assigned on GitHub, its synced task given an owner and a due date in Asana.
  The teammate's PR closes it. 1 piece of work, 1 issue, 1 synced task.
- A checklist in the hub issue. Nothing for a teammate to own in Asana, and no
  due dates.
- Hand-made Asana planning tasks. The duplicates this work removes.

### Track B: where measure and dimension rows live

- Directly under the hub. Both readers handle it today, but "Needs data work
  first" would have to come from blocked-by links instead of the parent.
- **Under the work that ships them (picked).** A row sits under its work issue's
  task from plan approval, so its status comes from that issue (dbt or Cube) and
  it never moves when the PR opens. Both readers must read deeper.
- On table tasks through `Used by:`. Works unchanged, but leaves rows outside
  the dashboard's tree.

### Track B: what happens to #6472

- **Fold it into this branch and close #6472 (picked).** Keep `asana_sync.py`,
  its tests and the status-from-parent rule; drop the placeholder PR tasks and
  "Confirm" items.
- Merge #6472 first, then change it: ships a layout this work deletes.
- Keep #6472 as Track B's PR: 2 PRs.

## Design

### Track A: one validation file per dashboard

- A validation file's identity is its file stem, exposed as a new
  `ViewConfig.key` (for example `key == "lit_dashboard"`). `view:` keeps its
  meaning: the Cube view to query.
- Every piece of state listed under _Current state_ moves from the view name to
  `key`: the run cache folder (`~/.cache/cube-validation/<key>/`, including
  `latest/`, review comments and rebuild failures), the explanations folder
  (`explanations/<key>/`), the review files (`reviews/<key>.json` and
  `reviews/<key>-still-with-analyst.md`), the scratch table name prefix and its
  label, and the in-memory dicts. Cube member names keep using `view`.
- `members.json`, `view-history.json` and the spend ledger stay shared.
- Explanations are per file. 2 dashboards on one view never share one: an
  explanation is the analyst's ruling on 1 dashboard's rows.
- A review across several files is named for the files' shared dashboard slug
  (the stem before any `__`), so 2 dashboards in one domain never write the same
  `reviews/<name>.json`. Files from different dashboards in one review fall back
  to the domain slug, as today.
- Naming rule: a validation file is named for its dashboard's slug in the gap
  catalog (`docs/superpowers/plans/2026-10-02-cube-gap-catalog-*.md`):
  `ddi_suite.yml`, `lit_dashboard.yml`,
  `college_admission_readiness_assessment_tracker.yml`,
  `state_testing_analysis_tool.yml`. A dashboard that needs more than one file
  adds `__<suffix>` (`lit_dashboard__expectations.yml`,
  `lit_dashboard__goals.yml`). The same slug already names cube-builder's
  working folder, `~/.cache/cube-validation/<slug>/`, so a dashboard's builder
  files and its runs share 1 folder. A file whose stem equals its `view:` still
  loads, so nothing breaks before it is renamed.
- 2 files with the same `key` cannot exist in one folder, so `key` is unique by
  construction.
- Migration: this work changes no other branch or worktree. Each validation
  branch renames its own files when it is rebased onto `main` after this merges:
  `git mv` the YAML file, its `explanations/<view>/` folder and its `reviews/`
  files to the new key, then
  `mv ~/.cache/cube-validation/<view> ~/.cache/cube-validation/<key>` so its
  runs carry over. The `cube-validation` skill states those steps once. The
  branches waiting on it: DDI Suite (`ddi_suite`, plus uncommitted edits in its
  worktree), Literacy (`lit_dashboard__expectations`, `lit_dashboard__goals`)
  and CARAT (`college_admission_readiness_assessment_tracker`, never committed).
  Literacy's wave 1 starts on its renamed files.
- Docs: the published page `docs/guides/cube-validation.md` and the
  `cube-validation` skill replace every `<view>.yml`, `explanations/<view>/` and
  `reviews/<view>` path with the `<dashboard>` form, and state the naming rule.
  `cube-builder`'s _Build_ section does the same. `cube-validation-answers`
  names none of these paths.

### Track B: the Asana shape

Under each dashboard task in "Data Marts + Semantic Layer":

```text
<dashboard> (tag: dashboard)
├── #H | feat(cube): build <dashboard> in Cube      ← hub; also in TEAMster
│   ├── #D | feat(dbt): <what> · <table>             ← work issue: owner, due date
│   │   ├── <row> (dimension)                        ← shipped by #D's PR
│   │   └── #P | feat(dbt): …                        ← the PR that closes #D
│   ├── #C | feat(cube): <what> · <table>            ← work issue, blocked by #D
│   │   ├── <row> (measure)
│   │   └── #Q | feat(cube): …                       ← the PR that closes #C
│   └── #R | fix(cube): …                            ← an unplanned PR that refs #H
├── #V | test(cube): validate <dashboard> in Cube    ← validate; also in TEAMster
│   └── #W | …                                       ← work that refs #V
├── Already in Cube                                  ← holder, unchanged
│   └── <row>
└── <deferred row>                                   ← unchanged
```

- No `PR (dbt|Cube): …` placeholder tasks and no "Confirm" items are created.
  Each planned PR is a work issue instead.
- A row sits under the task of the work issue whose PR ships it (the Cube work
  issue when a dbt one comes first), from plan approval on. It does not move
  when the PR opens. It keeps its `measure` or `dimension` tag, `Use:` and
  `Used by:` lines and member names.
- A row is moved, never copied: 1 field has 1 row. At plan approval, a row that
  already exists (on a table task, directly under the dashboard, or under a
  blocked-by build) moves under its work issue's task. A row moved off a table
  task gets a `Needs: data` or `Needs: cube` line matching the status its
  table's open stages gave it, and loses its links to the `mart:`, `cube:` and
  `view:` stages. A table task with no rows left is closed. A field with no row
  anywhere gets a new row under its work issue's task.
- A synced task is a PR task when its Type field is `Pull Request` (the sync
  sets it; its notes link `/pull/N`), and an issue task when it is `Issue`. The
  name's conventional-commit type and scope never decide it: the hub,
  `#H | feat(cube): …`, is an issue.
- A build shared by several dashboards is planned once, as a work issue under
  the hub of the earliest-due dashboard that needs it (tie: the hub opened
  first). Its rows' `Used by:` lines name the other dashboards, so each still
  counts them. A later dashboard's plan names that work issue instead of
  planning it again.
- A dashboard-fix task from a validation `fix_dashboard` answer stays where the
  `cube-validation` skill puts it today.

### Track B: who puts each task there

**Kickoff** (new first step of `cube-builder`, before _Inventory_), triggered by
"recreate / build <dashboard> in Cube":

1. Find the dashboard task (tag `dashboard`) and search open issues for an
   existing hub or validate issue; reuse either if found.
2. Draft the 2 issues and show them; open them after approval. The hub issue
   body starts as a stub (the dashboard, its Asana task, what comes next); the
   inventory and plan are added to it after _Plan_.
3. Wait for the sync to create both `#NNNN |` tasks, then make the dashboard
   task their parent. TEAMster membership stays.

**Split the plan into work issues** (new _Plan_ step, after the tier plan and
before the hub issue is posted):

1. Group the plan's pieces into PR-sized work issues: 1 per PR type (dbt or
   Cube) and table, as #6472's `PR (dbt|Cube): <what> · <table>` rule did. A dbt
   work issue comes before the Cube work issue that reads its columns. Title:
   `feat(dbt): <what> · <table>` or `feat(cube): <what> · <table>`.
2. Give each a suggested owner and a due date that fits the dashboard's own due
   date, and list the fields it ships. The list goes into the hub draft, and the
   analyst approves owners and dates with the plan.
3. After approval, open each as a GitHub sub-issue of the hub (`issue_write`
   with `parent_issue_number`), assigned to its owner, with `Refs #<hub>` in its
   body.
4. When the sweep has placed their synced tasks under the hub, set each task's
   Asana assignee and due date, add a blocked-by link from each Cube work
   issue's task to its dbt work issue's task, and move or create its rows under
   it.

The teammate's PR says `Closes #<work issue>`. An unplanned PR or issue says
`Refs #<hub>` and lands directly under the hub.

**Sweep**, at the start of each builder session for a dashboard and at the end
of each build step:

1. List open issues and PRs that belong to the hub: sub-issues of the hub, and
   any issue or PR whose body refs the hub. Same for the validate issue.
2. For each, find its synced `#NNNN |` task. If it has no parent, set it: a PR
   that closes or refs a work issue goes under that issue's task; anything else
   goes under the hub (or validate) task. A task that already has a parent is
   left alone, so a hand move is never undone.
3. Report what it placed and anything it could not place (for example a synced
   task that does not exist yet).
4. When rows were created or moved (plan approval, or a hand fix), ask the
   analyst to run
   `uv run --with requests python scripts/asana_sync.py --only <dashboard gid> --apply`
   in their terminal. The status page reads each row's status tag, and only that
   run sets it from the row's new parent; until it runs, a moved row shows its
   old status.

The sweep runs through the Asana and GitHub MCPs in the session; it needs no
token. The `cube-validation` skill runs the same sweep for the validate task at
the start and end of each validation wave.

**Close-out**, run by the same sweep for every work issue that is closed on
GitHub:

1. Refresh the production member list with `members` (through the
   `cube-validation` runner; it reads production Cube's `/v1/meta` and writes
   `~/.cache/cube-validation/members.json`).
2. Ask the analyst to run
   `uv run --with requests python scripts/asana_sync.py --only <dashboard gid> --members ~/.cache/cube-validation/members.json --apply`.
   With `--members`, a row is live when every member its notes name is on a view
   in that production list, instead of on a public view file on `origin/main`.
   The run ticks live rows done, as today.
3. Complete the work issue's task when its GitHub issue is closed and every row
   under it is done. List each row that is still not live with the members it is
   missing: merged on `main` but not in production means the Cube Cloud deploy
   has not caught up or failed.
4. When every work issue under the hub is done, report that the dashboard is
   ready for _Finish_ (the full validation run).

The tick rule stays in 1 place, `asana_sync.py`; the sweep only refreshes the
member list and reads the result. A sweep that ticked rows itself through the
Asana MCP would be a second copy of the rule.

**Owner reviews.** The validate issue opens at kickoff, so `ask-owner`'s output
no longer becomes that issue. Each wave's owner review is posted as a new issue,
created as a GitHub sub-issue of the validate issue, titled "Validate
<dashboard> in Cube: owner review <YYYY-MM-DD>", with `Refs #<validate>` in its
body. The sweep puts its task under the validate task. `cube-validation-answers`
keeps reading the review issue's body and comments as today. The validate issue
closes when the final review is answered.

### Track B: the readers

- `asana_sync.py` (folded in from #6472): finds rows at any depth below a
  dashboard task, not only 1 level under a PR task. A row's status comes from
  its nearest open work ancestor: a synced issue or PR task below the hub or
  validate task (never the hub or validate task itself, which sit directly under
  the dashboard), or a legacy `PR (dbt|Cube): …` placeholder. One whose title
  scope is `dbt` (`#NNNN | <type>(dbt…): …` or `PR (dbt): …`) gives
  `needs-data`; any other gives `needs-cube`. A row with no such ancestor uses
  its `Needs: data|cube` line, else no status tag. Legacy placeholders keep
  working until the follow-up migration. It gains `--members <members.json>`:
  with it, "live" means present in that production member list (see
  _Close-out_); without it, the run reads view files on `origin/main` as today.
  Its other steps stay as #6472 has them, including the `validated` step, which
  skips when `~/asana-sync/validation/latest.json` is absent.
- `generate_dashboard.py`: a PR in `cristinabaldor/semantic-layer-dashboard`,
  written and tested in this work, merged by the analyst before this PR merges.
  It reads subtasks at any depth below a dashboard task and counts every row
  tagged `measure` or `dimension` there for that dashboard and for each
  dashboard its `Used by:` links, once each. It keeps reading status from tags.
  Merging it first means no sweep can move a row deeper than the page reads.
- `asana_migrate.py` is not folded in. It targets the placeholder layout; the
  follow-up migration decides what it needs.
- `.claude/context/claude_ai_Asana.md` is corrected: the sync does not nest PR
  tasks under their issue task, and the hub, validate and sweep rules are stated
  there once, with the skills pointing to it.

## Left to the builder

- How `key` is threaded through the validator (a property on `ViewConfig` versus
  passing the path), as long as nothing derives state from `view`.
- The exact test layout. Done for Track A: a test runs 2 files naming 1 view
  through compare, sort, explain and review, and each one's state stays its own;
  an existing file whose stem equals its view loads with its decisions intact.
- How the sweep waits for a synced task that does not exist yet (retry within
  the session, then report).
- Wording of the kickoff issue stubs.

## Revision 2026-12-08: sheets, views and validation waves

The design tracked fields, tables and PRs, but not sheets or views. Literacy has
44 sheets on 3 views, of which 14 are comparable before any build and the rest
wait on specific PRs; STAT reads 2 views. Without a sheet-level plan, new work
issues would duplicate build issues already open. This revision adds:

1. **Sheet-to-view map.** After _Inventory_, cube-builder maps each published
   sheet to the Cube view(s) it reads, its validation file, and its state
   (comparable now, blocked by a work issue, or needs a decision). Sheets of
   unpublished dashboards are listed as out of scope. The map goes in the hub,
   decides the waves, and is updated at _Close-out_ as work issues land.
2. **One validation file per view.** A dashboard on 1 view keeps
   `<dashboard>.yml`; a dashboard on several has one file per view,
   `<dashboard>__<view short name>.yml`. This replaces the Track A naming rule's
   free-form `__<suffix>`. The rule is stated once, in the `cube-validation`
   skill.
3. **Validation waves as GitHub sub-issues.** At plan approval the map's sheets
   are grouped into waves: one validation file and the sheets that share the
   same blockers. Each wave is an issue under the validate issue, titled
   `Validate <dashboard> in Cube: wave <N>, <view short name>: <sheet group>`,
   with `Blocked by #<work issue>` lines. The sweep places its task under the
   validate task and adds Asana blocked-by links to its work issues' tasks, so
   it lists the validate issue's sub-issues and theirs, in any state. A wave's
   owner review issue becomes a sub-issue of its wave issue (title unchanged),
   replacing _Owner reviews_' placement under the validate issue. A wave closes
   when its owner review is answered; the validate issue closes when every wave
   is closed. Literacy's existing hand-made Asana wave tasks move in the
   follow-up migration.
4. **Adopting existing issues and PRs.** Before opening work issues, the plan
   searches open issues and PRs by table, view, member name and the hub's own
   references, and adopts each one that builds a planned piece as a work issue
   (a sub-issue of the hub, unless another dashboard's hub already holds it).
   New work issues cover only what nothing covers. Work issue titles name a
   table or a view: `feat(dbt|cube): <what> · <table or view>`.

Also changed in review:

- `asana_sync.py`'s `validated` step, which read
  `~/asana-sync/validation/latest.json`, was removed: that file came from a
  retired skill and is no longer written. A per-row validation verdict is future
  work.
- Migration file names (Track A _Migration_): Literacy renames to 3 files,
  `lit_dashboard__scores`, `lit_dashboard__expectations` and
  `lit_dashboard__goals`; STAT has 2, `state_testing_analysis_tool__scores` and
  `state_testing_analysis_tool__comparisons`.

### The `validated` tag

A measure or dimension row carries the tag `validated` when the validator has
shown that Cube matches a dashboard for every member the row names.

- **Verdicts.** The validator writes
  `~/.cache/cube-validation/<key>/verdicts.json` at the end of `sort` and again
  after `decide`, `record-answers` and `reapply`. A comparison passes when every
  difference is settled by `deliberate` or `fix_dashboard`. It fails on any
  unsettled difference, `fix_cube`, `fix_source`, an unanswered `domain_owner`,
  or a cell the formula check could not compare, unless no rows both sides hold
  (settled with its row groups). A member passes when every comparison covering
  it passes. A failing measure comparison also fails the dimensions it slices.
- **Linking a file to a dashboard.** An optional validation-file key,
  `asana_dashboard: <gid>`, names the dashboard task in "Data Marts + Semantic
  Layer". A file without it is ignored by the sync.
- **Stale verdicts.** A verdict file older than its key's newest `run.json`
  counts as failing ("compared since the sort"); run `sort` again after a
  `compare`.
- **The sync.** `asana_sync.py` step 5 (`--verdicts <dir>`, default
  `~/.cache/cube-validation`) tags a row `validated` when at least one of its
  dashboards (the one it sits under plus its `Used by:` gids) has a verdict for
  every member the row names and none of them has a fail. Otherwise it removes
  the tag, rows whose dashboards have no verdict in the cache included. A member
  named with its view must pass on that view; a bare name must pass on every
  view of the dashboard. The step is skipped when no verdict file names a
  dashboard.
- **The page.** The status page counts the tagged rows against the total, as the
  per-dashboard tiles' "Matches the dashboard: N of M" and each domain's "N of M
  match the dashboard". The tag replaces the step removed above.

### Revision 2026-12-09: verdicts shared through git

Review found that verdicts in the analyst's local cache made each machine's sync
see only its own, so a full run stripped the tag from dashboards validated
elsewhere. This revision replaces the _Verdicts_, _Stale verdicts_ and _The
sync_ bullets above where they differ.

- **Where verdicts live.** `sort`, `decide`, `record-answers` and `reapply`
  write `src/cube/validation/verdicts/<key>.json` beside the validation file, to
  be committed with the decisions. It holds member names, roles, comparison ids,
  decision call names and fixed reason codes only: no row values, no free-text
  reason.
- **Production runs only.** A file is written only when the run's fact and
  `also_facts` equal the validation file's own, the file's fact is in the
  production marts dataset, and the run was against production Cube. A dev build
  (`--fact-dataset`, `--keep-also-fact`, a local Cube) neither writes nor marks
  it stale. A run saved before this change does not record `also_facts`, so each
  file needs a fresh production `compare` and `sort` before its verdicts can be
  written.
- **Stale.** A production `compare` marks the committed file stale; a later
  write clears the mark; a refused write marks it stale. A stale file fails all
  its members.
- **Measure-first rule.** A comparison's measures and its `rows.values` columns
  take its outcome: a member fails if any comparison covering it fails. A
  dimension or filter passes only through a passing comparison and otherwise has
  no verdict, so it never fails. A member in both roles fails if its measure
  role fails.
- **The sync.** Step 5 reads the verdict files from `origin/main` with git in
  every mode, `--members` included, so tags change once the validation work
  merges to `main`. `--verdicts` is removed. A verdict file whose
  `asana_dashboard` is not a task tagged `dashboard` is reported.
