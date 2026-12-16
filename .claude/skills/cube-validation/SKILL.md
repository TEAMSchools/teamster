---
name: cube-validation
description:
  'Use when asked to validate Cube, check whether Cube matches the dashboard,
  sort (triage) a validation run, pick up the owner's approved answers ("pick up
  the approved answers for <dashboard>"), or when working in `src/cube/validation/` or
  `scripts/cube_validation/`.'
---

# cube-validation

What to run, what to decide, what to post. Why each rule holds, and what each
command does, is in `docs/guides/cube-validation.md` and the command's docstring
in `scripts/cube_validation/`.

## Who owns what

- `cube-builder` owns kickoff through plan approval, each PR's build check
  before it merges, the same comparison against production after it merges,
  _Sweep_ and _Close-out_.
- `cube-validation` (this skill) owns whole-sheet validation: explain, decide,
  owner review.
- The table under "2 checks: build check and validation" in
  `docs/guides/cube-dashboard-build.md` tells the 2 checks apart.
- A dashboard has one validation file in `src/cube/validation/` per Cube view it
  reads (naming: step 3); the code is `scripts/cube_validation/`.

## Rules

- The tool never posts anything: not to Slack, not to GitHub, not to Asana.
  Claude posts, and only what the analyst approved.
- Row-level output stays local. Never paste rows into an issue, a comment or a
  commit. A hypothesis query returns counts only; rows stay in BigQuery.
- Before posting a count from the terminal, mask it as posted text is masked:
  under 10 reads `<10`, and a total beside a hidden part reads `10+` (`<10`
  under 10), never exact.
- Nothing committed names a person or holds an email.
- **Check every decision reason for a student's or staff member's name before
  `decide` or `record-answers` writes it.** Both refuse an email or an ID-like
  number; neither can detect a name.
- `definitions:` and a `why_off` reason go to GitHub (the owner review comment
  and its "Notes"): never name a person in them. An approval subtask's line 1
  becomes a committed reason: same rule.
- The owner review comment's footnote promises that identifiers of students and
  staff are hidden, which holds only if no reason or definition names a person:
  read them first.
- A sorted item's `stub` holds the group's real values. It may reach the
  analyst's chat, never GitHub. The open-cell lines `explain` prints are
  unmasked too: keep them out of GitHub.
- Never look up or copy the values of a filter printed "chosen values hidden".
- `not compared: identifier column` means values were not compared, for privacy;
  never compare them by hand.
- `not compared: Cube serves it from a pre-aggregation` means a rollup answers
  the candidate member's query, which cannot be priced: the member stays a lead.
- Never loosen `decimals` to make a rebuild match.
- Tableau writes go only to the `TEMP-CB` project.
- Validation-file changes, explanation files under
  `src/cube/validation/explanations/` included, go in their own commits, apart
  from tool changes, with each file staged by name.
- A refusal is an answer: fix its cause, do not retry around it.

## Running a command

Tableau and `CUBE_API_SECRET` come only from the pytest secrets fixture, and
only the MAIN checkout's devcontainer template holds the Cube secret. So
`find-field`, `rebuild-sheet`, `validate`, `compare`, `sort`, `explain` and
`members` go through a throwaway `tests/test_zz_cube_validation_<dashboard>.py`
in `/workspaces/teamster`, never a worktree copy. Name it for the dashboard:
sessions validating other dashboards share that folder, and one session's runner
must not replace another's between commands.

1. Write the runner, filling in the worktree path, the URL (the Cube Cloud REST
   base ending `/cubejs-api/v1`; never commit it) and the arguments:

   ```python
   import importlib.util
   import sys

   PKG = "<worktree>/scripts/cube_validation"


   def test_cube_validation(monkeypatch):
       monkeypatch.setenv("CUBE_REST_URL", "<url>")
       spec = importlib.util.spec_from_file_location(
           "cube_validation", f"{PKG}/__init__.py", submodule_search_locations=[PKG]
       )
       assert spec and spec.loader
       module = importlib.util.module_from_spec(spec)
       sys.modules["cube_validation"] = module
       spec.loader.exec_module(module)
       from cube_validation import cli

       assert cli.main(["validate", "<worktree>/src/cube/validation/<dashboard>.yml",
                        "--local-main"]) == 0
   ```

1. Run it from `/workspaces/teamster`, where the secrets load, with the
   validator worktree's environment, so the branch's sqlglot is used:
   `uv run --project <worktree> pytest tests/test_zz_cube_validation_<dashboard>.py -s --tb=short`.
   Then delete the file.

Without Cube Cloud, add `--local-main` to `members`, `validate`, `compare`,
`sort`, `explain` or `find-field` (not `rebuild-sheet`, which never talks to
Cube):

- Leave `CUBE_REST_URL` out of the runner, except on `validate --local-main`:
  keep it set there to get the deployed check (does Cube Cloud serve the model
  just validated?). The deployed check needs `CUBE_REST_URL` and
  `CUBE_API_SECRET`, which the secrets fixture supplies; without them it prints
  "Cube Cloud not checked". The local run itself needs neither.
- The runner still goes through the pytest secrets fixture, for Tableau.
- When it refuses over the main checkout's `src/cube/package-lock.json`, the fix
  is `npm ci` there, and running it is the user's call.
- Never kill another session's Cube server: yours has its own port.

`ask-owner`, `decide`, `reapply`, `record-answers`, `read-sheet` and `describe`
need no credentials: run them from the checkout that holds the validation files
with `uv run python -m scripts.cube_validation <command> ...`.

To check a mart change before it merges, pass
`--fact-dataset zz_<user>_kipptaf_marts`. A dev build's results are kept apart
from production's, so give every command of one check the same flag. `decide`,
`reapply`, `ask-owner` and `record-answers` take no `--fact-dataset`, so they
read production's run. Read `config.py` `with_fact_dataset` before a dev-build
check of a view whose file lists `also_facts` (`--keep-also-fact`).

## The steps

### Step 1: List the measures

Ask the analyst which measures and which view.

### Step 2: Find the field and read the sheet

- `find-field <file> --measure <name>` ranks workbook fields: calculated fields
  and aggregated raw fields (`SUM(<column>)`). It downloads every Tableau
  exposure's workbook; when the analyst knows the dashboard, pass
  `--exposure <name>` (its exposure name in
  `src/dbt/kipptaf/models/exposures/tableau.yml`; repeat it for several).
- A filter on any field outside the reference columns prints "chosen values
  hidden": decide with the analyst whether the sheet query needs it. A filter on
  a code group is listed the same way; the sheet query applies it, or
  `shelves: {clear_filters: [...]}` clears it.
- Show the analyst the candidates. A name-alike field can mean something else,
  so no comparison is written until the analyst confirms it.
- `rebuild-sheet <file> --comparison <id> --headers` prints each cut's export
  headers (and a long export's field names) without querying, to find
  `sheet_field` before the first rebuild.
- Run `members` first, since `read-sheet` needs its `members.json`. Then
  `read-sheet <file> --twb <path> --sheet <sheet>` reads the chosen sheet
  offline. Use it instead of reading the workbook XML by hand.
- `--twb` is required, since `read-sheet` never signs in to Tableau: download
  the workbook once through the runner, with this in place of its `cli.main`
  call, and reuse that file. The workbook luid is
  `config.meta.dagster.asset.metadata.id` on the dashboard's exposure in
  `src/dbt/kipptaf/models/exposures/tableau.yml`:

  ```python
  import pathlib

  with cli.tableau_session() as tbl:
      twb = tbl.download_twb("<workbook luid>")
  pathlib.Path("<scratchpad>/<name>.twb").write_text(twb, encoding="utf-8")
  ```

### Step 3: Write the comparison

- Name the validation file for its dashboard's gap-catalog slug (`ddi_suite`,
  `lit_dashboard`, `college_admission_readiness_assessment_tracker`,
  `state_testing_analysis_tool`). A dashboard that reads one Cube view has one
  file, `<dashboard>.yml`. A dashboard that reads several has one file per view,
  `<dashboard>__<view short name>.yml`, the short name being the view name less
  a prefix like `student_assessment_` and the `_view` suffix:
  `lit_dashboard__scores`, `state_testing_analysis_tool__comparisons`.
- Read `config.py` `Comparison` (the keys a comparison needs, and each optional
  key's comment) before writing a comparison. Use the exact keys there.
- Write the comparison with `confirmed: true` and `rebuild_check: null`.
- Give every comparison `rows`: without it, or when a cell dim is part of the
  row grain rather than a column the row groups split by, its differing cells
  cannot be covered and stay open (`read-sheet` and `compare` name it).
- Use `split_rows: sum` only for a field that adds up (a sum or a count), never
  an average or a rate.
- Put a sheet filter Cube has no member for in `dashboard_filters`, never into
  `sheet_query_sql`. For the dashboard's half of a `scope`, use
  `rows.dashboard_scope`, not a `dashboard_filters` entry: that one filters the
  sheet query too, which loses every cell with no rows in scope while the sheet
  still shows it blank.
- Put a parameter under `parameters:`, never in `cuts`: a cut takes only
  `filters:` captions.
- `shelves: {clear_filters: [<caption>]}` resets that sheet's filter on each
  caption to every member. Validating past a filter that way is the analyst's
  call.
- Comparisons that repeat a block (one sheet, several fields) take it from a
  YAML anchor under a top-level `shared:` key: `<<: *roster`, then the keys that
  differ.
- When a comparison goes off because something must be fixed first, draft the
  issue (`Refs #<validate>`) for the analyst to approve; its number goes in
  `why_off.task`, and its body says which comparison to turn back on when it
  closes. The tool files nothing.
- A sheet query for a `% of Total` on a distinct count (`COUNTD`): Tableau
  divides by `TOTAL(COUNTD(...))`, recomputed over the partition, so dividing by
  `sum(n) over (...)` counts an entity at 2 marks twice. Divide by
  `count(distinct ...) over (...)` instead.

### Step 4: Rebuild the sheet

- Run `read-sheet <file> --twb <path>` again and settle its "Before
  rebuild-sheet" list with the analyst; rebuild only when it reads "nothing
  blocks" or each item left is a decision the analyst made. A text measure is
  listed there, and `rebuild-sheet` refuses one: compare the numeric measure it
  is built from.
- `rebuild-sheet <file> --comparison <id>` exports the sheet from a `TEMP-CB`
  copy and writes `rebuild_check` (with `matched_at` and
  `sheet_query_fingerprint`) when the sheet query reproduces every cell at
  `decimals`.
- A failed match (cells differ) means the sheet query or the mapping is wrong:
  check the sheet query, then the dims, cuts, filters, `sheet_field` and
  `split_rows`.
- If a sheet keeps non-null values only and its rebuild check was written before
  the `dashboard_filters` entry existed, run `rebuild-sheet` again.
- With `shelves`, the rebuild check covers the reshaped grain, not the sheet's
  own: tell the analyst (the result says so too). `rebuild-sheet --headers`
  names the removed table calcs and the kept ones that now recompute along the
  new rows or columns; a compared field among them needs the analyst's call.
- The Tableau token is shared with Dagster's Tableau refreshes, so another
  sign-in can stop `rebuild-sheet` mid-run. A token used by the validator alone
  removes the clash; issuing one is the analyst's call.

### Step 5: Validate

- Run `validate <file> --local-main` (add `--moment <ISO time>` for a build
  within the last 7 days). Read `cli.py` `_validate`'s docstring and
  `validate.py`'s module docstring for what it runs: re-key, compare, apply the
  decisions, sort, then the deployed check, on one Cube.
- Do not start a `validate` or a `compare` between 8 pm and midnight ET on a
  Saturday: the week a `days_from_week_end` filter reads can shift if Tableau
  Server's clock is not Eastern.
- When it re-keys, it prints each comparison and the decisions it rewrote, then
  says to commit the validation file: commit it as a validation-file change.
- Fix what each skip reason names (most say to run `rebuild-sheet` again). A
  failed dry run has no job (`job ?`): run that dry run again by hand to see the
  message.
- A dbt table model is read as data, so a plain `validate` cannot see a change
  to its SQL: after one, run `validate --all` (#6158 tracks catching it in CI).
- After a validator update, run `sort` once: `validate` skips a sort whose
  inputs are unchanged, and cannot see a sorting change with no version bump.
- To add a comparison, `rebuild-sheet` it, then `validate --comparison <id>`:
  the others keep their results.
- `validate` ends with `== Sheets ==`. For each sheet under
  `Sheets not covered`, add a comparison for it, or a top-level `not_compared`
  entry with its why (`- {sheet: <name>, why: <reason>}`). Fix each
  `Stale not_compared entries` line: a sheet that is gone or now has a
  comparison. `Sheets not checked: <why>` means Tableau was not read: fix the
  cause and run `validate` again. The command never fails on it. In a dashboard
  of several files, run `validate` on each file: each keeps its own check. Only
  workbooks a comparison names are read, so give each of the dashboard's
  workbooks at least 1 comparison.
- Run `compare` or `sort` alone only for a narrow job:
  `compare --comparison <id>` forces one comparison, `sort --trace` traces (step
  6), and `sort --comparison <id>` sorts and prints only those. `sort` writes
  `sort.json` beside the run's `run.json`, and `explain`, `decide` and
  `ask-owner` read only that sort and refuse one of another moment, one missing
  any of the run's open items, or one whose explanation changed since. So after
  a `compare` alone, run `validate` (or `sort`, on the same Cube) before any of
  them.

### Step 6: Explain causes

Nothing goes to the owner as a question without a cause explained row by row. A
member description, a cell pattern or a trace count is a lead, never a cause:
member descriptions have not explained a missing row, and a `description:` can
drift from its data, so check a claim before quoting it. Confirm an assumption
about which rows a dashboard holds ("one source system", "one region") in the
data, not by reading SQL: a source can carry rows its code never names.

Explain causes with the analyst, in short turns, not alone:

1. Before any SQL, show the analyst the clusters: the summary's buckets
   (near-equal Cube-only and dashboard-only totals mean the grain fails to join,
   not lost rows), then the `investigate` groups counted by side and by each
   group-by column.
1. Before any SQL, read each doc an item's `lead: read docs/models/...` line
   names, and search open issues (`mcp__github__search_issues`). Then read the
   model SQL along the lineage, both sides.
1. For each cluster, first split its rows by which pieces exist on the other
   side, in one aggregate query: is the student there, is the event (an
   assessment, a day) or the other key there, is only a code different? Counts
   only. A whole key missing points straight at a cause.
1. Then propose one hypothesis per cluster: its lead, the model predicate it
   names, and the one aggregate query that tests it. Run it once the analyst
   agrees. Test each predicate of a `where` alone: one label can hide 2 causes.
1. Read the warehouse as of the run's moment in every split and hypothesis
   query, not as it is today: a build since the moment adds and changes rows,
   and those read as causes. Run the test as a draft explanation through
   `explain`, which pins every table and view it reads. BigQuery cannot pin a
   view itself, and a table rebuilt since can refuse the moment. A query you run
   directly against today's tables is a lead only, and reported as one.
1. After 2 failed hypotheses on one cluster, or about $0.50 spent, stop and ask
   the analyst for context.
1. Write the explanation. Read `explain.py`'s module docstring (the contract an
   explanation query must meet, with a worked example) and `explain.py`
   `unmatched_sql` (what `{unmatched}` holds) before writing one. A `CASE` in
   lineage order names each row's first failing predicate, copied literally from
   the model's SQL. A row the join misses must fall to `'UNEXPLAINED'` too: test
   the join first (or use `EXISTS`), and join a table at the row's grain, since
   a finer one repeats rows. When `explain` refuses a table that changed during
   the build, read the dbt model the table is built from instead: it is read at
   the build start, the data the build itself read.
1. Give each owner cause a count query the owner can run after time travel ends:
   a `-- reproduce <bucket>:` block in the explanation's header that counts the
   cause's rows on today's tables with the cause's predicates, aggregates and
   their GROUP BY columns only, no `{unmatched}` and no time travel. Read
   `explain.py` `split_explanation` and `check_reproduce` before writing the
   `-- cause` and `-- reproduce` blocks.
1. Run
   `explain <file> --comparison <id> --bucket <cube_only|dashboard_only|value_differs|dims_differ> --sql <draft.sql> --cause C1=dashboard:<plain words> ...`
   through the runner, with a `--cause` for every cause literal the query
   returns. Its checks catch the common mistakes, not every one: read the
   explanation yourself.
1. Show the analyst the explanation file and the per-cause counts `explain`
   printed, and wait for an OK before the file is kept for commit. On a no,
   delete the file and run `validate` (or `sort`) again.
1. Explained means 2 things: `UNEXPLAINED` is 0 for the item, and each bucket's
   rule is a literal model predicate, not a paraphrase of a doc. For the rows a
   predicate drops, a second aggregate shows the value (the date, the flag, the
   missing key).

- Work cause-first: explain a cause once, on the comparison that shows it most
  clearly, let it run on every comparison of that model, then work comparison by
  comparison on what is left. Delete a duplicate explanation file to share one.
- Never write or edit an explanation's `-- unchanged` or `-- saved` lines by
  hand. Deleting the stored file saves the draft without the rows check and
  re-opens every decision on it: the analyst approves them again through
  `decide`.
- Trace (`sort --trace`) only items no explanation has a lead for. At 5 models
  deep a live trace can refuse until models 4 and 5 levels below the side's
  table have compiled SQL: run the printed command, in a checkout whose dbt code
  built the tables, once for every view you sort.

### Step 7: Decide

Read each pile's items and pick the call (the calls and their tasks:
`docs/guides/cube-validation.md`, _Decisions_):

- Map under `filters:`: once the analyst approves the batch, map the field under
  the comparison's `filters:` instead of recording a decision, then run
  `rebuild-sheet` again on the comparisons it sits on, since the rebuild check
  records the missing field. `same field, different coding` is not a map: the
  codes differ, and the item stays where `sort` put it.
- A sheet filter with no Cube mapping opens its evidence with a label. "Cube
  offers it as `<member>`, unmapped" is a lead: confirm the member is the same
  field, then map it. A `filters_nothing` item takes its label's default call,
  quoting the evidence; with a candidate member, check it and map it instead.
- A `cause` item is Deliberate when the explained step is intended on that side;
  a Known issue when an open GitHub issue names the step (the call is the one
  that issue fixes, `fix_source` for source data or `fix_cube` for the Cube
  model, with the issue as `task`); Owner when only the owner can settle it,
  such as which side's rule is intended or which of 2 formulas is right. Owner
  becomes a `domain_owner` decision with an empty `task`, and only these become
  questions in `ask-owner`.
- A formula item (`<id>:formula`): decide it with `formula: true`, usually
  `domain_owner`, and give the comparison `definitions:` so the owner sees both
  formulas.
- `deliberate`: say what the Cube member counts in its `description:`; the
  reasoning stays in the decision.
- The tool does not read Asana: when a `fix_source` call's fix-source task under
  the fixes task is completed, run `validate --all` again.
- A `fix_source` call opens no GitHub issue: it gets a subtask under the fixes
  task (`tasks.dashboard_fix`), created in step 8 for the analyst to confirm.
  Only a Cube-fix issue (`tasks.cube_fix`, 1 per domain) is opened for a call,
  and it says `Refs #<validate>`, the validate issue: cube-builder's _Sweep_
  lists what refs the validate issue, so its task lands under the validate task.

Draft and approve:

- Draft a reason for every item, so the analyst edits rather than writes. A
  close quotes the item's `evidence_posted` in `sort.json` (masked), never the
  terminal's exact counts, since the reason is committed, or names the issue. An
  owner item's reason names the explained step and the question it leaves.
- Show the analyst one batch, numbered across piles in pile order, owner items
  last; each line has the label, the evidence, the call and the drafted reason.
  On "approve all" or "approve all but 2 and 6", the excluded items stay
  unrecorded until the analyst says where they go.
- Write the approved items, owner items included, to `approved.json` in the
  session scratchpad: a JSON list of
  `{"id", "call", "reason", "task", "item", "cause", "owner"}`. Read
  `answers.py` `approved_decisions` before writing it. Map items, items in
  `investigate` and cell sets are not in it.
- `owner` is `true` only when the call is the owner's, relayed by the analyst:
  `decide` then writes `answer: <the call>` and re-approves in place the cause
  or formula decision the item already has, whatever its call. When the owner's
  call still stands, mark the entry `"owner": true`, or the file stops saying
  the owner made it and a `domain_owner` call is asked again.
- Then `decide <file> <approved.json>`: an explained row group becomes one
  `cause:` decision per cause that has none yet, never a `group:` decision.
- When the analyst decides a whole comparison is not worth explaining, approve
  `{"id", "comparison": "<comparison id>", "call": "deliberate", "reason"}` in
  place of an `item`. Use it only on the analyst's word, never to clear
  `investigate` faster: the comparison's unexplained groups leave "Still with
  the analyst". A changed SQL sends it to re-confirm: approve the same entry
  under the same id. Never hand-write one.
- Re-confirm a cause or formula decision by approving the item again in
  `approved.json` and running `decide`, which rewrites the call, reason, task
  and fingerprints under the decision's own id (a formula item's decision is
  found by its comparison). Nothing is deleted by hand. A cause decision whose
  rows an explanation edit moved decides nothing until re-approved through
  `decide`, never by pasting new fingerprints.
- Run `validate` (or `sort`) after `explain` saves a new explanation and before
  the next `decide`: `decide` checks a cause decision against a `group` decision
  on the closed groups the latest sort classified.
- Read a formula decision's state only after a full sort (`validate`'s always
  is), never after a `compare` alone: `compare` drops the kept formula check, so
  until a sort files the check's cells again a decision may read "no longer
  needed". Do not delete it on that reading.
- `sort`'s "No longer needed" list names a `fix_` decision's task: delete the
  decision only if the fix shipped. The tool deletes nothing.

By hand:

- Edit a decision by hand only to change one. A decision covers its group only
  while both fingerprints hold; do not copy fingerprints from another run.
- `decide` writes cause and comparison decisions; never hand-write one. Never
  hand-write a `group:` decision for an item `sort` holds in `investigate`:
  `decide` and `ask-owner` refuse while one closes such an item. Never edit
  `kinds` or `matched_only` by hand.
- After a hand edit to `decisions:`, run `reapply <file>` (`validate` applies
  them too).

Commit the verdict file (`src/cube/validation/verdicts/<key>.json`) and the
explanation files, the durable record, with the decisions, in the
validation-file commit.

### Step 8: Ask the owner

The owner's questions go in 1 comment on the validate issue, and each question
gets 1 approval subtask in Asana (format and states:
`docs/guides/cube-validation.md`, _The owner's side_). Mechanics for the Asana
MCP: `.claude/context/claude_ai_Asana.md`.

1. Give the file a top-level `tasks:` block,
   `{cube_fix: <the domain's Cube-fix issue>, dashboard_fix: <its Asana dashboard-fix task>}`:
   `record-answers` takes a `fix_cube` or `fix_dashboard` answer's task from it
   and refuses the answer without it.
1. Run cube-builder's _Sweep_ for the validate task before the run starts.
1. Run `ask-owner <files> --domain <domain>`. It prints the comment (opening
   `## <domain> owner review <YYYY-MM-DD>`): the numbered questions ready for
   the owner, each with the owner's hand checks, and a link to the questions
   JSON. It writes the questions JSON in `reviews/` and 1 approval subtask draft
   per question to `owner-subtasks.md` in the run cache (stderr names the path).
   It refuses a review where 2 files share a decision id: give one file's
   decision a new id before rendering again. A decision waiting to be
   re-confirmed is no question: `ask-owner` names those on stderr, with their
   ids, and points to `To re-confirm` in the view's result; re-decide each as
   step 7 says, then render again.
1. Its first run stops after writing the `reviews/` files. They are masked like
   the comment: read them before committing, as git keeps them. Commit and push
   them as a validation-file change, with the explanations, or the comment's
   links find nothing.
1. Show the draft to the analyst, then post it with
   `mcp__github__add_issue_comment` on the validate issue. When stderr names
   numbered comment files (the comment would pass GitHub's 65,536-character
   cap), post each file as a comment, in order. Note the first comment's id.
1. Fill in `owner-subtasks.md` with the analyst, 1 draft per question:
   - Title: the proposed answer in policy words, ending in exactly 1 label:
     `(deliberate)`, `(fix the dashboard)`, `(fix Cube)` or `(fix the source)`.
   - Line 1: the reason. It becomes the decision's note in git, so check it for
     a name, email, ID or phone number before creating the subtask.
   - Lines 2 and 3 stay as `ask-owner` printed them, with line 3 the posted
     comment's link.
   - For `(fix the source)`, line 4 is the fix-source task's link; the task is
     created below, with the subtasks.
1. Show the analyst each subtask's title and description, then on their
   confirmation, with the Asana MCP:
   - For each `(fix the source)` question, create its fix-source task under the
     fixes task (`tasks.dashboard_fix`) and put its link on line 4.
   - Create the decisions task if the dashboard has none (`create_tasks`,
     `Type: Decision`) under the dashboard's **build task**, never under a PR
     task.
   - Create 1 approval subtask per question under it (`create_tasks`,
     `resource_subtype: approval`, assigned to the owner). Give the description
     as plain `notes`, lines separated by newlines, not `html_notes`.
   - Make the validate task depend on each (`update_tasks` `add_dependencies` on
     the validate task).
1. Run cube-builder's _Sweep_ again. Then write `task: "<subtask link>"` into
   each decision of each question (the decision ids on its line 2) and commit it
   as a validation-file change. The link is the subtask's `permalink_url`, as
   `get_task` returns it (request `opt_fields`
   `approval_status,notes,permalink_url`).
1. Render `ask-owner` again, show the analyst the comment, and on their
   confirmation edit the first posted comment so each question links its
   subtask: write the body to a file in the session scratchpad, then
   `gh api -X PATCH repos/TEAMSchools/teamster/issues/comments/<id> -F body=@<file>`.
   Then read the comment back (`mcp__github__issue_read`) and check its body
   matches the rendered file. A later round for the same domain edits that
   domain's comment in place; a new domain gets a new comment.
1. Tell the analyst the owner answers in their own Claude Code session by saying
   "walk me through the <domain> owner review on #<validate>" (the
   `cube-validation-answers` skill). When that session reports the pinned SQL
   expired, run `validate --all`, render `ask-owner` again, and edit the
   comment.

### Step 9: Record the approved answers

Written so a scheduled job could follow it unchanged. Triggered by "pick up the
approved answers for <dashboard>".

1. List the dashboard's decisions task's subtasks (the parent's subtasks:
   approval subtasks belong to no project), with `opt_fields`
   `approval_status,notes,permalink_url`. Keep those whose description (`notes`,
   split on newlines) has a line 2 starting with `Q` and whose `approval_status`
   is `approved`. Never read `completed`: Asana completes approve, reject and
   request changes alike. Skip any subtask with an Asana comment starting
   `Handled:`.
1. Skip a kept subtask when every decision id on its line 2 already carries
   `(approved: <its permalink_url>)` in its reason.
1. A subtask with `approval_status` `rejected` or `changes_requested`, or whose
   decision ids are gone from the files or no longer `domain_owner` (re-decided
   since): tell the analyst, with the owner's note from its comments, and write
   nothing. List it every run until the analyst closes it out with an Asana
   comment on it starting `Handled:` (for example
   `Handled: replaced by <new subtask link>` or `Handled: re-decided`). A
   rejected or replaced `(fix the source)` subtask's fix-source task under the
   fixes task is completed by the analyst in that close-out.
1. Build the answers file in the session scratchpad: 1 fenced `json` block, 1
   entry per subtask that passes every keep rule above (a misfit entry refuses
   the whole file, so leave out any other),
   `{question, decisions, call, note, approval, task?}`:
   - `question` and `decisions`: from line 2 (`Q<n>`, the ids split on `, `).
   - `call`: from the title's label (`(deliberate)` `deliberate`,
     `(fix the dashboard)` `fix_dashboard`, `(fix Cube)` `fix_cube`,
     `(fix the source)` `fix_source`).
   - `note`: line 1. Check it for a name, ID, email or phone number first; if
     one is there, tell the analyst, who proposes a corrected subtask for the
     owner to approve again (the bad one is closed out with `Handled:`).
   - `approval`: the subtask's `permalink_url`.
   - `task`: line 4's link, for `fix_source` only.
1. Run `record-answers <files> --answers <file>` (`<files>`: the union of the
   validation file paths on line 2 of the kept subtasks) without `--yes`, show
   the analyst the printed changes, and on their confirmation run it again with
   `--yes`. It re-applies the decisions to each file's saved run offline; a file
   it prints as "not re-applied" needs `validate`. "already recorded" means the
   answer is in the files: nothing to do.
1. On a refusal, tell the analyst why; never edit the answers file to make it
   pass. A bad note goes back to the analyst's corrected subtask.
1. Draft the recording commit for the analyst: on the dashboard's open
   validation PR, else a new PR with `Refs #<validate>`. Push on their word.

Closing:

- There are no wave or owner review issues. The validate issue closes with the
  results PR (`Closes #<validate>`) once every question is recorded, nothing is
  left with the analyst, and no sheet is left uncovered.

### Step 10: Describe

1. Run `describe <files>` (no credentials, writes nothing): per measure, every
   `deliberate` decision (the analyst's, or an owner's answer) as what differs
   and its reason, and a draft `meta.ai_context` sentence ("Differs from
   <dashboard> on purpose: ...").
1. Show the analyst the draft and reword it with them: plain words, no student
   or staff value, under Cube's 2,000-character cap.
1. On a branch of its own off `origin/main`, Read
   `.claude/rules/cube-authoring.md` and add the sentence to the member's
   `ai_context` (the view's, for a note on reading the whole view; a view
   override restates the member's own), keeping any text already there.
1. Run `uv run pytest tests/cube/`, open the PR (`Refs #<validate>`), and merge
   it with the validation PR or after it.

## Renaming a validation file

To give a file named for its view its dashboard key, run this once, on a branch
rebased onto `main`:

1. `git mv` the validation file to `src/cube/validation/<key>.yml`, its
   `explanations/<view>/` folder to `explanations/<key>/`, and each
   `reviews/<view>*` file to the new key's name; a review spanning several of
   one dashboard's files moves to `reviews/<dashboard>.json`, not `<key>.json`.
1. Move the run cache with the file:
   `mkdir -p ~/.cache/cube-validation/<key> && mv ~/.cache/cube-validation/<view>/* ~/.cache/cube-validation/<key>/ && rmdir ~/.cache/cube-validation/<view>`.
   `<key>/` may already exist as cube-builder's working folder, and a bare `mv`
   would nest the view's folder inside it.
1. Commit the moves as a validation-file change, apart from tool changes.
1. Run `validate <file> --all` before `explain` or `sort`. Scratch tables are
   named by key, so the old ones are not found: `explain` and `sort` refuse with
   "no saved rows" until a compare saves them under the new name. A plain
   `validate` would read the moved results as current and compare nothing; a
   file whose `fact:` changed compares in full either way. That production run
   also writes the key's verdict file; commit it.

## Reporting a result

- A measure reads "validated" only when every cell passes and nothing is open.
  Otherwise it reads "differs", with its open items: open row groups, missing
  cuts or filters, and cell differences to sort. A measure of a comparison not
  compared yet reads "not compared yet".
- `scope` filters Cube's measure query, not only its rows: a scoped comparison
  checks a narrower number than an unscoped Cube query returns. Say so when
  reporting a scoped measure.
- Sources read as they are now (Google Sheets externals) are named in the
  result; carry that caveat into the owner review comment.
