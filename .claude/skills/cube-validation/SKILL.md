---
name: cube-validation
description:
  'Use when asked to validate Cube, check whether Cube matches the dashboard,
  sort (triage) a validation run, pick up the answers on an owner review issue
  ("pick up the answers on #N"), or when working in `src/cube/validation/` or
  `scripts/cube_validation/`.'
---

# cube-validation

The validator compares a Cube view's measures with the dashboards that show
them: rebuild the sheet in SQL, compare it with Cube, explain each difference,
ask the owner. A dashboard has one validation file in `src/cube/validation/` per
Cube view it reads (naming below); the code is `scripts/cube_validation/`. Cube
loads only `src/cube/model/`, so these files never reach the semantic layer.

**Naming.** A validation file is named for its dashboard's gap-catalog slug
(`ddi_suite`, `lit_dashboard`, `college_admission_readiness_assessment_tracker`,
`state_testing_analysis_tool`). A dashboard that reads one Cube view has one
file, `<dashboard>.yml`. A dashboard that reads several has one file per view,
`<dashboard>__<view short name>.yml`, the short name being the view name less a
prefix like `student_assessment_` and the `_view` suffix:
`lit_dashboard__scores`, `lit_dashboard__expectations`, `lit_dashboard__goals`;
`state_testing_analysis_tool__scores`,
`state_testing_analysis_tool__comparisons`. The file's name is its key. The key
names everything the validator keeps for the file: the run cache
`~/.cache/cube-validation/<key>/`, `explanations/<key>/` and the review files.
The file's `view:` says only which Cube view to query, so 2 dashboards can
validate against 1 view. A file named for its view still loads. Review files are
`reviews/<key>.json` for a single file; for 2 or more files of 1 dashboard (keys
sharing the text before `__`), `reviews/<dashboard>.json`; for files of
different dashboards, the domain slug. The "Still with the analyst" file follows
the review's name. Text the owner reads still names the Cube view.

## Rules

- Time travel reaches back 7 days. A moment older than that is refused: pick a
  newer fact build.
- Dashboard rows are rebuilt as of the fact build's start; Cube's answer is as
  of its end. A difference a dimension rebuild explains is named in the result,
  not a finding.
- The tool never posts anything: not to Slack, not to GitHub, not to Asana.
  Claude posts, and only what the analyst approved.
- Row-level output stays local. Never paste rows into an issue, a comment or a
  commit. The terminal and local files (`sort.json`, the cache) show exact
  counts. Text bound for GitHub or a commit (the owner review issue, decision
  YAML, the result you post) shows row, cell and student counts under 10 as
  `<10`, and hides any count that would give one away: a total beside a hidden
  part reads `10+` (`<10` under 10), never exact. Mask a terminal count the same
  way before posting it.
- Nothing committed names a person or holds an email. Pass `--email` (a
  network-grant address) or set `CUBE_VALIDATION_EMAIL`.
- **Check every decision reason for a student's or staff member's name before
  `decide` or `record-answers` writes it.** Both refuse an email or an ID-like
  number; neither can detect a name.
- A sorted item's `stub` holds the group's real values. It may reach the
  analyst's chat, never GitHub.
- Validation-file changes, explanation files under
  `src/cube/validation/explanations/` included, go in their own commits, apart
  from tool changes, with each file staged by name.
- Tableau writes go only to the `TEMP-CB` project.

## Running a command

Tableau and `CUBE_API_SECRET` come only from the pytest secrets fixture, and
only the MAIN checkout's devcontainer template holds the Cube secret. So
`find-field`, `rebuild-sheet`, `compare`, `sort`, `explain` and `members` go
through a throwaway `tests/test_zz_cube_validation_<dashboard>.py` in
`/workspaces/teamster`, never a worktree copy. Name it for the dashboard:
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

       assert cli.main(["rebuild-sheet", "<worktree>/src/cube/validation/<dashboard>.yml",
                        "--comparison", "<id>"]) == 0
   ```

2. Run it from `/workspaces/teamster`, where the secrets load, with the
   validator worktree's environment, so the branch's sqlglot is used:
   `uv run --project <worktree> pytest tests/test_zz_cube_validation_<dashboard>.py -s --tb=short`.
   Then delete the file.

**Without Cube Cloud**, add `--local-main` to `members`, `compare`, `sort`,
`explain` or `find-field` (not `rebuild-sheet`, which never talks to Cube). It
fetches origin main, refuses unless the main checkout's
`src/cube/package-lock.json` matches main's and its `node_modules` was installed
from it (the fix is `npm ci` there, the user's call), exports `origin/main`'s
`src/cube` into a new folder in the validator cache, execs that checkout's own
`node_modules/.bin/cubejs-server` (never `npx`) on a free port with login checks
on and no inherited `CUBEJS_*` setting, and stops it and deletes the folder when
the command ends or is sent SIGTERM or SIGHUP. Use `--local-main` on `sort` too:
a `sort` of a `--local-main` run against any other Cube refuses and writes
nothing. After `main`'s `src/cube` changes, `compare --local-main` records the
new tree even with nothing to compare. Leave `CUBE_REST_URL` out of the runner;
`CUBE_API_SECRET` is not needed. BigQuery auth is the machine's Application
Default Credentials. The runner still goes through the pytest secrets fixture,
for Tableau. Spend is priced and capped as usual; rollups are never built, so a
query Cube would answer from a pre-aggregation is refused. Never kill another
session's Cube server: yours has its own port. It does not check that Cube Cloud
deployed the commit (a follow-up to #6701).

`ask-owner`, `decide`, `reapply`, `record-answers`, `read-sheet` and `describe`
need no credentials: run them from the checkout that holds the validation files
with `uv run python -m scripts.cube_validation <command> ...`. Exit 0 is done, 1
is a refusal (stderr says why), 2 is a usage error, an old command or flag name
included (it prints the new one). A refusal is an answer: fix its cause, do not
retry around it.

Every command that reads a run reads the latest run of one fact: with
`--fact-dataset zz_<user>_kipptaf_marts` (on `rebuild-sheet`, `compare`, `sort`
and `explain`) that dbt dev build's, otherwise the validation file's `fact:`
(production). A dev build's results are kept apart from production's, so give
every command of one check the same flag. `decide`, `reapply`, `ask-owner` and
`record-answers` take no `--fact-dataset`, so they read production's. A command
refuses when the view's only run read another fact. `--fact-dataset` moves every
`also_facts` table too: when the dev build holds only the main fact and Cube
also reads a production fact, add `--keep-also-fact <table>` (repeatable, on
every command of the check) for each `also_facts` table read in production.

## Runbook

1. List the measures. Ask the analyst which measures and which view; a file
   needs `time_dimension` whenever it has `rows`.
2. `find-field <file> --measure <name>` ranks workbook fields: calculated fields
   and aggregated raw fields (`SUM(<column>)`). Pass
   `--caption "<name the dashboard shows>"` to rank that field first, and
   `--all` (or `--limit N`) to see past the top 5. It downloads every Tableau
   exposure's workbook; when the analyst knows the dashboard, pass
   `--exposure <name>` (its exposure name in
   `src/dbt/kipptaf/models/exposures/tableau.yml`; repeat it for several) to
   read only those. A formula that uses a code group prints its codes. Each
   listed sheet's shape follows: shelves, long or wide export, displayed
   decimals, and filters. A filter on any field outside the reference columns
   prints "chosen values hidden": decide with the analyst whether the sheet
   query needs it, and never look up or copy its values. A filter on a code
   group (a bin over a code column) is listed the same way; the sheet query
   applies it, or `shelves: {clear_filters: [...]}` clears it. Show the analyst
   the candidates. A name-alike field can mean something else, so no comparison
   is written until the analyst confirms it. With the workbook already on disk,
   `--twb <path>` reads it instead of downloading and signs in to no Tableau
   (Cube still compiles the measure); `rebuild-sheet` always exports.
   `rebuild-sheet <file> --comparison <id> --headers` prints each cut's export
   headers (and a long export's field names) without querying, to find
   `sheet_field` before the first rebuild.

   Then `read-sheet <file> --twb <path> --sheet <sheet>` reads the chosen sheet
   offline (it needs `members.json` from `members`, and prints no parameter
   value and a filter's values only for a field on the allowlist): each shelf
   field and its Cube member, table calcs and what they run along, every
   filter's kind (context, code group, relative date, parameter-driven) and
   whether other sheets share it through `filter-group`, the parameters the
   sheet reads, and whether `sheet_field` is on the sheet. It refuses a text
   measure (compare the numeric measure it is built from). Its header reads
   `published: not checked`: only Tableau Server's views list says which sheets
   are published, and `read-sheet` never signs in (step 3, `unpublished`). A
   sheet filter that keeps non-null values only is marked: it needs a
   `dashboard_filters` entry with `operator: set` on its column, or, for a
   workbook calc, on any datasource column the calc reads. Use it instead of
   reading the workbook XML by hand. Without `--sheet` it checks every
   comparison's sheet, and names a comparison whose cells cannot be covered
   ("Cells cannot be covered: <why>", step 6). `--twb` is required, since
   `read-sheet` never signs in to Tableau: download the workbook once through
   the runner, with this in place of its `cli.main` call, and reuse that file.
   The workbook luid is `config.meta.dagster.asset.metadata.id` on the
   dashboard's exposure in `src/dbt/kipptaf/models/exposures/tableau.yml`:

   ```python
   import pathlib

   with cli.tableau_session() as tbl:
       twb = tbl.download_twb("<workbook luid>")
   pathlib.Path("<scratchpad>/<name>.twb").write_text(twb, encoding="utf-8")
   ```

3. Write the comparison into the validation file with `confirmed: true` and
   `rebuild_check: null`. Required: `workbook`, `sheet`, `dashboard_view`,
   `sheet_query` (or `sheet_query_sql`, never both), `decimals`, `dims`,
   `filters`, `defaults`, `cuts`, `rows` grain and values. Use the exact keys in
   `config.py`. Give every comparison `rows`: without it, or when a cell dim is
   part of the row grain rather than a column the row groups split by, its
   differing cells cannot be covered and stay open. Optional keys:
   - `unpublished: true`: compare a sheet the server does not publish. A sheet
     is published when it is one of the workbook's views on Tableau Server, or a
     zone on a dashboard (or a story) that is one; a visible window in the
     `.twb` does not count, since the publish dialog's choice is not saved in
     it. Without the key, `rebuild-sheet` refuses an unpublished sheet and
     `compare` skips it
     (`... not on a published dashboard; set unpublished: true to compare it anyway`).
     `find-field` marks one too; with `--twb` it says published is not checked.
   - `sheet_field`: the field to compare, by its exported caption. In a long
     export (`Measure Names` / `Measure Values` columns) it is a `Measure Names`
     value; otherwise a column header. Required when the export has more than
     one value column.
   - `split_rows: sum`: adds export rows that share every mapped dim, for a
     sheet split by a field Cube lacks. Use it only for a field that adds up (a
     sum or a count), never an average or a rate.
   - `dashboard_filters`: a sheet filter Cube has no member for, applied to the
     dashboard side only (`{dashboard: <status column>, values: [<value>]}`).
     The result names it, since rows it drops read as Cube-only. Use it instead
     of writing the filter into `sheet_query_sql`.
   - `rows.dashboard_scope`: the dashboard's half of a `scope`, for the row
     reconcile only (`[{dashboard: <status column>, values: [<value>]}]` beside
     a `scope` on the Cube member it matches). Without it, every row of the
     other status reads dashboard-only. Not a `dashboard_filters` entry: that
     one filters the sheet query too, which loses every cell with no rows in
     scope while the sheet still shows it blank.
   - `rows.reduce: {rule: latest, by: <date column>}`: for a dashboard that
     stores one row per key per day where Cube stores one per period. Before the
     reconcile it keeps, within each cut, each grain key's row with the latest
     value of `by`; the key is the `rows` grain. Rows tied on the latest value
     all stay and show as duplicates. With `dashboard_filters`, a row every
     filter keeps outranks one a filter drops, then the latest `by` wins.
   - `scope`, `dashboard_filters` and `rows.dashboard_scope` take `equals` (the
     default), `not_equals`, `gt`, `gte`, `lt` and `lte` (exactly 1 number), or
     `set` (not null). A dashboard filter compares a date to the coming Sunday
     (Tableau's `TODAY() + 8 - weekday`) with
     `days_from_week_end: <days after it>` and a compare operator in place of
     `values`; it runs at the run's moment (see _Gotchas_ for the
     Saturday-evening window).
   - `parameters: {<caption>: <member>}`: a field the sheet shows only behind a
     parameter value (one of several measures a parameter picks between). The
     `TEMP-CB` copy carries that value, so the REST export shows the field. Put
     the parameter here, never in `cuts`: a cut takes only `filters:` captions.
   - `shelves: {drop: [<caption>], add: {rows: [<caption>]}}`: the sheet's rows
     or columns hold a field Cube cannot map (a combined calc, a week, an id).
     The `TEMP-CB` copy drops it and adds mapped fields (each under `dims`), and
     Tableau recomputes the measure, so an average stays right where
     `split_rows` cannot. The rebuild check then covers the reshaped grain, not
     the sheet's own; tell the analyst, and the result says so. A dropped
     field's sorts, formats and any table calc along it leave the copy (that
     calc's column leaves the export); its filters stay.
     `rebuild-sheet --headers` names the removed table calcs and the kept ones
     that now recompute along the new rows or columns; a compared field among
     them needs the analyst's call. `clear_filters: [<caption>]` resets that
     sheet's filter on each caption to every member (the analyst's call to
     validate past it, such as every member instead of one).
   - `asana_dashboard: <gid>` (top level, not per comparison): the dashboard's
     task in "Data Marts + Semantic Layer" (16 digits). The verdict file carries
     it, and `asana_sync.py` tags rows `validated` only from files that have it.
   - `definitions: {dashboard: ..., cube: ...}`: what each side counts, in a
     sentence or a code list. The owner review issue shows both for a comparison
     with a domain-owner question, a formula difference included. It goes to
     GitHub: never name a person.
   - `why_off: {reason: ..., task: ...}`: beside `confirmed: false`, why the
     comparison is off. No `task` means off on purpose; a `task` (`#<issue>` or
     an `https://` link) means it waits on that fix. Its decisions are kept, not
     re-confirmed. The reason goes to GitHub through the review issue's "Notes",
     so it must never name a person. When a comparison goes off because
     something must be fixed first, draft the issue (`Refs #<validate>`) for the
     analyst to approve; its number goes in `why_off.task`, and its body says
     which comparison to turn back on when it closes. The tool files nothing.

   Comparisons that repeat a block (one sheet, several fields) take it from a
   YAML anchor under a top-level `shared:` key: `<<: *roster`, then the keys
   that differ. A merge-key item may open with `<<:`; the writers find its
   `id:`.

4. Run `read-sheet <file> --twb <path>` again and settle its "Before
   rebuild-sheet" list with the analyst; rebuild only when it reads "nothing
   blocks" or each item left is a decision the analyst made. `rebuild-sheet`
   refuses a text measure the same way, and a sheet the server does not publish
   (step 3); a Tableau error on the views list refuses that comparison alone. It
   skips blank cells, `*` total rows and dual-axis repeats; it prints how many
   total rows and blank cells it skipped, but not how many repeats. If a sheet
   keeps non-null values only and its rebuild check was written before the
   `dashboard_filters` entry existed, run `rebuild-sheet` again.
   `rebuild-sheet <file> --comparison <id>` exports the sheet from a `TEMP-CB`
   copy and writes `rebuild_check` (with `matched_at` and
   `sheet_query_fingerprint`) when the sheet query reproduces every cell at
   `decimals`. Repeat `--comparison` to rebuild several at once: comparisons on
   one sheet share one export, and one refusal does not stop the rest. A failed
   match (cells differ) means the sheet query or the mapping is wrong: check the
   sheet query, then the dims, cuts, filters, `sheet_field` and `split_rows`;
   never loosen `decimals`. It prints a count per reason and 5 samples; the full
   list is in the local cache. A "7 days of warehouse history" refusal is not a
   failed match: rebuild after the next refresh. The rebuild check records the
   cuts its export covered, and the sheet's cuts and filters with no Cube member
   (by caption; filter values are never read).

   The Tableau token is shared with Dagster's scheduled Tableau refreshes (and
   any Tableau MCP call), and Tableau keeps 1 session per token: any other
   sign-in ends the validator's, as a 401 mid-run. Each call then signs in again
   once and is retried; a second 401 in a row, or a fourth new sign-in in one
   session, stops `rebuild-sheet`. Each comparison it finished is already
   written, and the refusal prints the `rebuild-sheet ... --comparison` command
   for the rest: run that, not the whole list. A token used by the validator
   alone removes the clash; issuing one is the analyst's call.

5. `compare <file>` (add `--moment <ISO time>` for a build within the last 7
   days). Before any query that bills it checks every confirmed comparison:
   - It skips a comparison that is off, saying why (`off on purpose`,
     `waiting on <task>`, or `no reason recorded`; step 3's `why_off:`). It
     skips a comparison with a problem, printing `Skipping <id>: <why>.`, and
     compares the rest: a missing `dashboard_view` or `decimals`, no rebuild
     check, a sheet query changed since its rebuild check, a member Cube's model
     lacks, a workbook changed since its rebuild check or one Tableau errs on,
     SQL that cannot be built today or at the run's moment, a sheet the server's
     views do not publish (asked every run; the check's recorded `published`
     does not decide) without `unpublished: true`, a pre-aggregation refusal
     (Cube answered from a pre-aggregation: add a Cube-only `scope` on a
     never-null member the rollup does not carry, such as the fact's primary
     key, with `operator: set`), or a dry run that fails. A republished workbook
     whose sheet formulas and filters and datasource connection and filters are
     unchanged is kept, and said so. After the price, it also skips a comparison
     whose Cube SQL reads an `also_facts` table, or whose 2 sides' rows read a
     table, that changed during the build; one that reads a table whose change
     scan fails; one whose query fails in BigQuery (its spend stays counted);
     and one whose dims put 2 rows in the same cell (fix the dims so each cell
     is one row; the terminal names the cell, the skip reason does not). A
     BigQuery reason names the job id and reason code, never BigQuery's message:
     look the job up for the message. A failed dry run has no job (`job ?`): run
     that dry run again by hand to see the message. `queryTooLarge` means the
     SQL passes BigQuery's 1024K-character limit even with each view read once
     from a `WITH` clause, which the rewrite switches to once the inlined SQL
     passes half that limit; a `resourcesExceeded` there usually means
     BigQuery's planner calls the query too complex. Both skip reasons say
     comparing again will not help: read the model fewer times in one query. The
     switch changes the expanded SQL, so a comparison near the threshold can see
     its `group` or comparison decisions go to re-confirm after an unrelated
     upstream view edit; cause decisions, and formula decisions that record
     `kinds`, are not tied to the SQL. A skipped comparison keeps its previous
     result. Fix what each reason names (most say to run `rebuild-sheet` again).
     Of BigQuery errors in a comparison's own dry run or queries, only a cap
     stops the run; `compare` refuses when every comparison is skipped.
   - It names each comparison it will compare and why: `never compared`,
     `its entry or rebuild check changed`, `Cube's SQL changed` or
     `the dashboard SQL changed` (the sheet query or the dbt views it reads). A
     plain `compare` compares only those; `--comparison <id>` (repeatable)
     compares the ones named, and `--all` every one. Changed data alone does not
     make a result stale: to re-validate after a data change, run
     `compare --all`. A dbt table model is read as data, so a plain `compare`
     cannot see a change to its SQL either: after one, run `compare --all`
     (#6158 tracks catching it in CI). With nothing stale, a plain `compare`
     prints "Every comparison's latest result is current" and compares nothing;
     that is not a failure.
   - It dry-runs every query and fingerprint scan it will send and prints one
     total, `Compare: N queries, $X (dry run)`, plus the save script's reads of
     its temp table, which the dry run cannot price and BigQuery caps per query.
     It refuses past `--max-usd` or what is left of the daily cap,
     `--max-usd-per-day` (UTC day, shared by every run on this machine). View
     versions found in BigQuery's job history are cached in the local cache, so
     a repeat run does not pay to look them up again.

   As each comparison finishes it prints a progress line,
   `[HH:MM:SS UTC +<elapsed>] compare <id>: $<spent> spent`, and keeps the
   result as that comparison's latest. Then it prints "<id>: totals not matched"
   for a comparison whose rebuild check skipped the export's total rows or
   records no count, and "Comparison <id>: its cells cannot be covered (<why>)"
   for one without `rows` or whose dims sit in the row grain. A skipped
   comparison keeps its totals line, since the result it keeps leaves the same
   total rows unchecked, but gets no cells line. A measure's "validated" covers
   its cells only; `ask-owner` lists the unchecked total rows under "Notes". A
   validation is each comparison's latest result, each at its own moment;
   `run.json` is composed from them. To add a comparison, `rebuild-sheet` it,
   then `compare --comparison <id>`: the others keep their results. Decisions
   are re-applied offline, with no new `compare`. To check a mart change before
   it merges, pass `--fact-dataset zz_<user>_kipptaf_marts` (see _Running a
   command_).

   `compare` saves each comparison's unmatched rows to a table in
   `teamster-332318.cube_validation_scratch` (Data Team only; each table expires
   on its own) for `explain` and `sort` to classify; the rows never reach the
   cache. Each table is named `<key>__<stamp>__<comparison>` and labeled
   `validation_file`. It checkpoints each comparison in the run folder as it
   finishes, so a stopped `compare` loses at most the comparison in progress.
   Started again, it resumes on its own when the last checkpoint is under 24
   hours old ("Resuming the unfinished run of ..."); from 24 hours to 7 days it
   refuses until you pass `--resume` (finish at the old moment) or `--restart`
   (start fresh); past 7 days only `--restart` works. A plain
   `compare --comparison <id>` also resumes an unfinished run folder, at its old
   moment. `--moment` resumes that moment's unfinished run whatever its age. A
   comparison whose entry or SQL changed since its checkpoint is compared again.
   `cost_usd` adds every process's spend.

6. `sort <file>` reads the latest run and writes `sort.json` beside its
   `run.json`. It first names each confirmed comparison that was never compared,
   is stale, or that the run skipped (`not compared: <why>`), as
   `<view>: comparison <id> <why>; compare it, then sort.` Such a comparison
   waits: `ask-owner` lists it under "Still with the analyst" until it is
   compared. Then `sort` puts every open item (row groups, cell sets, formula
   differences, missing cuts and filters) into one pile (a formula difference
   can sit under row causes, so the check below runs on matched rows):
   `map_filters`, `filters_nothing`, `cause`, then `investigate`, each with its
   label and its evidence. It lists 25 items per pile; `sort.json` holds them
   all. Run `sort` after every `compare`: `explain`, `decide` and `ask-owner`
   read only the sort beside the latest run and refuse one of another moment,
   one missing any of the run's open items, or one whose explanation changed
   since. Items in `investigate` do not block the rest: `decide` writes the
   others, and `ask-owner` asks what is ready.

   `sort`, `decide`, `record-answers` and `reapply` write the file's verdicts to
   `src/cube/validation/verdicts/<key>.json`, beside the validation file: commit
   it with the decisions. It holds member names, roles, comparison ids, decision
   call names and fixed reason codes only. It is written only from a production
   run: the run's fact and `also_facts` equal the file's own, the file's fact is
   in the production marts dataset, and the run was against production Cube or a
   `--local-main` run whose recorded `cube_source.tree` equals `origin/main`'s
   (the fingerprint of the `src/cube` files the server may read; a fetch runs at
   write time; otherwise the reason is printed and verdicts stay as they are).
   The `sort` must have run on the same Cube as the compare (`sorted_on` in
   `sort.json`; a `--local-main` sort of main's current tree also serves a
   production run), or every writer leaves the verdicts as they are and names
   the Cube. A dev build (`--fact-dataset`, `--keep-also-fact`) or a
   hand-started local Cube (one not started by `--local-main`) neither writes it
   nor marks it stale. A run saved before verdict files existed does not record
   `also_facts`, so a file whose last run predates them needs a fresh production
   `compare` and `sort` before its verdicts can be written. A production
   `compare` marks the file stale, a later write clears that, and a refused
   write marks it stale; a stale file fails all its members, and the refusal on
   stderr says so. A comparison passes when every difference is settled by
   `deliberate` or `fix_dashboard`; it fails on an unsettled difference,
   `fix_cube`, `fix_source`, an unanswered `domain_owner`, or a cell the formula
   check could not compare, except a cell where no rows both sides hold (it
   passes once its row groups are settled). The rewrite differs, a join fans out
   and rows bypass `rows` need a code or config change; every other reason
   clears on `compare` or `sort` again, or on a higher `--max-usd` when a cost
   cap stopped it. A comparison's measure(s) and its `rows.values` columns take
   its outcome: a member fails if any comparison covering it fails, and passes
   when every one passes. Dimensions and filters pass only through a passing
   comparison and otherwise have no verdict, never a fail. A member in both
   roles fails if its measure role fails. The Asana sync reads the file from
   `origin/main`, so a verdict counts once it merges.

   Nothing goes to the owner as a question without a cause explained row by row.
   A row group reaches `cause` only through a stored explanation (below),
   including one whose values differ on rows both sides hold
   (`--bucket value_differs`) and one whose rows both sides hold in different
   cells or cuts (`--bucket dims_differ`: the group's columns are Cube's cell,
   its `d:` columns the dashboard's). A missing cut or filter reaches it from
   the workbook (`sheet filter <caption>` or `sheet cut`), and rows a
   `dashboard_filters` entry drops ("dashboard filtered") from the run's own
   reconcile, as the cause `sheet filter <caption>`. A member description, a
   cell pattern or a trace count is a lead, never a cause.

   Differing cells close by coverage. A cell is covered when every row group
   with a row in it, under its cut, is in `cause` or decided; a covered cell
   needs no decision of its own, and a comparison's cell set closes once every
   cell in it is covered by decided groups. A cell with a group that is neither
   stays open. A cell whose rows all matched on both sides is a formula
   difference: the 2 sides compute the number differently. Each comparison's
   formula cells form one item, `<id>:formula`, which reaches `cause` on the
   run's own evidence ("N differing cells hold no unmatched row"), with no
   explanation file. Decide it with `formula: true`, usually `domain_owner`, and
   give the comparison `definitions:` so the owner sees both formulas. A
   comparison without `rows`, or whose cell dims sit in the row grain, cannot be
   placed: its cells stay open with that reason, and `read-sheet` and `compare`
   name it.

   The formula check recomputes each differing cell on rows both sides matched.
   A cell that still differs there joins the `<id>:formula` item, whose cause
   then reads "differing cells differ on matched rows", with one count line per
   origin. Its local evidence (the terminal and `sort.json` `evidence`) also
   lists every formula cell, each tagged `(no unmatched row)` or
   `(filed by the formula check)`; a cell tagged the first way reached the item
   without the check. The posted evidence holds the masked counts only, never a
   cell. The check is priced with the explanations: the same dry run prints
   `Formula check: N queries, $X (dry run).`, under `--max-usd` and the daily
   cap. A cell it cannot check reads `formulas not compared: <why>`: the cell
   closes by coverage as before, the owner sees the comparison under "Notes",
   and `sort` and `ask-owner` still run. A check that ran is kept and reused,
   unpriced, while its result stands, including one whose cells read
   `no rows both sides hold` or
   `the rewrite does not reproduce the run's cells`: it runs again (and is
   priced again) only after the comparison is compared again (a new result) or
   after a validator update that changes the check, so a cause in the data or
   the config clears on the next `compare`. If that re-run cannot run, the kept
   verdicts stand and `sort` prints
   `Formula check of <id>: kept the stored check; this run fell back: <why>`.
   Any other reason (a cap, a BigQuery or Cube error) is never kept: fix it and
   `sort` again. `explain`, `decide` and `ask-owner` refuse a sort written
   before the formula check existed, one whose posted evidence was masked by an
   older rule (it lacks the current `posted_version`), or an older validator's
   `triage.json` with no `sort.json` beside it; `sort` again.

   The trace leads, and runs only with `sort --trace`: on a real dashboard it
   takes most of an hour, and explanations close items without it, so trace only
   items no explanation has a lead for. It relaxes each step of the other side's
   SQL (WHERE and HAVING conjuncts, INNER JOINs, required LEFT JOINs, down 5 dbt
   models) and prints "lead: relaxing <step> brings back N of M rows" on each
   one-sided group; a row in the tables that no single step brings back reads
   "lead: no single step brings it back". A model whose SQL cannot run (a parse
   error, too long, `resourcesExceeded`, invalid) is skipped with its reason,
   "not traced: <model> skipped (<reason>)", and the trace goes on through the
   others. A bucket that stops, or ends with rows it could not attribute, prints
   its model chain: each model from the side's SQL down to where it stopped,
   with why. It prices level 0 first and each later query before it runs, under
   `--max-usd` and the daily cap; a cap, `--trace-max-minutes` (default 120) or
   a failed level-0 dry run stops only that bucket, keeping what it found. It
   reads `src/dbt/kipptaf/target/prod/manifest.json` (`--manifest` for another)
   and, when compiled SQL is missing, refuses with the `dbt compile` command to
   run from the repository root. At 5 models deep, a live `sort` can refuse
   until models 4 and 5 levels below the side's table have compiled SQL: run the
   printed command, in a checkout whose dbt code built the tables, once for
   every view you sort. A comparison whose SQL changed since the run, or cannot
   be built today, waits: `sort` names it (above) and leaves its row groups out
   of the trace; `compare` it, then sort again. `sort` prints a progress line
   after each explanation and each trace level. Counts are exact in the terminal
   and `sort.json`; `ask-owner` quotes the masked copy (`evidence_posted`).

   Explain causes with the analyst, in short turns, not alone:
   1. Show the analyst the clusters before any SQL: the summary's buckets
      (near-equal Cube-only and dashboard-only totals mean the grain fails to
      join, not lost rows), then the `investigate` groups counted by side and by
      each group-by column.
   2. Before any SQL, read each doc an item's `lead: read docs/models/...` line
      names (the docs that mention the comparison's dashboard model or Cube
      fact), and search open issues (`mcp__github__search_issues`). Member
      descriptions are not evidence: they have not explained a missing row. Then
      read the model SQL along the lineage, both sides.
   3. For each cluster, first split its rows by which pieces exist on the other
      side, one aggregate query: is the student there, is the event (an
      assessment, a day) or the other key there, is only a code different?
      Counts only. A whole key missing points straight at a cause.
   4. Then propose one hypothesis per cluster: its lead, the model predicate it
      names, and the one aggregate query that tests it. Run it once the analyst
      agrees. Queries return counts only; rows stay in BigQuery. Test each
      predicate of a `where` alone: one label can hide 2 causes.
   5. After 2 failed hypotheses on one cluster, or about $0.50 spent, stop and
      ask the analyst for context.
   6. Write the explanation: one query per comparison and bucket that reads
      `{unmatched}` and returns exactly `__row, cause`, one row per unmatched
      row. `{unmatched}` holds `__row`, `item_key`, `side`, the group-by
      columns, the grain under its Cube names, and `__rn` (past 1, a grain the
      other side holds twice). It also holds `__moved` and `__d_<col>`, NULL
      unless that column differs: read the dashboard's value of a column as
      `COALESCE(u.__d_x, u.x)`. A `CASE` in lineage order names each row's first
      failing predicate, copied literally from the model's SQL. The cause is ONE
      `CASE` whose every `THEN` is a quoted cause name (no `IF()`, nested `CASE`
      or column there) and which ends in `ELSE 'UNEXPLAINED'`, never in a cause:
      a later run's rows of a new cause must not be filed under an old one. A
      row the join misses must fall to `'UNEXPLAINED'` too: test the join first
      (or use `EXISTS`), and join a table at the row's grain, since a finer one
      repeats rows. Name each table as dbt compiles it, every part in its own
      backticks: `` `teamster-332318`.`kipptaf_marts`.`dim_schools` ``.
      `` `teamster-332318`.kipptaf_marts.dim_schools `` and
      `` `teamster-332318.kipptaf_marts.dim_schools` `` are refused, and
      `explain` warns of a table named with no project and dataset. Tables are
      read as of the run's moment: the build start, or the build end for a table
      only the Cube side reads, which is refused if it changed during the build.
      On that refusal, read the dbt model the table is built from instead: it is
      read at the build start, the data the build itself read. An explanation
      may open with its own `WITH`.

      ```sql
      SELECT u.__row,
        CASE
          WHEN r.record_id IS NULL THEN 'UNEXPLAINED'
          WHEN r.status = 'archived' THEN 'C1'
          WHEN r.status IS NULL AND r.source = 'import' THEN 'C2'
          ELSE 'UNEXPLAINED'
        END AS cause
      FROM {unmatched} AS u
      LEFT JOIN `teamster-332318`.`kipptaf_marts`.`dim_records` AS r
        ON r.record_id = u.record_id
      ```

   7. `explain <file> --comparison <id> --bucket <cube_only|dashboard_only|value_differs|dims_differ> --sql <draft.sql> --cause C1=dashboard:<plain words> ...`
      (through the runner) needs a `--cause` for every cause literal the query
      returns. The tool counts the rows itself, joining the explanation back to
      `{unmatched}`, and refuses a row the explanation drops or repeats, a cause
      that is not that one `CASE` of quoted names ending in
      `ELSE 'UNEXPLAINED'`, any column but `__row` and `cause`, a grain or ID
      column as the cause, a literal compared with a column that names or
      reaches a person (the student column, a `_name` or `_email`,
      `student_number`, `employee_number`, a phone number, or a student's or
      staff member's id, key, number or identifier; the id of a thing, such as
      an assessment or a school, and a band or module number are fine), and an
      ID-like number or email in a comment or string. These checks catch the
      common mistakes, not every one: read the explanation yourself. It is
      priced and capped like any query. It saves the explanation to
      `src/cube/validation/explanations/<key>/<comparison>__<bucket>.sql`, under
      lint opt-outs and its `-- cause <bucket> = <side>: <words>` block, and
      moves each item it fully explains (no `UNEXPLAINED`) to `cause`. The rest
      stay, with "explanation <file> leaves N rows unexplained". It then links
      the comparison's cells again and prints each cell left open, with why;
      those lines are unmasked: keep them out of GitHub. `--items <ids>` narrows
      the printout only. To edit a saved explanation, copy it to a draft, edit
      the draft and pass `--sql <draft>`; never edit the stored file (step 7
      says why). Run it without `--sql` only to re-run it unchanged. An
      explanation reads its comparison's unmatched rows from the table `compare`
      saved, so it never rebuilds both sides. A missing table, or one whose
      labels name another run or SQL, refuses and names the next step:
      `compare --comparison <id> --moment <m>` while the moment is within time
      travel, `compare --comparison <id>` at a new moment past it. Editing a
      comparison's entry after `compare` does the same: `compare` again, and
      only that comparison is compared again.

      Give each owner cause a count query the owner can run after time travel
      ends: a `-- reproduce <bucket>:` block in the explanation's header, the
      query as comment lines below it, ending at a blank line. It counts the
      cause's rows on today's tables with the cause's predicates (for example
      "Cube rows in AY2026 whose `status` is archived, by school"): aggregates
      and their GROUP BY columns only, no `{unmatched}` and no time travel.
      `explain` refuses one that names no cause of the explanation, returns a
      row, a grain or identifying column, or an ID-like literal, or fails its
      dry run, before the explanation runs. It is no part of the explanation's
      fingerprint, so adding one later re-opens nothing.

      ```sql
      -- cause C1 = dashboard: the dashboard drops archived records
      -- reproduce C1:
      --  SELECT r.school_abbreviation, COUNT(*) AS n_rows
      --  FROM `teamster-332318`.`kipptaf_marts`.`fct_records` AS r
      --  WHERE r.academic_year = 2026 AND r.status = 'archived'
      --  GROUP BY r.school_abbreviation
      ```

   8. Show the analyst the explanation file and the per-cause counts `explain`
      printed, and wait for an OK before the file is kept for commit. On a no,
      delete the file and run `sort` again.
   9. Explained means 2 things: `UNEXPLAINED` is 0 for the item, and each
      bucket's rule is a literal model predicate, not a paraphrase of a doc. For
      the rows a predicate drops, a second aggregate shows the value (the date,
      the flag, the missing key).

   Comparisons that differ only in `dims`, `measure` or what shapes their cells
   (same `dashboard_view` and same `rows` grain and values; `filters`,
   `defaults`, `cuts`, `scope`, `dashboard_filters` and `dashboard_columns` may
   differ) usually reconcile the same rows. Explain one of them: its explanation
   also runs on the others' groups of that bucket, in `explain` and in every
   `sort`, unless one has an explanation file of its own, which then wins, even
   when it fails. A comparison with no file of its own runs every sibling's file
   for that bucket, and a row group counts as explained when any one of them
   explains all its rows (a group whose rows 2 files split stays in
   `investigate`); `explain` prints "Also <comparison>: N of M items explained
   (<file>: n, ...)." with each file's count when several ran, after pricing
   them all with its own query under one cap check. Each comparison runs them on
   its own rows, never taking another comparison's result, so a dim whose join
   drops or repeats rows shows as a refusal there. A shared explanation that
   reads a column a sibling's `{unmatched}` lacks (a group-by column, say) is
   skipped there before anything is priced, with one line: "Explanation <file>
   skipped on <comparison>: it reads <column>, which <comparison>'s {unmatched}
   lacks." Delete a duplicate file to share. Work cause-first: explain a cause
   once, on the comparison that shows it most clearly, let it run on every
   comparison of that model, then work comparison by comparison on what is left.

   Every `sort` re-runs every stored explanation on the new run's rows first
   (`--no-explanations` skips them), then traces only what no explanation
   explains; an item with rows an explanation no longer explains returns to
   `investigate`. It dry-runs every explanation it will run and prints the total
   ("Explanations: N to run, $X (dry run)"); a total over `--max-usd` or the
   daily cap refuses before any runs. An explanation that cannot run (a failed
   check, its saved rows gone, BigQuery rejecting it) prints why and moves
   nothing; the rest still run. Each finished explanation's outcome is kept in
   `sort-progress.json` beside `run.json`, so a stopped `sort` started again
   reuses them ("reused from sort-progress.json"); an edited explanation or a
   changed set of open items runs it again. `--comparison <id>` (repeatable)
   runs, traces and prints only those comparisons; `sort.json` still holds every
   item. The explanation files are the durable record: commit them with the
   decisions, in the validation-file commit. They hold SQL only: no values, no
   names. A formatting-only edit to one re-opens nothing. After a full sort (no
   `--comparison`, no `--no-explanations`) on a current result, it also prints
   "No longer needed (no rows carry this cause)": a cause decision whose
   explanation ran and gave the cause no row, or whose comparison holds no row
   group, open or closed, in the bucket a readable explanation names the cause
   for. For a `fix_` call it names the task and says to delete the decision if
   the fix shipped; the tool deletes nothing. A sheet-filter cause, or one whose
   explanation could not run or stopped naming, is never listed. It also prints
   "Counts moved since the last sort", in the terminal and `sort.json` only,
   never posted, and only after a full sort: a narrowed sort keeps the last full
   sort's counts and prints none. "no rows, was N" prints only for a cause
   listed as no longer needed.
   - Investigate: no explained cause yet. It is never asked as a question:
     `ask-owner` counts it under "Still with the analyst" and lists it, with its
     masked count and the trace's lead, in the open items' file (step 8).
   - Map under `filters:`: a `same values: map it under filters:` verdict. Once
     the analyst approves the batch, map the field under the comparison's
     `filters:` instead of recording a decision, then run `rebuild-sheet` again
     on the comparisons it sits on, since the rebuild check records the missing
     field. `same field, different coding` is not a map: the codes differ, and
     the item stays where `sort` put it.
   - A sheet filter with no Cube mapping, in any pile, opens its evidence with a
     label. "Cube offers it as `<member>`, unmapped: check before mapping it
     under `filters:`": a name match is a lead, so confirm the member is the
     same field, then map it. "Workbook-only field: no datasource column behind
     it": default call `deliberate`. "Cube has no member: a gap": default call
     `fix_cube`. A `filters_nothing` item takes its label's default call,
     quoting the evidence; with a candidate member, check it and map it instead.
   - A `cause` item is one of these (step 7 lists the calls):
     - Deliberate: the explained step is intended on that side.
     - Known issue: an open GitHub issue names the step. The call is the one
       that issue fixes (`fix_source` for source data, `fix_cube` for the Cube
       model), with the issue as `task`.
     - Owner: a question only the owner can settle about the explained step,
       such as which side's rule is intended, or which of 2 formulas is right (a
       formula difference). It becomes a `domain_owner` decision with an empty
       `task`, and only these become questions in `ask-owner`.

   `not compared: identifier column` means values were not compared, for
   privacy; never compare them by hand. An explained row group is decided on its
   causes, not its school: every group a cause explains shares one decision.
   `CUBE_VALIDATION_CACHE` points every command at another cache, such as a copy
   of a run to rework.

7. The calls:
   - `deliberate`: the difference is intended. Say what the Cube member counts
     in its `description:`; reasoning stays in the decision.
   - `fix_dashboard`: the workbook or its view is wrong. Task: the domain's
     Asana dashboard-fix task.
   - `fix_cube`: the Cube model is wrong. Task: the domain's GitHub Cube-fix
     issue.
   - `fix_source`: the source data is wrong. Task: the GitHub issue for that
     data's owner. The tool does not read GitHub: when that issue closes,
     `compare --all` again.
   - `domain_owner`: the owner decides what is right. Task: the owner review
     issue from step 8, filled in after it is posted.

   An issue opened for a call (a `fix_source` issue, a new Cube-fix issue) says
   `Refs #<validate>`, the validate issue, never the owner review issue:
   cube-builder's _Sweep_ lists what refs the validate issue, so its task lands
   under the validate task.

   Draft a reason for every item, so the analyst edits rather than writes: a
   close quotes the item's `evidence_posted` in `sort.json` (masked), never the
   terminal's exact counts, since the reason is committed, or names the issue;
   an owner item names the explained step and the question it leaves, which the
   owner's session shows them. Show the analyst one batch, numbered across piles
   in the order above, owner items last; each line has the label, the evidence,
   the call and the drafted reason. On "approve all" or "approve all but 2 and
   6", the excluded items stay unrecorded until the analyst says where they go.
   Write the approved items, owner items included, to `approved.json` in the
   session scratchpad: a JSON list of
   `{"id", "call", "reason", "task", "item", "cause", "owner"}`, where `item` is
   the sorted item id, `id` a decision id not already in the file (a re-approval
   keeps the decision's own id; see Re-confirm below), `task` empty for
   `deliberate` and `domain_owner`, `cause` the cause's words, needed only on an
   item with several causes (give such an item one entry per cause, each with
   its own call), and `owner` `true` only when the call is the owner's, relayed
   by the analyst: `decide` then writes `answer: <the call>`, and re-approves in
   place the cause or formula decision the item already has, whatever its call;
   name a decided formula difference `<comparison>:formula` even when the sort
   no longer lists it. It refuses `owner` with `domain_owner`, on a missing cut
   or filter, and on a whole-comparison entry. Map items, items in `investigate`
   and cell sets are not in it. Then `decide <file> <approved.json>`: an
   explained row group (a stored explanation's, or a sheet filter's) becomes one
   `cause:` decision per cause that has none yet, never a `group:` decision; a
   cause already decided keeps its decision unless an entry says `owner`, so
   give every entry on one cause the same call. An item is decided once every
   one of its causes is; approving it again without `owner` changes nothing. A
   formula item becomes a `formula: true` decision (an entry without `owner` on
   one that holds refuses, naming it), which records `fingerprints.kinds`,
   `measure`, `sheet` and `definitions` (no values; no `definitions` key when
   the comparison has none); a cause decision records `fingerprints.explanation`
   only; other items take their key fields from the stub. Fingerprints come from
   the latest run and the explanation. Items still in `investigate` wait while
   the rest are written; `decide` refuses an approved entry whose item is itself
   in `investigate`, or one that would close such an item. It writes the whole
   batch or nothing, then re-applies every decision to the saved run offline, so
   `ask-owner` reads it with no new `compare`. After a hand edit to
   `decisions:`, `reapply <file>` does the same.

   When the analyst decides a whole comparison is not worth explaining (the
   owner calls the sheet old, or its remaining groups are known noise), approve
   `{"id", "comparison": "<comparison id>", "call": "deliberate", "reason"}` in
   place of an `item`. `decide` writes an `all_groups: true` decision with both
   SQL fingerprints. It closes every open row group of that comparison, those
   still in `investigate` too, while the fingerprints hold, and those new data
   adds later while the SQL is unchanged. It leaves every group a `group`
   decision names to that decision, stale or not: a stale one's groups stay open
   until it is re-confirmed. It closes no cells: a formula difference still
   files, and a cell set closes only by coverage as for any closed group. Use it
   only on the analyst's word, never to clear `investigate` faster: the
   comparison's unexplained groups leave "Still with the analyst". Only
   `deliberate` is taken; to ask for a fix or the owner's call, explain and
   decide the causes. A changed SQL sends it to re-confirm like a `group`
   decision: approve the same entry under the same id. One per comparison; a
   cause decision with another call on one of its groups refuses as with a
   `group` decision. Never hand-write one; the loader refuses one that is not
   `deliberate`, has no reason or lacks a fingerprint.

   Before `ask-owner`, give the file a top-level `tasks:` block,
   `{cube_fix: <the domain's Cube-fix issue>, dashboard_fix: <its Asana dashboard-fix task>}`:
   `record-answers` takes a `fix_cube` or `fix_dashboard` answer's task from it
   and refuses the comment without it.

   Edit a decision by hand only to change one. Its keys: `id` (unique),
   `comparison`, `group`, `call`, `reason`, `task` (required for every `fix_`
   call) and the `fingerprints` `{cube, dashboard}` from that comparison's run.
   `task` is an `https://` link or `#<issue>`; the loader refuses other text.
   `group` is a mapping: `column` is the Cube member name (such as
   `regions_region_name`), and `values` are compared as text, quoted exactly.
   YAML rewrites an unquoted `9.50`, `010` or `no`, so the loader refuses one. A
   decision covers its group only while both fingerprints hold; do not copy
   fingerprints from another run. A missing cut or filter takes
   `missing_cut: <caption>` or `missing_filter: <caption>` in place of `group`,
   with no `comparison` and no `fingerprints`: it covers the field across the
   view. A comparison's formula difference takes `formula: true` in place of
   `group`, with its `comparison` and `fingerprints`; in each run it covers that
   comparison's differing cells that hold no unmatched row, plus the cells the
   formula check filed. It holds while the difference is of a kind it covered
   (`all_rows_matched`: every row in the cell matched and the numbers differ;
   `not_all_rows_matched`: the cell holds unmatched rows and still differs on
   the matched ones), Cube's measure and the sheet's formula are unchanged, and
   the `definitions:` it recorded are unchanged. More or fewer cells of a
   covered kind re-open nothing. One written before `kinds` holds while both SQL
   fingerprints hold and the difference stays within the kinds it had. Read a
   formula decision's state only after a full `sort`, never after `compare`:
   `compare` rewrites the result and drops the formula check kept beside it, so
   until a `sort` without `--comparison`, or with its comparison, files the
   check's cells again, a decision covering them may read "no longer needed"; do
   not delete it on that reading. Never edit `kinds` or `matched_only` by hand.
   The loader refuses a `cells:` decision and every renamed key, naming what to
   write instead. Never hand-write a `group:` decision for an item `sort` holds
   in `investigate`: `decide` and `ask-owner` refuse while one closes such an
   item. An explained cause takes `cause: {side, label}` in place of `group`,
   `label` being the explanation's words with each ID-shaped number written
   `<n>`, and `fingerprints` adds `explanation`, the explanation's. It names no
   group: each `sort` re-runs the explanations and marks an item `decided` when
   every one of its causes has a decision that still holds, so a run never
   closes one. A cause decision holds while its explanation still gives its
   cause the same rows; changed SQL alone re-opens nothing. One whose cause's
   rows an explanation edit moved decides nothing until re-approved through
   `decide`, never by pasting new fingerprints. Re-confirm, for a cause or
   formula decision alike: approve the item again in `approved.json` and run
   `decide`, which rewrites the call, reason, task and fingerprints under the
   decision's own id (a formula item's decision is found by its comparison). A
   `domain_owner` re-approval takes the entry's new id (refused if the file has
   it), so the owner's session asks it. Nothing is deleted by hand. `answer:`
   (allowed on a cause or formula decision) says who made the call the decision
   holds now: a re-approval drops it and `task` unless the entry supplies them
   (`"owner": true` writes `answer`). When the owner's call still stands, mark
   the entry `"owner": true`, or the file stops saying the owner made it and a
   `domain_owner` call is asked again. A decision on an off comparison is kept
   and listed under "Comparisons off", not to re-confirm. The result's "To
   re-confirm" line gives the reason and, when there is one, the owner's answer
   it holds; a cause decision whose explanation moved is not listed there: its
   note opens its item's evidence in `sort`, with the owner's answer when there
   is one. An edit passed to `explain` as `--sql <draft>` keeps the decisions on
   each cause whose rows it left alone: `explain` runs the stored and the draft
   version on the same rows and writes
   `-- unchanged <bucket> since <fingerprint>` under the cause block for each
   such cause. Never write or edit those lines, or the `-- saved` line, by hand.
   Never edit the stored file itself: `explain` refuses a stored file that
   differs from its `-- saved` line, since the version its decisions were made
   on is gone. When the rows check cannot run (it says why), `explain` refuses
   and saves nothing. Deleting the stored file saves the draft without the
   check, and re-opens every decision on it: the analyst approves them again
   through `decide`. `decide` writes these; do not hand-write one. A cause
   decision and a `group` decision on one group with different calls refuse, in
   `decide`, `reapply` and `ask-owner`, even after the `group` decision closed
   the group. That check reads the closed groups the latest `sort` classified,
   so run `sort` after `explain` saves a new explanation and before the next
   `decide`.

8. `ask-owner <files> --domain <domain>` prints the owner review issue's body:
   the numbered questions ready for the owner, each with the owner's hand
   checks, and a link to the questions JSON the owner's session reads. Items
   still in `investigate`, and explained items with no decision yet ("explained,
   not decided"), are counted under "Still with the analyst", one line per
   comparison and bucket (the items listed, those left out, and row and cell
   totals, exact only when every part is posted exact, else `10+`, or `<10`
   under 10), and comparisons never compared, stale or skipped are listed there,
   except one a comparison decision still decides and whose entry has not
   changed since the run. What the run did not check (formulas not compared,
   total rows the rebuild check skipped) goes under "Notes", which reads
   "nothing left to explain" when nothing else is open. The items one by one,
   with the trace's lead (its scope, and its counts only beside an exact count),
   go to `reviews/<key>-still-with-analyst.md` beside the JSON, which the
   section links; it is posted, so it is masked, and an item under 10 rows or
   cells is not listed. The file and the section give the number left out only
   when it is 10 or more, else "fewer than 10", and never a total of all items,
   so no count in one and the other pins a masked number. The owner can say if
   one looks familiar. They are not questions, and `record-answers` never reads
   them. A decision waiting to be re-confirmed is no question either:
   `ask-owner` names those decisions on stderr, with their count and ids, and
   points to `To re-confirm` in the view's result; re-decide each as step 7
   says, then render again. Each comparison's moment shows in the issue; a
   question's moment is the earliest of its comparisons'. It runs twice. The
   first run writes the JSON to `reviews/<key>.json` beside the validation file
   (`reviews/<dashboard>.json` for 2 or more files of 1 dashboard,
   `reviews/<domain>.json` across dashboards), and the open items' file beside
   it (rewritten to "Nothing is with the analyst." when an earlier one exists
   and nothing is open), and stops: commit both as a validation-file change and
   push. The next run links them at that commit and prints the body; it stops
   again whenever either changed or is not pushed as it stands. Both are masked
   like the body: read them before committing, as git keeps them. A hand check
   leaves out pinned SQL over 20,000 characters a side, giving its lengths. A
   cause question's example cell needs 10+ of the cause's own students in that
   cell and cut, as the explanations counted them: each explanation's counting
   query also counts distinct students per cause, cell and cut, and `sort` and
   `explain` keep the counts in `sort.json` (`cause_students`). A formula
   question's example is a formula cell. Each unanswered `domain_owner` cause is
   one question, across the comparisons it is explained on, with its words, per
   comparison the count of groups it decides and of the rows its explanation
   attributes to it, and the model-doc leads; the owner's answer records onto
   every decision it lists. Every count a question posts, in the issue and in
   the JSON's `counts`, is a bound (`10+`, or `<10` under 10, "row groups" even
   for 1): its row groups, rows, students of the largest group, and a formula
   question's cells. An earlier review's "Still with the analyst" file may have
   listed the same groups with the small ones withheld, and an exact count less
   the ones it posted would pin them. Hand checks still show their example
   cell's values. Every other call (`deliberate`, a `fix_`) is listed under
   "Also decided (no answer needed)", one line per call, reason and task, so a
   cause and the missing sheet filter behind it, decided alike, print once: what
   it covers, the call, the reason and the task, bounded like the questions and
   kept out of the JSON, so `record-answers` never reads one as an answer. A
   comparison decision lists there as "every open row group of `<comparison>`"
   with its buckets, and a `group` decision with its column, never a group's
   values. Each cause question also gets a folded Reproduce block: each example
   cell as a Cube `load` query for Claude chat's Cube connector, each distinct
   `-- reproduce` count query once (numbered only when there are several, so "1"
   never reads as a count; labeled today's data), then per explanation file a
   branch link and the `explain` that re-explains it at the run's moment, and
   the `compare --all` plus `sort` after time travel ends. Commit and push the
   explanations before posting, or the link finds nothing. When the checks and
   Reproduce blocks would take the body past GitHub's 65,536-character cap, they
   move out of it into numbered comment files that stderr names: post the issue,
   then each file as a comment, in order (the linked JSON holds everything the
   owner's session reads). stderr names any question with no sort evidence:
   `sort` that view and render again before posting. The footnote promises that
   identifiers of students and staff are hidden, which holds only if no reason
   or definition names a person: read them first. Show the draft to the analyst,
   then post it with `mcp__github__issue_write` as a new issue for each run's
   questions, a sub-issue (`parent_issue_number`) of its wave's issue, or of the
   validate issue when the dashboard has no waves (cube-builder _Plan_ step 3),
   titled `Validate <dashboard> in Cube: owner review <YYYY-MM-DD>`, using the
   repo's issue template, with `Refs #<validate>` in its body. Run
   cube-builder's _Sweep_ for the validate task before the run starts and after
   it posts. Then write `task: "#<issue>"` into each decision stderr lists;
   filling in a task needs no new `compare`. As more items settle, render
   `ask-owner` again and update the issue body. Tell the analyst the owner
   answers in their own Claude Code session by saying "walk me through issue #N"
   (the `cube-validation-answers` skill). When that session reports the pinned
   SQL expired, `compare --all`, `sort`, render `ask-owner` again, and update
   the issue body.
9. On "pick up the answers on #N", read only the comment the analyst names; if
   they name none, ask which, never take the latest. Save its body to a file in
   the session scratchpad and show the analyst its author's login. Check its
   notes for a student's or staff member's name; if one is there, the owner
   rewords it in a new comment. Run
   `record-answers <files> --comment <file> --author <login>` without `--yes`,
   show the analyst the printed changes, and on their confirmation run it again
   with `--yes`. It re-applies the decisions to each file's saved run offline; a
   file it prints as "not re-applied" needs `compare`. A refusal refuses the
   whole comment (stdout ends `Nothing written.`; the reason is on stderr): tell
   the analyst why and ask the owner for a corrected comment; never edit the
   saved body to make it pass. An owner review issue closes when its answers are
   recorded. A wave issue closes once every comparison in it passes or is
   settled by a decision and its owner reviews are closed; wave 2 runs in groups
   as their blockers close, so it can hold several owner reviews. The validate
   issue closes when every wave issue is closed, or, with no waves, when every
   comparison passes or is settled: every question has a decision, every fix has
   its issue, PR or Asana task, and nothing is left with the analyst.
10. Tell Cube's users why a number differs on purpose. Run `describe <files>`
    (no credentials, writes nothing): per measure, every `deliberate` decision
    (the analyst's, or an owner's answer) as what differs and its reason, and a
    draft `meta.ai_context` sentence ("Differs from <dashboard> on purpose:
    ..."). The MCP chat reads `ai_context`, so an analyst asking why Cube does
    not match the dashboard gets the answer. Show the analyst the draft and
    reword it with them: plain words, no student or staff value, under Cube's
    2,000-character cap. Then, on a branch of its own off `origin/main`, Read
    `.claude/rules/cube-authoring.md` and add the sentence to the member's
    `ai_context` (the view's, for a note on reading the whole view; a view
    override restates the member's own), keeping any text already there.
    `description:` takes it only when it defines the raw column. Run
    `uv run pytest tests/cube/`, open the PR (`Refs #<validate>`), and merge it
    with the validation PR or after it.

## Renaming an existing validation file

To give a file named for its view its dashboard key, run this once, on a branch
rebased onto `main`:

1. `git mv` the validation file to `src/cube/validation/<key>.yml`, its
   `explanations/<view>/` folder to `explanations/<key>/`, and each
   `reviews/<view>*` file to the new key's name; a review spanning several of
   one dashboard's files moves to `reviews/<dashboard>.json`, not `<key>.json`.
2. Move the run cache with the file:
   `mkdir -p ~/.cache/cube-validation/<key> && mv ~/.cache/cube-validation/<view>/* ~/.cache/cube-validation/<key>/ && rmdir ~/.cache/cube-validation/<view>`.
   `<key>/` may already exist as cube-builder's working folder, and a bare `mv`
   would nest the view's folder inside it.
3. Commit the moves as a validation-file change, apart from tool changes.
4. Run `compare` again before `explain` or `sort`: scratch tables saved before
   the rename carry the old name and label, and their label mismatch reads like
   SQL drift. That production `compare` and `sort` also write the key's verdict
   file (step 6); commit it.

## Gotchas

What `read-sheet` cannot check:

- Which rows a dashboard holds: confirm an assumption ("one source system", "one
  region") in the data, not by reading SQL. A dashboard's source can carry rows
  its code never names.
- A Cube member's `description:` can drift from its data; check the claim before
  quoting it.
- Do not start a `compare` between 8 pm and midnight ET on a Saturday: the week
  can shift if Tableau Server's clock is not Eastern.
- A `% of Total` on a distinct count (`COUNTD`) divides by `TOTAL(COUNTD(...))`,
  which Tableau recomputes over the partition: the distinct entities there, not
  the sum of the marks. A sheet query that divides by `sum(n) over (...)` counts
  an entity at 2 marks twice. Divide by `count(distinct ...) over (...)`
  instead.

## Results

- A measure reads "validated" only when every cell passes and nothing is open.
  Otherwise it reads "differs", with its open items: open row groups, missing
  cuts or filters, and cell differences to sort. A measure of a comparison not
  compared yet reads "not compared yet".
- `scope` filters Cube's measure query, not only its rows: a scoped comparison
  checks a narrower number than an unscoped Cube query returns. Say so when
  reporting a scoped measure.
- A cut no rebuild check's export covered (a parameter cut, or one added since
  the check) is evaluated by the matched sheet query and listed under "Cuts to
  check in the browser".
- Sources read as they are now (Google Sheets externals) are named in the
  result; carry that caveat into the owner review issue.
