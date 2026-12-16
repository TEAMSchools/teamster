# Cube Validation

The Cube validator checks that a Cube measure gives the same numbers as the
Tableau dashboard it replaces. This guide is for 2 readers: the analyst who runs
a validation, and the dashboard owner who answers its questions. It explains
what each step does and why. The step-by-step runbooks are linked under
[Where to go next](#where-to-go-next).

For the whole process of moving a dashboard to Cube, from kickoff to the last
validated row, see [Moving a dashboard to Cube](cube-dashboard-build.md).

**Jump to:** [Who does what](#who-does-what) ·
[What a validation checks](#what-a-validation-checks) · [The steps](#the-steps)
· [Reading a result](#reading-a-result) · [Decisions](#decisions) ·
[When a comparison is skipped](#when-a-comparison-is-skipped) ·
[The owner's side](#the-owners-side) · [What it costs](#what-it-costs) ·
[What stays private](#what-stays-private)

## Who does what

- The analyst runs the validator with Claude Code, explains each difference, and
  approves every decision.
- The dashboard owner (the domain owner) answers the questions only they can
  settle, in their own Claude Code session. The owner never runs the validator
  or edits its files.
- Claude runs the commands and drafts the text. The validator itself never posts
  anything to GitHub, Slack, or Asana. Claude posts only what the analyst
  approved, or, in the owner's session, what the owner confirmed.

To start, ask Claude Code to "validate `<dashboard>` in Cube". The
`cube-validation` skill runs each command for you. Commands that need Tableau or
Cube credentials run through a short test file that Claude writes and deletes,
so you do not run them by hand.

Each dashboard has 1 validation file per Cube view it reads,
`src/cube/validation/<dashboard>.yml` for a dashboard on 1 view (the
`cube-validation` skill has the naming rule). A dashboard that reads several
views has 1 file per view, such as `lit_dashboard__scores.yml`. It holds the
comparisons (1 sheet and 1 measure each), the decisions, and the links to the
owner's approval subtasks in Asana. Cube never loads these files.

A dashboard has 1 validate issue in GitHub,
`test(cube): validate <dashboard> in Cube`, and a validate task in Asana. It
holds the whole validation: the owner's questions go in a comment on it. Each
sheet is validated once, after the last build that changes what it reads, so
validation starts when the build's last PR has merged.

## What a validation checks

A comparison checks 1 dashboard sheet against 1 Cube measure at 3 levels:

- Rows. The validator rebuilds the dashboard's rows in SQL and matches them, row
  by row, to the rows Cube counts. A row that only 1 side holds is an unmatched
  row.
- Cells. Each number the sheet shows (a cell) is compared with Cube's number for
  the same filters.
- Formulas. A cell can differ even when every row in it matched on both sides.
  That cell is a formula difference: the 2 sides compute the number differently.

A measure reads `validated` only when every cell matches and nothing is open.
Otherwise it reads `differs` and lists its open items. A measure whose
comparison has not run yet reads `not compared yet`.

A validation does not check everything:

- It checks the sheets and filter choices you configured, not every view of the
  dashboard. A filter choice that no export covered is listed under "Cuts to
  check in the browser", for you to check by hand.
- It checks 1 moment: the data as of 1 fact build in the last 7 days (see
  [Which moment each side reads](#which-moment-each-side-reads)). New data alone
  does not make a result stale. Run `validate --all` to check again after a data
  change.
- A dbt table model is read as data, so a plain `validate` cannot see a change
  to its SQL either. After one, run `validate --all`.
- A comparison with a `scope` checks a narrower number than a plain Cube query
  returns. Say so when you report that measure.
- A source read as it is now, such as a Google Sheet, cannot be pinned to the
  run's moment. The result names it.
- An identifier column reads `not compared: identifier column`. The validator
  does not compare its values, for privacy. Never compare them by hand.
- A candidate member reads `not compared: Cube serves it from a pre-aggregation`
  when a rollup answers its query: the rollup cannot be priced, so the member
  stays a lead.

### Which moment each side reads

A fact build takes time, and the 2 sides read it at different ends. The
validator rebuilds the dashboard's rows as of the build's start, and Cube
answers as of its end. A table both sides read must not change in between: a
comparison that reads one that did is skipped (see
[When a comparison is skipped](#when-a-comparison-is-skipped)). A dimension
table only Cube reads can change, and a rebuild of it can move rows with no
fault in either side. The result lists such tables under "Dimensions that
changed between start and end". A difference that one of those rebuilds explains
comes from the moment, not the model: name the table when you report it, and do
not count it as a finding.

## The steps

Each step below names the command Claude runs. Run `--help` on any command for
its options: `uv run python -m scripts.cube_validation <command> --help`.

1. Find the field: `find-field` ranks the workbook fields that could match a
   Cube measure. A field with a similar name can mean something else, so you
   confirm the right one before anything is written. It reads Tableau and Cube
   and runs no BigQuery query.
2. Read the sheet: `read-sheet` reads the chosen sheet from a downloaded
   workbook, offline. It lists the sheet's fields, filters, and table
   calculations, and anything that blocks the next step. It needs the list of
   Cube's members that `members` saves, so Claude runs `members` first.
3. Write the comparison into the validation file, with Claude. It includes the
   sheet query, the SQL that rebuilds the sheet (see
   [Writing a sheet query](#writing-a-sheet-query)).
4. Rebuild the sheet: `rebuild-sheet` runs the sheet query and checks that it
   reproduces every cell of the sheet's export. A match is saved as the
   comparison's rebuild check. Tableau changes go only to a copy in the
   `TEMP-CB` project.
5. Validate: `validate <file> --local-main` compares the file with Cube and
   sorts the result, all on 1 Cube. It runs these steps in order:
   1. Re-key: carries formula decisions forward when only the validator's
      reading of Cube's formula changed (see [The re-key](#the-re-key)).
   2. Compare: compares each comparison with Cube at 1 fact build. It prices its
      queries first, and saves each comparison's unmatched rows for the next
      steps.
   3. Re-key again, for a result the compare brought back from an unfinished
      run.
   4. Apply the decisions, when the file's decisions changed since the run:
      after a hand edit, a `decide`, or a re-key.
   5. Sort: puts every open item into a pile (see
      [The sort piles](#the-sort-piles)) and writes `sort.json` beside the run's
      `run.json`. The sort is always full: every comparison, explanations on.
   6. Write the verdicts.
   7. Check Cube Cloud (see
      [Running without Cube Cloud](#running-without-cube-cloud)).

   A step that refuses ends the command and names the step. What the earlier
   steps wrote is kept. When nothing was compared and the saved sort read the
   same run, explanations and Cube, `validate` skips the sort and says so;
   `sort` forces one. After a validator update, run `sort` once: `validate`
   cannot see a change to sorting that has no version bump.

   `compare` and `sort` stay for narrow uses: `compare --comparison <id>` to
   compare only the comparisons named, `sort --trace` to trace the rows no
   explanation explains, and `sort --comparison <id>` to sort only the ones
   named. Whoever runs them apart runs `sort` after every `compare`, on the same
   Cube.

6. Explain: `explain` saves an explanation, a SQL query that names a cause for
   each unmatched row. You and Claude write it together, 1 cluster of rows at a
   time (see [Explaining a cluster](#explaining-a-cluster)). Explanations are
   saved under `src/cube/validation/explanations/`. After `explain` saves a new
   explanation, run `validate` again before the next `decide`: the new
   explanation makes it sort.
7. Decide: `decide` writes the batch of decisions the analyst approved into the
   validation file. See [Decisions](#decisions).
8. Ask the owner: `ask-owner` drafts the owner review comment for the validate
   issue, `## <domain> owner review <date>`, 1 per round of questions, and 1
   approval subtask draft per question. It runs twice. The first run writes the
   questions file and the "Still with the analyst" file, then stops. Read both,
   then commit and push them with the explanations. The second run prints the
   comment. Claude posts it after the analyst reads it, creates the approval
   subtasks in Asana, writes each subtask's link into its decisions' `task`, and
   edits the comment so each question links its subtask (see
   [The owner's side](#the-owners-side)).
9. The owner answers in Asana: each approval subtask holds the analyst's
   proposed answer, and the owner approves it or asks for changes. See
   [The owner's side](#the-owners-side).
10. Record the answers: when the analyst says "pick up the approved answers for
    `<dashboard>`", Claude reads the approved subtasks and `record-answers`
    writes each answer as a decision. It first prints the changes. It writes
    them only when run again with `--yes`.
11. Describe: `describe` drafts a sentence for each measure that differs on
    purpose. That sentence goes into the Cube member's `ai_context`, so Claude
    can tell Cube's users why the number differs from the dashboard.

The questions file sits in `src/cube/validation/reviews/`. It is named for the
validation file's key (`<key>.json`), for the dashboard when the review covers
several of 1 dashboard's files, or for the domain when it covers files of
several dashboards. The "Still with the analyst" file sits beside it, named
after it: `<name>-still-with-analyst.md`.

After a hand edit to the decisions in a validation file, the next `validate`
applies them to the saved run. `reapply` does the same with no Cube and no
compare.

A verdict is a pass or fail for a Cube member. `validate`, `sort`, `decide`,
`record-answers` and `reapply` also write each file's verdicts to
`src/cube/validation/verdicts/<key>.json`, beside the validation file. Commit it
with the decisions. It holds member names, comparison ids and the decision calls
only, never rows. It is written only from a production run, against production
Cube and the production marts, or from a `--local-main` run (below) while
`main`'s `src/cube` is unchanged. The `sort` must run on the same Cube as the
`compare`, or verdicts are left as they are. A `sort` of a run of the production
marts on any Cube but production Cube or a `--local-main` one of `main`'s
`src/cube` (the run's own tree, for a `--local-main` run) leaves `run.json` as
it is and keeps no formula check, and a compose files only the formula checks
such a Cube computed. Verdicts are left as they are while `run.json` files cells
from a formula check run on a `src/cube` main no longer has. One `sort`, against
production Cube or with `--local-main`, drops such a check and runs it again on
its own Cube; `sort --comparison` does so only for the comparisons it names. If
a `compare` stopped before composing its run, the reason says to `compare`
again, then sort. A trial build neither writes it nor changes it. A validation
file whose last run predates verdict files needs a fresh production `validate`
before its verdicts can be written.

A comparison passes when every difference is explained and accepted, or fixed on
the dashboard. It fails on any difference still open, any that needs a fix to
Cube or the source data, any the owner has not answered, and any cell the
formula check could not compare, except where no rows both sides hold. 3 failure
reasons need a change to the validator's code or to the validation file: "the
rewrite differs", "a join fans out" and "rows bypass `rows`". Every other reason
clears when `validate` runs again, or with a higher `--max-usd` when a cost cap
stopped it.

Failures land on measures. A measure, and each column a comparison's rows hold
as values, fails if any comparison covering it fails. A dimension or filter
passes when a comparison covering it passes. Otherwise it has no verdict, and it
never fails. A member that is a measure in 1 comparison and a dimension in
another fails if its measure side fails.

A production `compare` marks the committed file as out of date until the next
`sort`, and a file out of date fails all its members. `validate` runs both, so a
`validate` that finishes leaves the file current. A file with an
`asana_dashboard` key (its dashboard's task in "Data Marts + Semantic Layer")
decides which Asana rows get the `validated` tag. The sync reads the files from
`main`, so the tags change once the validation work merges, and every machine
gets the same answer. A row gets the tag when at least one of its dashboards has
a verdict for every member the row names and none of its dashboards fails;
otherwise the sync removes it. It reports any verdict file that names a gid
which is not a dashboard task.

### Sheet coverage

A dashboard built measure-first gets 1 comparison per measure, so it checks only
the sheets its author picked. Other sheets of the same dashboard can differ in
their own filters, gates and table calculations, and nothing compares them. So
`validate` ends with a `== Sheets ==` section that lists the published sheets no
comparison covers.

Only a sheet that shows a number counts: one with an aggregated measure, or
Measure Values, on its rows, columns, marks, title or labels. Title, text,
link-button and filter sheets have nothing to compare and are left out. A sheet
is published when it is a view on Tableau Server or sits in the layout of a
dashboard that is, so a sheet in a hidden container of a published dashboard
still counts.

A sheet is covered when any comparison of the dashboard names it, on or off, or
a `not_compared` entry does. The entry is a top-level list in a validation file,
`- {sheet: <name>, why: <reason>}`, for a published sheet that is deliberately
not compared. Coverage counts across every validation file that shares the
file's `asana_dashboard`.

The output has these lines:

- `Sheets not covered: N`, then 1 sheet per line. Add a comparison or a
  `not_compared` entry for each.
- `Every published sheet is covered.`
- `Stale not_compared entries: N`, after either of the first two: an entry for a
  sheet that is gone or now has a comparison. Fix each.
- `Sheets not checked: <why>`: Tableau could not be read. The command does not
  fail on it.

`validate` saves the published worksheets to `<cache>/<key>/coverage.json` (the
file's key folder in the validator cache) and writes the verdict file's `sheets`
with `checked` and `not_covered`, the gaps (`null` when not checked). Gaps are
computed from today's files, so a new comparison clears its sheet without
another Tableau check. A comparison on a workbook the last check never read
turns the file back to not checked until `validate` runs again, since that
workbook's sheets are unknown.

Each file keeps its own check, so in a dashboard of several files, run
`validate` on each one. Two limits are by design: only the workbooks some
comparison names are read, so a workbook of the dashboard with no comparison at
all is not checked; and sheets are matched by name, so 2 published sheets with
one name across the dashboard's workbooks count as 1.

The Asana `validated` tag waits for coverage. The sync withholds it while any of
the dashboard's files has an uncovered sheet or was never checked.

### Writing a sheet query

The sheet query must compute each cell the way Tableau does, table calculations
included. One trap is a `% of Total` on a distinct count (`COUNTD`). Tableau
divides by `TOTAL(COUNTD(...))`, which it computes again over the whole
partition: the distinct students (or other entities) there, not the sum of the
marks. A student who sits at 2 marks counts once in Tableau's total. A sheet
query that divides by `sum(n) over (...)` counts that student twice, so its
percentages come out too low. Divide by `count(distinct ...) over (...)`
instead.

### Explaining a cluster

Explanations are written with the analyst, in short turns, 1 cluster of
unmatched rows at a time. Before any SQL, Claude shows the clusters: how many
rows sit on each side, and how they split by each column the rows group on.

Read the 2 totals together. Cube-only and dashboard-only totals that are nearly
equal usually mean the 2 sides' rows fail to join at the grain, not that rows
are lost: the same records sit on both sides under keys that do not match. Look
for the key that differs before looking for a filter that drops rows.

When to stop and ask for context is under [What it costs](#what-it-costs).

### Running without Cube Cloud

`validate`, `members`, `compare`, `sort`, `explain` and `find-field` take
`--local-main` (`rebuild-sheet` never talks to Cube). `validate` starts the
server once, and its compare and its sort both use it. The command fetches
origin main, and refuses unless the main checkout's `src/cube/package-lock.json`
matches main's and its `node_modules` was installed from it (run `npm ci` in
`src/cube` when it says so). It exports `origin/main`'s `src/cube` into a new
folder in the validator cache, and runs that checkout's own `cubejs-server`
there on a free port with login checks on, never through `npx`. The server takes
no Cube setting from your shell, nor `NODE_OPTIONS` or `NODE_PATH`, only the
validator's. The command uses it, then stops it and deletes the folder when it
ends, also when it is stopped with SIGTERM or SIGHUP. A folder or server log a
stopped command leaves behind is removed by a later `--local-main` command once
it is a day old. It needs neither `CUBE_REST_URL` nor `CUBE_API_SECRET`, except
for the Cube Cloud check below. BigQuery auth is the machine's Application
Default Credentials, and Claude's runner still goes through the pytest secrets
fixture, for Tableau. BigQuery spend is priced and capped as before. Rollups are
never built, so a query Cube would answer from a pre-aggregation is refused.

Runs and `members.json` record `cube_source` (`commit` and `tree`). `tree` is a
fingerprint of the files under `src/cube` the server may read: everything but
`validation/`, `mcp/`, and `*.test.js`, `*.live.js` and `*.md` outside `model/`,
so merging a validation file leaves it as it is. Every file in `model/` counts,
though Cube compiles only its `.js`, `.yml`, `.yaml`, `.jinja` and `.py` files:
a file Cube may come to read never escapes the fingerprint. Verdicts are written
from a local run only while its `tree` equals `origin/main`'s, fetched once per
command (a `--local-main` command uses its own fetch), and again just before
`sort` writes, since a long sort can outlast it. Otherwise the reason is printed
and verdicts are left as they are. After `main`'s `src/cube` changes,
`validate --local-main` (or `compare --local-main`) records the new tree even
when no comparison needs comparing again. `sort` of a local run refuses unless
it runs with `--local-main` too, on the same tree, since it queries Cube again;
it refuses before starting the server. `asana_sync.py --members` applies the
same rule.

A `--local-main` run proves the model on `main`, not that Cube Cloud serves it:
a deploy can fail or lag. So `validate --local-main` ends by checking Cube
Cloud, when `CUBE_REST_URL` names production Cube, `CUBE_API_SECRET` is set, and
the run read the production marts. For each confirmed comparison with a current
result, it asks Cube Cloud to compile the same queries and compares the SQL with
what the local server compiled. It prints how many comparisons Cube Cloud
compiles the same, and names each it compiles differently (its deploy may lag
`main`) or cannot compile, with Cube Cloud's reason, such as a member not
deployed yet. It writes the comparison ids to `deployed.json` beside the run's
`run.json`.

The check only reports. It compiles the queries and runs none: its only BigQuery
query reads the network's school list. It never holds or changes a verdict,
never fails the command, and changes no committed file. When it cannot run (a
variable unset, a URL that names another Cube, a dev build, or any error), it
prints `Cube Cloud not checked` and why. A `validate` without `--local-main`
asked Cube Cloud itself, and says that `main`'s model was not checked.

### Example

The examples on this page are made up. Say the analyst validates `books_read` on
an invented Reading Club dashboard. `validate` finds 30 rows that only Cube
counts. `sort --trace` traces them and prints a lead: relaxing the dashboard's
`status != 'archived'` filter brings back 30 of 30 rows. The analyst writes an
explanation that files those rows under 1 cause, "dashboard: the dashboard drops
archived records". That cause is a question only the owner can answer, so the
analyst decides it `domain_owner`, and `ask-owner` asks it: should archived
records count?

## Reading a result

### The sort piles

`sort` puts every open item into exactly 1 pile. An item is a group of unmatched
rows, a set of differing cells, a formula difference, or a sheet filter or cut
that Cube does not have.

| Pile              | What it means                                                     | What you do                                                              |
| ----------------- | ----------------------------------------------------------------- | ------------------------------------------------------------------------ |
| `map_filters`     | A sheet filter matches a Cube member with the same values         | Map the filter under the comparison's `filters:`, then rebuild the sheet |
| `filters_nothing` | A sheet filter with no Cube member keeps every value on the sheet | Decide it, usually with the call its label suggests                      |
| `cause`           | The difference has an explained cause                             | Decide it, or send it to the owner                                       |
| `investigate`     | No explained cause yet                                            | Explain it with Claude; it never goes to the owner as a question         |

Items in `investigate` do not block the rest. You can decide every other item
and ask the owner what is ready.

### A cause

A cause is the step that explains why rows sit on 1 side only, or why a cell
differs. A cause comes from 1 of these:

- a saved explanation, which names a cause row by row
- a filter or cut in the workbook that Cube does not have
- a filter the comparison applies to the dashboard side (`dashboard_filters`)
- for a formula difference, the run's own matched rows, with no explanation

A trace lead, a Cube member's description, or a pattern in the cells is a lead,
not a cause.

A trace lead reads like `lead: relaxing <step> brings back 30 of 30 rows`. It
points at the SQL step to test next. It proves nothing on its own.

### A formula difference

Each comparison's formula cells form 1 item, `<comparison>:formula`. Its cause
reads 1 of 2 ways:

- `differing cells hold no unmatched row`: every row in those cells matched, so
  the 2 sides compute the number differently.
- `differing cells differ on matched rows`: the formula check recomputed the
  cells on the rows both sides hold, and they still differ.

A formula difference usually goes to the owner, who decides which calculation is
right. Give the comparison `definitions:` so the owner sees both formulas.

A decision on a formula difference covers the kind it was made on, in the plain
words above:

- `all_rows_matched`: every row in the cell matched, and the numbers differ.
- `not_all_rows_matched`: the cell holds unmatched rows, and still differs on
  the matched ones.

More or fewer cells of a covered kind re-open nothing. A cell of a kind the
decision did not cover does.

### "formulas not compared"

A cell reads `formulas not compared: <why>` when the formula check could not
recompute it. The cell still closes when the row groups in it close. The owner
sees that comparison under "Notes". A reason in the data or the configuration
clears on the next `validate`. A cap or a BigQuery or Cube error needs a fix and
another `sort`.

### "Still with the analyst"

This section of the owner review comment counts what the analyst has not settled
yet, per comparison: items not explained yet, and items explained but not
decided yet. It also lists comparisons that were never compared, are stale, or
were skipped, unless the analyst decided the whole comparison and its entry has
not changed since the run. Its items are not questions, and the owner does not
answer them. The owner can still say if one looks familiar. The items, one by
one, are in the "Still with the analyst" file beside the questions file (see
[The steps](#the-steps) for both names), which the section links.

### "Notes"

This section of the owner review comment lists what the run did not check:
formulas not compared, and total rows that the rebuild check skipped. A measure
that reads "validated" covers its cells, not its total rows. When nothing else
is open, the heading reads "Notes (nothing left to explain)".

## Decisions

A decision closes a sorted item. It has a call and a reason. Claude drafts each
reason, and the analyst edits and approves them as a batch. A `map_filters` item
takes no decision: you map the filter instead. A set of differing cells takes
none either: it closes once the row groups in its cells close.

| Call            | What it means                              | Task it links                         |
| --------------- | ------------------------------------------ | ------------------------------------- |
| `deliberate`    | The difference is intended                 | None                                  |
| `fix_dashboard` | The workbook or its view is wrong          | The domain's Asana dashboard-fix task |
| `fix_cube`      | The Cube model is wrong                    | The domain's GitHub Cube-fix issue    |
| `fix_source`    | The source data is wrong                   | A subtask under the Asana fixes task  |
| `domain_owner`  | Only the owner can say which side is right | The owner's approval subtask          |

A recorded owner `deliberate` answer keeps its approval subtask link as `task`.

Only `domain_owner` decisions become questions for the owner. The other calls
are listed in the owner review comment under "Also decided (no answer needed)".

What a decision holds on depends on its kind:

- a cause decision holds while its explanation still gives the cause the same
  rows; changed SQL alone re-opens nothing
- a formula decision holds while the difference is of a kind it covered, Cube's
  measure and the sheet's formula are unchanged, and so are the `definitions:`
  it recorded; one written before the kind rule also holds only while the SQL on
  both sides stays the same
- a group or whole-comparison decision holds while the SQL on both sides stays
  the same

The SQL can change with no edit to the comparison's own models. When a
comparison's SQL passes half of BigQuery's query-size limit, the validator
switches to reading each view once from a `WITH` clause, and that changes the
SQL. So an edit to an unrelated upstream view can push a comparison near that
point across it, and send its group or whole-comparison decisions back to be
confirmed. Cause decisions, and formula decisions that record their kinds, are
not tied to the SQL.

A cause, formula or whole-comparison decision that no longer holds waits to be
confirmed again. The analyst approves it again through `decide`, whoever made
the call: the owner's answer is not kept unless the approved entry says it is
the owner's, and a `domain_owner` call is asked again. When the analyst decides
a whole comparison is not worth explaining further, 1 `deliberate` decision can
close all of its open row groups.

A comparison with `confirmed: false` is never compared, so a decision on it
cannot be confirmed again. Give it `why_off: {reason: ..., task: ...}`: no
`task` means off on purpose, a `task` (an issue or link) means it waits on that
fix. The decisions on it are kept as written, listed under "Comparisons off" in
the result and not to re-confirm, and they apply again when the comparison is
turned on. `compare` says why it skips an off comparison, and the owner review
comment's "Notes" list the ones with a reason, so the reason must never name a
person. The tool files no issue for the fix: Claude drafts one for the analyst
to approve, and its body says which comparison to turn back on when it closes.

### The re-key

A formula decision records a fingerprint of Cube's formula for the measure
(`fingerprints.measure`), and the comparison's saved result records the same
fingerprint. When the validator changes how it reads Cube's formula, the same
formula reads as a new fingerprint, and every formula decision would wait to be
confirmed again for no reason.

`validate` re-keys those decisions instead. When a comparison's SQL is the same
as in its saved result, only the validator's reading can explain a new
fingerprint. `validate` then rewrites `fingerprints.measure` on each formula
decision of that comparison that held the old fingerprint, and in the saved
result. It prints the comparison and the decisions it rewrote, and asks you to
commit the validation file. Nothing else in a decision changes: the call, the
reason, the task and the owner's answer stay as they are. Only a production run
re-keys.

The re-key has 2 limits:

- It carries a decision forward on the old reading's word. Whatever the old
  reading could not see, it still has not seen.
- Once the comparison's SQL has also changed, the validator cannot tell a
  changed reading from a changed formula. The decision reads "Cube's formula for
  the measure changed" and waits to be confirmed again. The analyst checks it
  and approves it again through `decide`.

## When a comparison is skipped

`compare` checks every comparison before it spends anything, and skips a few
more while it runs. A comparison with a problem prints `Skipping <id>: <why>.`
and keeps its previous result. The rest are compared. Then `sort` names it as
`not compared: <why>`, and the owner review comment lists it under "Still with
the analyst".

| The reason says                                                   | What to do                                                                                       |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| No rebuild check, or the sheet query or workbook changed since it | Run `rebuild-sheet` again                                                                        |
| A member that Cube's model lacks                                  | Fix the member name in the validation file, or the Cube model                                    |
| The sheet is not on a published dashboard                         | Set `unpublished: true` only if you mean to compare that sheet                                   |
| Cube answered from a pre-aggregation                              | Add a Cube-only `scope` on a never-null member the rollup lacks, with `operator: set`            |
| A table changed during the build                                  | Pick another build with `--moment` (a second fact passes when the dashboard's inputs held still) |
| The dims put 2 rows in the same cell                              | Fix the dims so each cell is 1 row                                                               |
| A BigQuery error, with a job id                                   | Look the job up in BigQuery for the message                                                      |
| A BigQuery error that comparing again will not help               | Make the comparison's query smaller (below)                                                      |

2 BigQuery errors end in "comparing it again will not help", and each says why:

- "the SQL passes BigQuery's 1024K-character query limit": the query is too
  long, even with each view read once from a `WITH` clause.
- "the query needs more than BigQuery gives one query, such as a model read too
  many times": BigQuery's planner finds the query too complex. Read the model
  fewer times in one query.

A refusal about "7 days of warehouse history" is not a skip. The moment is older
than BigQuery keeps history, so pick a newer fact build or wait for the next
refresh. "Every comparison's latest result is current" is not a failure either:
nothing changed, so nothing needed comparing.

## The owner's side

The owner needs no code. Each question has an approval subtask in Asana that
holds the analyst's proposed answer. The owner approves it or asks for changes.

What the analyst sets up:

1. Claude posts the owner review comment,
   `## <domain> owner review <YYYY-MM-DD>`, on the validate issue. It holds the
   numbered questions, each with its evidence and the owner's own checks.
2. For each question, Claude creates 1 approval subtask under the dashboard's
   decisions task in Asana, assigned to the owner, with a plain-text
   description. The title is the proposed answer in policy words, ending in 1
   label. Line 1 of the description is the reason (Claude checks it for a name,
   ID, email or phone number first), line 2 names the question and the decisions
   it covers, and line 3 links the comment.
3. The validate task depends on each approval subtask, so it stays blocked until
   the owner answers.
4. Claude edits the comment so each question links its subtask.

What the owner does, in their own Claude Code session. They say "walk me through
the `<domain>` owner review on #N", and the `cube-validation-answers` skill
takes over:

1. Claude reads the questions from the file the comment links.
2. Claude asks 1 question at a time, in policy words, such as "Should archived
   records count as books read?"
3. For each question, Claude shows both definitions side by side, who differs
   and by how much (as bounds, such as `10+`), and what the validator found.
4. Claude shows the owner's own checks: the dashboard cell to read, and SQL to
   paste into the BigQuery console, with its price. The owner runs them, not
   Claude.
5. Claude shows the analyst's proposed answer. The owner approves it, or asks
   for changes with a note saying what they want instead.
6. At the end, the owner reads a summary. Only after the owner confirms it does
   Claude set each subtask in Asana: approved, or changes requested with the
   owner's note as a comment (posted to Asana, never written to git). The owner
   can also do this in Asana.

The label on a subtask's title is the call it records:

| The label             | The call it records |
| --------------------- | ------------------- |
| `(deliberate)`        | `deliberate`        |
| `(fix the dashboard)` | `fix_dashboard`     |
| `(fix Cube)`          | `fix_cube`          |
| `(fix the source)`    | `fix_source`        |

The description of a `(fix the source)` subtask links, on line 4, the fix-source
task that the analyst created under the dashboard's fixes task.

A different answer is a new subtask from the analyst: the owner's session never
creates one. The pinned SQL in a check stops working 7 days after the start of
the fact build the run compared, when BigQuery's history ends. The owner's
session says when. A cause question also carries reproduce queries on today's
data, which keep working. The owner can use those, or ask the analyst to run the
validation again.

What the analyst does next: say "pick up the approved answers for
`<dashboard>`". Claude reads the approved subtasks, shows the changes
`record-answers` would make, and writes them after the analyst confirms. Each
decision's reason ends with line 1 of the approved subtask and its link
(`permalink_url`), such as `Owner: <line 1> (approved: <link>)`. The owner's
free text never reaches git. Only subtasks that pass every check are recorded.

A subtask that was rejected or has changes requested, or whose decisions were
re-decided since, is reported to the analyst on every run and writes nothing. It
stays listed until the analyst closes it out with an Asana comment on it that
starts with `Handled:`, such as `Handled: replaced by <new subtask link>`.
Closing out a rejected or replaced `(fix the source)` subtask includes
completing its fix-source task. A line 1 that names a person or holds an ID,
email or phone number is closed out the same way, and the analyst proposes a
corrected subtask for the owner to approve again.

The validate issue closes with the results PR, once every question is recorded,
nothing is left with the analyst and no sheet is left uncovered. Every fix has
its issue or task.

## What it costs

The validator spends money only on BigQuery queries, and every query runs under
2 caps:

- `--max-usd` caps 1 command, and each step of `validate` on its own.
- `--max-usd-per-day` caps every run on your machine for the day, in Coordinated
  Universal Time (UTC).

The defaults are set in `scripts/cube_validation/cli.py`. Each command applies
the caps in 1 of 2 ways:

- `compare`, `explain`, and `sort` (its explanations and its formula check)
  dry-run their queries first and print a total, as `validate` does for its
  compare and its sort, such as `Compare: 12 queries, $0.40 (dry run)`. They
  refuse to run when the total is over a cap.
- `rebuild-sheet` and the `sort` trace price as they go. BigQuery refuses any
  query that would bill more than what is left under the caps. The trace prices
  its first level, then each deeper query before it runs. A cap or
  `--trace-max-minutes` stops only that trace bucket, which keeps what it found.
  The trace runs only with `sort --trace`. On a real dashboard it can take most
  of an hour, and explanations close items without it.

Some work costs nothing:

- Work that already ran is reused, not paid for again. `sort` keeps finished
  explanations in `sort-progress.json`, a formula check that ran is kept while
  its result stands and reused by a `sort` on the same Cube, and a plain
  `compare` runs only the comparisons that are new or changed.
- `find-field`, `read-sheet`, `decide`, `reapply`, `ask-owner`,
  `record-answers`, and `describe` run no BigQuery query.

When you explain a cluster with Claude, stop and ask for context after 2 failed
guesses or about $0.50 spent on that cluster.

## What stays private

A validation works with student-level rows, so the validator keeps them off
every shared surface.

- Row-level output stays local: the terminal, `sort.json`, and your local cache.
  Unmatched rows wait in a BigQuery dataset that only the Data Team can read,
  and each table there expires.
- Every count of students or rows the validator writes for posting or committing
  shows a count under 10 as `<10`: the owner review comment, the questions file,
  the "Still with the analyst" file, and the masked evidence in `sort.json`. A
  total that would give away a hidden count reads `10+`. Small counts can single
  out a student, so the owner's questions show every count as a bound, even a
  large one. An earlier review's "Still with the analyst" file may have listed
  the same groups with the small ones withheld, and an exact count, less the
  counts that file posted, would give the withheld ones away. The one exact
  count `decide` commits is how many dashboard cells a formula decision covers,
  which names no one.
- A sheet filter on a field outside the reviewed reference columns prints
  "chosen values hidden". The validator never prints or saves those values,
  because a filter's chosen values can name a student or a small group.
- Explanations hold SQL only. `explain` refuses a query that compares a literal
  value with a column that names or reaches a person, and an ID-like number or
  email in the query's text.
- Decision reasons are free text, and the validator does not mask them. `decide`
  and `record-answers` refuse only an email or an ID-like number in one. In a
  reason, quote the masked evidence from `sort.json`, never a count from the
  terminal. Neither command can detect a name, so read every reason and
  definition before it is written. The review comment promises that student and
  staff identifiers are hidden, and that promise holds only if no reason names a
  person.
- Example students the owner asks to see come from the owner's own BigQuery
  access and stay in the owner's chat. Nothing posted carries a student's name,
  number, or row.

## Where to go next

- The analyst's runbook, with every flag and edge case:
  [`.claude/skills/cube-validation/SKILL.md`](https://github.com/TEAMSchools/teamster/blob/main/.claude/skills/cube-validation/SKILL.md)
- The owner's runbook:
  [`.claude/skills/cube-validation-answers/SKILL.md`](https://github.com/TEAMSchools/teamster/blob/main/.claude/skills/cube-validation-answers/SKILL.md)
- The validator's code:
  [`scripts/cube_validation/`](https://github.com/TEAMSchools/teamster/tree/main/scripts/cube_validation)
- Building and testing Cube models: the [Cube](cube.md) guide
