# cube-validation skill: rule ledger

Where each rule in `.claude/skills/cube-validation/SKILL.md` at `23c0fa7371`
lands. Line numbers are that file's.

How to read a landing:

- `skill: <section>`: the rule stays in the short runbook, in that section.
- `tool: <file>::<symbol>`: the tool prints or refuses with this instruction
  when it applies; the quoted words are from the code. Delete the skill's copy.
- `code: <file>::<symbol>`: the rule goes in that docstring or comment.
  `already there` means the text states it today; `to write` means a builder
  adds it. `+ skill pointer: <section>` means the runbook keeps one line telling
  Claude to read that docstring before acting.
- `guide: <heading>`: the rule goes in `docs/guides/cube-validation.md` under
  that heading (`new:` names a heading to add). `already there` or `to write` as
  above.
- `validate takes this over`: `validate <file> --local-main` (proposal 3) makes
  the rule automatic. The rule still keeps its landing for people who run
  `compare` and `sort` apart.

## Totals

Rules counts entries. The other lines count landings: an entry with 2 landings
counts once under each, and one landing that names 2 symbols counts once. 666
landings in all.

- Rules: 427
- Stay in the skill: 176
- Tool says it: 58
- Code, already there: 280 (6 of them note a part still to write)
- Code, to write: 25
- Guide, already there: 119
- Guide, to write: 8
- `validate` takes over: 13
- Skill pointers to a docstring: 8

## Front matter and intro (lines 1 to 35)

- **L12-L14.** The validator compares a Cube view's measures with the dashboards
  that show them: rebuild the sheet in SQL, compare it with Cube, explain each
  difference, ask the owner.
  - Lands: `guide: What a validation checks`, already there
  - Lands: `guide: The steps`, already there
- **L14-L15.** A dashboard has one validation file in `src/cube/validation/` per
  Cube view it reads; the code is `scripts/cube_validation/`.
  - Lands: `skill: Who owns what`
  - Lands: `guide: Who does what`, already there
- **L15-L16.** Cube loads only `src/cube/model/`, so validation files never
  reach the semantic layer.
  - Lands: `code: config.py` (module docstring), already there
  - Lands: `tool: config.py::load_view_config` ("validation files belong in
    src/cube/validation, not src/cube/model")
  - Lands: `guide: Who does what`, already there
- **L18-L20.** A validation file is named for its dashboard's gap-catalog slug
  (examples: `ddi_suite`, `lit_dashboard`,
  `college_admission_readiness_assessment_tracker`,
  `state_testing_analysis_tool`).
  - Lands: `skill: Step 3 Write the comparison`
- **L20-L21.** A dashboard that reads one Cube view has one file,
  `<dashboard>.yml`.
  - Lands: `skill: Step 3 Write the comparison`
  - Lands: `guide: Who does what`, already there
- **L21-L26.** A dashboard that reads several views has one file per view,
  `<dashboard>__<view short name>.yml`; the short name is the view name less a
  prefix like `student_assessment_` and the `_view` suffix (examples given).
  - Lands: `skill: Step 3 Write the comparison`
  - Lands: `guide: Who does what`, already there (the one-file-per-view part and
    an example; the short-name rule stays in the skill)
- **L26-L28.** The file's name is its key, and the key names everything kept for
  the file: the run cache `~/.cache/cube-validation/<key>/`,
  `explanations/<key>/` and the review files.
  - Lands: `code: config.py::ViewConfig.key`, already there
  - Lands: `code: explain.py::explanations_dir`, already there
  - Lands: `code: report.py::run_dir`, already there
- **L29-L30.** The file's `view:` only says which Cube view to query, so 2
  dashboards can validate against 1 view.
  - Lands: `code: config.py::ViewConfig.key`, already there ("Several files can
    share one `view`")
- **L30.** A file named for its view still loads.
  - Lands: `code: config.py::load_view_config`, to write
- **L30-L33.** Review files are `reviews/<key>.json` for one file,
  `reviews/<dashboard>.json` for 2 or more files of 1 dashboard (keys sharing
  the text before `__`), and the domain slug for files of different dashboards.
  - Lands: `code: review.py::review_file`, already there
- **L33-L34.** The "Still with the analyst" file follows the review's name.
  - Lands: `code: review.py::still_file`, already there
- **L34.** Text the owner reads still names the Cube view.
  - Lands: `code: report.py::still_with_analyst`, already there ("`names` maps
    each validation file's key to the view the owner reads")

## Rules (lines 36 to 63)

- **L38-L39.** Time travel reaches back 7 days; an older moment is refused, so
  pick a newer fact build.
  - Lands: `tool: moment.py::pick_moment` ("time travel reaches back 7 days, so
    pick a newer moment")
  - Lands: `guide: What a validation checks`, already there
- **L40-L42.** Dashboard rows are rebuilt as of the fact build's start and Cube
  answers as of its end; a difference a dimension rebuild explains is named in
  the result, not a finding.
  - Lands: `code: latest.py::Latest`, already there (`changed_dims`)
  - Lands: `guide: new: Which moment each side reads`, to write
- **L43-L44.** The tool never posts to Slack, GitHub or Asana; Claude posts, and
  only what the analyst approved.
  - Lands: `skill: Rules`
  - Lands: `guide: Who does what`, already there
- **L45-L46.** Row-level output stays local: never paste rows into an issue, a
  comment or a commit.
  - Lands: `skill: Rules`
  - Lands: `guide: What stays private`, already there
- **L46-L47.** The terminal and local files (`sort.json`, the cache) show exact
  counts.
  - Lands: `code: report.py::shown_counts`, already there
  - Lands: `guide: What stays private`, already there
- **L47-L50.** Text bound for GitHub or a commit shows counts under 10 as `<10`,
  and a total beside a hidden part reads `10+` (`<10` under 10), never exact.
  - Lands: `code: report.py::suppress`, already there
  - Lands: `guide: What stays private`, already there
- **L50-L51.** Mask a terminal count the same way before posting it.
  - Lands: `skill: Rules`
- **L52.** Nothing committed names a person or holds an email.
  - Lands: `skill: Rules`
- **L52-L53.** Pass `--email` (a network-grant address) or set
  `CUBE_VALIDATION_EMAIL`.
  - Lands: `tool: cli.py::_email` ("pass --email or set CUBE_VALIDATION_EMAIL to
    a network-grant email")
- **L54-L56.** Check every decision reason for a student's or staff member's
  name before `decide` or `record-answers` writes it; both refuse an email or
  ID-like number, neither can detect a name.
  - Lands: `skill: Rules`
  - Lands: `code: config.py::NOTE_REFUSALS`, already there
  - Lands: `guide: What stays private`, already there
- **L57-L58.** A sorted item's `stub` holds the group's real values: it may
  reach the analyst's chat, never GitHub.
  - Lands: `skill: Rules`
  - Lands: `code: sort.py::Item`, already there
- **L59-L61.** Validation-file changes, explanation files included, go in their
  own commits apart from tool changes, each file staged by name.
  - Lands: `skill: Rules`
- **L62.** Tableau writes go only to the `TEMP-CB` project.
  - Lands: `code: tableau.py` (module docstring), already there
  - Lands: `guide: The steps`, already there

## Running a command (lines 64 to 140)

- **L66-L67.** Tableau and `CUBE_API_SECRET` come only from the pytest secrets
  fixture, and only the main checkout's devcontainer template holds the Cube
  secret.
  - Lands: `skill: Running a command`
- **L67-L70.** So `find-field`, `rebuild-sheet`, `compare`, `sort`, `explain`
  and `members` run through a throwaway
  `tests/test_zz_cube_validation_<dashboard>.py` in `/workspaces/teamster`,
  never a worktree copy.
  - Lands: `skill: Running a command`
  - Lands: `guide: Who does what`, already there (the test-file part)
- **L70-L72.** Name the runner for the dashboard: sessions validating other
  dashboards share the folder, and one session's runner must not replace
  another's.
  - Lands: `skill: Running a command`
- **L74-L76.** Fill in the worktree path, the URL (the Cube Cloud REST base
  ending `/cubejs-api/v1`) and the arguments; never commit the URL.
  - Lands: `skill: Running a command`
  - Lands: `tool: cli.py::_cube` ("set CUBE_REST_URL (it ends in
    /cubejs-api/v1)"), for the URL shape only
- **L77-L97.** The runner template (load the package from the worktree, set
  `CUBE_REST_URL`, call `cli.main([...]) == 0`).
  - Lands: `skill: Running a command`
- **L99-L101.** Run it from `/workspaces/teamster`, where the secrets load, with
  the validator worktree's environment so the branch's sqlglot is used:
  `uv run --project <worktree> pytest tests/test_zz_cube_validation_<dashboard>.py -s --tb=short`.
  - Lands: `skill: Running a command`
- **L102.** Then delete the runner file.
  - Lands: `skill: Running a command`
- **L104-L105.** Without Cube Cloud, add `--local-main` to `members`, `compare`,
  `sort`, `explain` or `find-field`, not `rebuild-sheet`, which never talks to
  Cube.
  - Lands: `skill: Running a command`
  - Lands: `code: cli.py::_parser`, already there (`--local-main` help)
  - Lands: `guide: Running without Cube Cloud`, already there
- **L105-L108.** `--local-main` fetches origin main and refuses unless the main
  checkout's `src/cube/package-lock.json` matches main's and its `node_modules`
  was installed from it.
  - Lands: `tool: local_main.py::check_lockfile` ("run `npm ci` in")
  - Lands: `code: local_main.py::check_lockfile`, already there
  - Lands: `guide: Running without Cube Cloud`, already there
- **L108.** Running `npm ci` there is the user's call.
  - Lands: `skill: Running a command`
- **L109-L112.** It exports `origin/main`'s `src/cube` into a new cache folder,
  execs that checkout's own `cubejs-server` (never `npx`) on a free port with
  login checks on and no inherited `CUBEJS_*` setting, and stops it and deletes
  the folder at the end, on SIGTERM or SIGHUP too.
  - Lands: `code: local_main.py::export`, already there
  - Lands: `code: local_main.py::serve`, already there
  - Lands: `guide: Running without Cube Cloud`, already there
- **L112-L114.** Use `--local-main` on `sort` too: a `sort` of a `--local-main`
  run against any other Cube refuses and writes nothing.
  - Lands: `tool: cli.py::_dispatch` (sort's `same_tree`,
    `verdicts.SORT_ELSEWHERE`: "rerun sort with --local-main")
  - Lands: `guide: Running without Cube Cloud`, already there
  - `validate` takes this over
- **L114-L115.** After `main`'s `src/cube` changes, `compare --local-main`
  records the new tree even with nothing to compare.
  - Lands: `tool: compare.py::compare` ("Composing run.json again to record the
    Cube it was checked against")
  - Lands: `guide: Running without Cube Cloud`, already there
- **L115-L116.** Leave `CUBE_REST_URL` out of the runner; `CUBE_API_SECRET` is
  not needed.
  - Lands: `skill: Running a command`
  - Lands: `guide: Running without Cube Cloud`, already there
- **L116-L117.** BigQuery auth is the machine's Application Default Credentials.
  - Lands: `guide: Running without Cube Cloud`, already there
- **L117-L118.** The runner still goes through the pytest secrets fixture, for
  Tableau.
  - Lands: `skill: Running a command`
  - Lands: `guide: Running without Cube Cloud`, already there
- **L118-L120.** Spend is priced and capped as usual; rollups are never built,
  so a query Cube would answer from a pre-aggregation is refused.
  - Lands: `tool: cube_client.py` (pre-aggregation `CubeRefusal`: "Cube served
    this from a pre-aggregation")
  - Lands: `guide: Running without Cube Cloud`, already there
- **L120-L121.** Never kill another session's Cube server: yours has its own
  port.
  - Lands: `skill: Running a command`
- **L121.** `--local-main` does not check that Cube Cloud deployed the commit (a
  follow-up to #6701).
  - Lands: `guide: Running without Cube Cloud`, already there
- **L123-L125.** `ask-owner`, `decide`, `reapply`, `record-answers`,
  `read-sheet` and `describe` need no credentials: run them from the checkout
  that holds the validation files with
  `uv run python -m scripts.cube_validation <command> ...`.
  - Lands: `skill: Running a command`
- **L125-L127.** Exit 0 is done, 1 a refusal (stderr says why), 2 a usage error,
  an old command or flag name included (it prints the new one).
  - Lands: `code: cli.py` (module docstring and `main`), already there
  - Lands: `tool: cli.py::main` ("`<old>` is now `<new>`")
- **L127-L128.** A refusal is an answer: fix its cause, do not retry around it.
  - Lands: `skill: Rules`
- **L130-L133.** Every command that reads a run reads the latest run of one
  fact: with `--fact-dataset zz_<user>_kipptaf_marts` (on `rebuild-sheet`,
  `compare`, `sort`, `explain`) that dev build's, otherwise the file's `fact:`.
  - Lands: `code: cli.py::_parser`, already there (`--fact-dataset` help)
  - Lands: `code: results.py::latest_run`, already there
- **L133-L134.** A dev build's results are kept apart from production's, so give
  every command of one check the same flag.
  - Lands: `skill: Running a command`
  - Lands: `code: latest.py` (module docstring), already there
  - `validate` takes this over
- **L134-L135.** `decide`, `reapply`, `ask-owner` and `record-answers` take no
  `--fact-dataset`, so they read production's run.
  - Lands: `skill: Running a command`
  - Lands: `code: cli.py::_parser`, to write
- **L135-L136.** A command refuses when the view's only run read another fact.
  - Lands: `code: results.py::latest_run`, already there ("no saved run of
    `cfg.fact`")
- **L136-L139.** `--fact-dataset` moves every `also_facts` table too; when the
  dev build holds only the main fact and Cube also reads a production fact, add
  `--keep-also-fact <table>` (repeatable, on every command of the check) per
  `also_facts` table read in production.
  - Lands: `code: config.py::with_fact_dataset`, already there + skill pointer:
    Running a command
  - Lands: `code: cli.py::_parser`, already there (`--keep-also-fact` help)
  - `validate` takes this over

## Runbook step 1 (lines 141 to 144)

- **L143.** Ask the analyst which measures and which view.
  - Lands: `skill: Step 1 List the measures`
- **L143-L144.** A file needs `time_dimension` whenever it has `rows`.
  - Lands: `tool: config.py::load_view_config` ("is required when comparison
    rows are set")

## Runbook step 2: find-field and read-sheet (lines 145 to 195)

- **L145-L146.** `find-field <file> --measure <name>` ranks workbook fields:
  calculated fields and aggregated raw fields (`SUM(<column>)`).
  - Lands: `skill: Step 2 Find the field and read the sheet`
  - Lands: `code: find_field.py::find_field`, already there
- **L146-L147.** `--caption "<name the dashboard shows>"` ranks that field
  first.
  - Lands: `code: cli.py::_parser`, already there ("ranks first")
  - Lands: `code: find_field.py::rank`, already there
- **L147-L148.** `--all` (or `--limit N`) shows past the top 5.
  - Lands: `code: cli.py::_parser`, already there
- **L148-L152.** `find-field` downloads every Tableau exposure's workbook; when
  the analyst knows the dashboard, pass `--exposure <name>` (its exposure name
  in `src/dbt/kipptaf/models/exposures/tableau.yml`; repeat for several).
  - Lands: `skill: Step 2 Find the field and read the sheet`
  - Lands: `code: find_field.py` (module docstring), already there
- **L152-L153.** A formula that uses a code group prints its codes.
  - Lands: `code: find_field.py::find_field`, already there
- **L153-L154.** Each listed sheet's shape follows: shelves, long or wide
  export, displayed decimals and filters.
  - Lands: `code: find_field.py::find_field`, already there
- **L154-L156.** A filter on a field outside the reference columns prints
  "chosen values hidden": decide with the analyst whether the sheet query needs
  it.
  - Lands: `tool: find_field.py::sheet_shape` ("chosen values hidden (narrows
    the sheet); decide whether the sheet query needs it")
  - Lands: `skill: Step 2 Find the field and read the sheet`
- **L156.** Never look up or copy a hidden filter's values.
  - Lands: `skill: Rules`
  - Lands: `guide: What stays private`, already there
- **L156-L158.** A filter on a code group is listed the same way; the sheet
  query applies it, or `shelves: {clear_filters: [...]}` clears it.
  - Lands: `skill: Step 2 Find the field and read the sheet`
  - Lands: `code: find_field.py::sheet_shape`, to write
- **L158-L160.** Show the analyst the candidates; a name-alike field can mean
  something else, so no comparison is written until the analyst confirms it.
  - Lands: `skill: Step 2 Find the field and read the sheet`
  - Lands: `guide: The steps`, already there
- **L160-L162.** With the workbook already on disk, `--twb <path>` reads it
  instead of downloading and signs in to no Tableau (Cube still compiles the
  measure).
  - Lands: `code: cli.py::_parser` and `_dispatch`, already there
- **L162.** `rebuild-sheet` always exports.
  - Lands: `code: rebuild.py::rebuild_sheet`, already there
- **L163-L165.** `rebuild-sheet <file> --comparison <id> --headers` prints each
  cut's export headers (and a long export's field names) without querying, to
  find `sheet_field` before the first rebuild.
  - Lands: `skill: Step 2 Find the field and read the sheet`
  - Lands: `code: rebuild.py::rebuild_sheet_headers`, already there
- **L167-L168.** Then `read-sheet <file> --twb <path> --sheet <sheet>` reads the
  chosen sheet offline.
  - Lands: `skill: Step 2 Find the field and read the sheet`
  - Lands: `code: read_sheet.py` (module docstring), already there
- **L168.** `read-sheet` needs `members.json`, so run `members` first.
  - Lands: `skill: Step 2 Find the field and read the sheet`
  - Lands: `code: read_sheet.py` (module docstring), already there
  - Lands: `guide: The steps`, already there
- **L169.** It prints no parameter value, and a filter's values only for a field
  on the allowlist.
  - Lands: `code: read_sheet.py` (module docstring), already there
- **L169-L173.** It lists each shelf field and its Cube member, table calcs and
  what they run along, each filter's kind (context, code group, relative date,
  parameter-driven) and whether other sheets share it through `filter-group`,
  the parameters the sheet reads, and whether `sheet_field` is on the sheet.
  - Lands: `code: read_sheet.py` (module docstring), to write (it lacks the
    `filter-group` sharing and what table calcs run along)
- **L173-L174.** It refuses a text measure: compare the numeric measure it is
  built from.
  - Lands: `tool: read_sheet.py::text_measure` ("compare the numeric measure it
    is built from"; see "Looks wrong or stale")
- **L174-L176.** Its header reads `published: not checked`: only Tableau
  Server's views list says which sheets are published, and `read-sheet` never
  signs in.
  - Lands: `tool: tableau.py::NOT_CHECKED` ("published: not checked;
    `rebuild-sheet` and `compare` ask Tableau Server")
  - Lands: `code: read_sheet.py` (module docstring), already there
- **L176-L179.** A sheet filter that keeps non-null values only is marked: it
  needs a `dashboard_filters` entry with `operator: set` on its column, or, for
  a workbook calc, on any datasource column the calc reads.
  - Lands: `tool: read_sheet.py` (blocking line, around line 451: "add
    dashboard_filters with operator: set on its column")
- **L179-L180.** Use `read-sheet` instead of reading the workbook XML by hand.
  - Lands: `skill: Step 2 Find the field and read the sheet`
- **L180-L182.** Without `--sheet` it checks every comparison's sheet, and names
  a comparison whose cells cannot be covered ("Cells cannot be covered: <why>").
  - Lands: `code: read_sheet.py::report`, already there
  - Lands: `code: cli.py::_parser`, already there (`--sheet` help)
- **L182-L184.** `--twb` is required since `read-sheet` never signs in: download
  the workbook once through the runner and reuse that file.
  - Lands: `skill: Step 2 Find the field and read the sheet`
  - Lands: `code: cli.py::_parser`, already there ("the local .twb to read
    (required)")
- **L185-L186.** The workbook luid is `config.meta.dagster.asset.metadata.id` on
  the dashboard's exposure in `tableau.yml`.
  - Lands: `skill: Step 2 Find the field and read the sheet`
  - Lands: `code: find_field.py::tableau_exposures`, already there
- **L188-L194.** The download snippet:
  `with cli.tableau_session() as tbl: twb = tbl.download_twb("<workbook luid>")`,
  written to the scratchpad.
  - Lands: `skill: Step 2 Find the field and read the sheet`

## Runbook step 3: write the comparison (lines 196 to 278)

- **L196-L197.** Write the comparison into the validation file with
  `confirmed: true` and `rebuild_check: null`.
  - Lands: `skill: Step 3 Write the comparison`
- **L197-L199.** Required keys: `workbook`, `sheet`, `dashboard_view`,
  `sheet_query` (or `sheet_query_sql`), `decimals`, `dims`, `filters`,
  `defaults`, `cuts`, `rows` grain and values.
  - Lands: `code: config.py::Comparison`, to write + skill pointer: Step 3 Write
    the comparison
- **L198.** `sheet_query` or `sheet_query_sql`, never both.
  - Lands: `tool: config.py::_comparison` ("set either sheet_query or
    sheet_query_sql, not both")
- **L199.** Use the exact keys in `config.py`.
  - Lands: `skill: Step 3 Write the comparison`
- **L200-L202, L466-L468.** Give every comparison `rows`: without it, or when a
  cell dim is part of the row grain rather than a column the row groups split
  by, its differing cells cannot be covered and stay open; `read-sheet` and
  `compare` name it.
  - Lands: `skill: Step 3 Write the comparison`
  - Lands: `tool: compare.py::_say_caveats` ("its cells cannot be covered (...);
    its differing cells stay open")
  - Lands: `code: explain.py::link_cells`, already there
- **L203-L207.** `unpublished: true` compares a sheet the server does not
  publish; a sheet is published when it is a workbook view, or a zone on a
  dashboard or story that is one; a visible window in the `.twb` does not count,
  since the publish dialog's choice is not saved there.
  - Lands: `code: config.py::Comparison.unpublished`, already there
  - Lands: `code: tableau.py::published_sheets`, already there
- **L207-L209.** Without the key, `rebuild-sheet` refuses an unpublished sheet
  and `compare` skips it.
  - Lands: `tool: rebuild.py::unpublished_sheets` and `_capture` ("not on a
    published dashboard; set unpublished: true to compare it anyway")
  - Lands: `guide: When a comparison is skipped`, already there
- **L210.** `find-field` marks an unpublished sheet too; with `--twb` it says
  published is not checked.
  - Lands: `code: find_field.py::find_field`, to write
- **L211-L213.** `sheet_field` names the field to compare by its exported
  caption: a `Measure Names` value in a long export, else a column header.
  - Lands: `code: config.py::Comparison.sheet_field`, already there
- **L213-L214.** `sheet_field` is required when the export has more than one
  value column.
  - Lands: `tool: rebuild.py::long_to_wide` (refuses and lists both)
  - Lands: `code: config.py::Comparison.sheet_field`, to write
- **L215-L216.** `split_rows: sum` adds export rows that share every mapped dim,
  for a sheet split by a field Cube lacks.
  - Lands: `code: config.py::SPLIT_ROWS`, already there
- **L216-L217.** Use `split_rows: sum` only for a field that adds up (a sum or a
  count), never an average or a rate.
  - Lands: `skill: Step 3 Write the comparison`
  - Lands: `code: config.py::SPLIT_ROWS`, already there ("right only for a field
    that adds up")
- **L218-L220.** `dashboard_filters` applies a sheet filter Cube has no member
  for to the dashboard side only
  (`{dashboard: <status column>, values: [<value>]}`); the result names it,
  since rows it drops read as Cube-only.
  - Lands: `code: config.py::Comparison.dashboard_filters`, already there (the
    result naming it: to write)
- **L220-L221.** Use `dashboard_filters` instead of writing the filter into
  `sheet_query_sql`.
  - Lands: `skill: Step 3 Write the comparison`
- **L222-L225.** `rows.dashboard_scope` is the dashboard's half of a `scope`,
  for the row reconcile only, beside a `scope` on the Cube member it matches;
  without it every row of the other status reads dashboard-only.
  - Lands: `code: config.py::RowSpec.dashboard_scope`, already there
- **L225-L227.** Use `rows.dashboard_scope`, not a `dashboard_filters` entry,
  for that case: `dashboard_filters` filters the sheet query too, losing every
  cell with no rows in scope while the sheet still shows it blank.
  - Lands: `skill: Step 3 Write the comparison`
  - Lands: `code: config.py::RowSpec.dashboard_scope`, already there (the why)
- **L228-L231.** `rows.reduce: {rule: latest, by: <date column>}` is for a
  dashboard that stores one row per key per day where Cube stores one per
  period: within each cut it keeps each grain key's row with the latest `by`.
  - Lands: `code: config.py::RowSpec.reduce`, already there
  - Lands: `code: config.py::REDUCE_RULES`, already there
- **L231-L233.** Rows tied on the latest `by` all stay and show as duplicates;
  with `dashboard_filters`, a row every filter keeps outranks one a filter
  drops, then the latest `by` wins.
  - Lands: `code: config.py::RowSpec.reduce`, to write
- **L234-L236.** `scope`, `dashboard_filters` and `rows.dashboard_scope` take
  `equals` (default), `not_equals`, `gt`, `gte`, `lt`, `lte` (exactly 1 number)
  or `set` (not null).
  - Lands: `code: config.py::SCOPE_OPERATORS`, already there
- **L236-L240.** A dashboard filter compares a date to the coming Sunday
  (Tableau's `TODAY() + 8 - weekday`) with `days_from_week_end: <days after it>`
  and a compare operator in place of `values`; it runs at the run's moment.
  - Lands: `code: config.py::WEEK_END_KEY`, to write (the Sunday formula and
    that it runs at the run's moment)
- **L241-L243.** `parameters: {<caption>: <member>}` is for a field the sheet
  shows only behind a parameter value; the `TEMP-CB` copy carries that value so
  the REST export shows the field.
  - Lands: `code: config.py::Comparison.parameters`, already there
  - Lands: `code: tableau.py::set_parameters`, already there
- **L243-L244.** Put the parameter under `parameters:`, never in `cuts`: a cut
  takes only `filters:` captions.
  - Lands: `skill: Step 3 Write the comparison`
- **L245-L249.** `shelves: {drop: [...], add: {rows: [...]}}` is for a sheet
  field Cube cannot map (a combined calc, a week, an id): the copy drops it and
  adds mapped fields (each under `dims`), and Tableau recomputes the measure, so
  an average stays right where `split_rows` cannot.
  - Lands: `code: config.py::Comparison.shelves`, already there
  - Lands: `code: tableau.py::set_shelves`, already there
- **L249-L250.** With `shelves`, the rebuild check covers the reshaped grain,
  not the sheet's own: tell the analyst; the result says so.
  - Lands: `skill: Step 4 Rebuild the sheet`
  - Lands: `code: config.py::Comparison.shelves`, already there
- **L250-L252.** A dropped field's sorts, formats and any table calc along it
  leave the copy (that calc's column leaves the export); its filters stay.
  - Lands: `code: tableau.py::set_shelves`, already there
- **L253-L255.** `rebuild-sheet --headers` names the removed table calcs and the
  kept ones that now recompute along the new rows or columns; a compared field
  among them needs the analyst's call.
  - Lands: `code: rebuild.py::reshape_text`, already there
  - Lands: `skill: Step 4 Rebuild the sheet`
- **L255-L257.** `clear_filters: [<caption>]` resets that sheet's filter on each
  caption to every member; validating past a filter that way is the analyst's
  call.
  - Lands: `code: tableau.py::set_shelves`, already there
  - Lands: `skill: Step 3 Write the comparison`
- **L258-L260.** `asana_dashboard: <gid>` (top level) is the dashboard's task in
  "Data Marts + Semantic Layer"; the verdict file carries it, and
  `asana_sync.py` tags rows `validated` only from files that have it.
  - Lands: `code: config.py::ViewConfig.asana_dashboard`, already there
  - Lands: `guide: The steps` (verdicts paragraphs), already there
- **L261-L263.** `definitions: {dashboard: ..., cube: ...}` says what each side
  counts; the owner review issue shows both for a comparison with a domain-owner
  question, a formula difference included.
  - Lands: `code: config.py::Comparison.definitions`, already there
- **L263-L264.** `definitions:` goes to GitHub: never name a person.
  - Lands: `skill: Rules`
- **L265-L267.** `why_off: {reason, task}` sits beside `confirmed: false`: no
  `task` means off on purpose; a `task` (`#<issue>` or an `https://` link) means
  it waits on that fix.
  - Lands: `code: config.py::Off`, already there
  - Lands: `guide: Decisions`, already there
- **L267-L268.** An off comparison's decisions are kept, not re-confirmed.
  - Lands: `code: decisions.py::apply`, already there
  - Lands: `guide: Decisions`, already there
- **L268-L269.** The `why_off` reason goes to GitHub through the review issue's
  "Notes", so it never names a person.
  - Lands: `skill: Rules`
  - Lands: `code: config.py::_off`, already there (comment; the loader refuses
    digits and emails)
- **L269-L272.** When a comparison goes off because something must be fixed
  first, draft the issue (`Refs #<validate>`) for the analyst to approve; its
  number goes in `why_off.task` and its body says which comparison to turn back
  on when it closes; the tool files nothing.
  - Lands: `skill: Step 3 Write the comparison`
  - Lands: `guide: Decisions`, already there
- **L274-L276.** Comparisons that repeat a block take it from a YAML anchor
  under a top-level `shared:` key: `<<: *roster`, then the keys that differ.
  - Lands: `skill: Step 3 Write the comparison`
  - Lands: `code: config.py::load_view_config`, already there (`shared:`
    comment)
- **L276-L277.** A merge-key item may open with `<<:`; the writers find its
  `id:`.
  - Lands: `code: config.py::_list_item`, already there

## Runbook step 4: rebuild the sheet (lines 279 to 309)

- **L279-L281.** Run `read-sheet <file> --twb <path>` again and settle its
  "Before rebuild-sheet" list with the analyst; rebuild only when it reads
  "nothing blocks" or each item left is a decision the analyst made.
  - Lands: `skill: Step 4 Rebuild the sheet`
- **L281-L283.** `rebuild-sheet` refuses a text measure and a sheet the server
  does not publish; a Tableau error on the views list refuses that comparison
  alone.
  - Lands: `tool: tableau.py::TEXT_MEASURE` (raised in `rebuild.py`)
  - Lands: `code: cli.py::_each`, already there
- **L284-L285.** It skips blank cells, `*` total rows and dual-axis repeats; it
  prints how many total rows and blank cells it skipped, but not how many
  repeats.
  - Lands: `code: rebuild.py::rebuild_sheet`, to write (the 3 skips;
    `tableau.match_export` already states blanks)
- **L285-L287.** If a sheet keeps non-null values only and its rebuild check was
  written before the `dashboard_filters` entry existed, run `rebuild-sheet`
  again.
  - Lands: `skill: Step 4 Rebuild the sheet`
- **L288-L291.** `rebuild-sheet <file> --comparison <id>` exports the sheet from
  a `TEMP-CB` copy and writes `rebuild_check` (with `matched_at` and
  `sheet_query_fingerprint`) when the sheet query reproduces every cell at
  `decimals`.
  - Lands: `skill: Step 4 Rebuild the sheet`
  - Lands: `code: rebuild.py::rebuild_sheet`, already there
  - Lands: `code: tableau.py::match_export`, already there
- **L291-L292.** Repeat `--comparison` to rebuild several at once: comparisons
  on one sheet share one export, and one refusal does not stop the rest.
  - Lands: `code: cli.py::_each`, already there
  - Lands: `code: rebuild.py::rebuild_sheet`, already there (`captures`)
- **L292-L295.** A failed match means the sheet query or the mapping is wrong:
  check the sheet query, then the dims, cuts, filters, `sheet_field` and
  `split_rows`.
  - Lands: `skill: Step 4 Rebuild the sheet`
- **L295.** Never loosen `decimals`.
  - Lands: `skill: Rules`
- **L295-L296.** A failed match prints a count per reason and 5 samples; the
  full list is in the local cache.
  - Lands: `code: rebuild.py::rebuild_sheet`, already there
- **L296-L297.** A "7 days of warehouse history" refusal is not a failed match:
  rebuild after the next refresh.
  - Lands: `tool: moment.py::pick_moment` ("is outside the 7 days of warehouse
    history")
  - Lands: `guide: When a comparison is skipped`, already there
- **L297-L299.** The rebuild check records the cuts its export covered, and the
  sheet's cuts and filters with no Cube member, by caption; filter values are
  never read.
  - Lands: `code: config.py::RebuildCheck`, already there
  - Lands: `code: rebuild.py::SheetGaps`, already there
- **L301-L304.** The Tableau token is shared with Dagster's scheduled refreshes
  and any Tableau MCP call, and Tableau keeps 1 session per token, so any other
  sign-in ends the validator's as a 401 mid-run.
  - Lands: `code: tableau.py::SessionEnded`, to write (the why)
- **L304-L305.** Each call signs in again once and is retried; a second 401 in a
  row, or a fourth new sign-in in one session, stops `rebuild-sheet`.
  - Lands: `code: tableau.py::SessionEnded`, already there (`MAX_RECONNECTS`)
- **L305-L307.** Each comparison it finished is already written, and the refusal
  prints the `rebuild-sheet ... --comparison` command for the rest: run that,
  not the whole list.
  - Lands: `tool: cli.py::_each` ("Rebuild the rest with:")
- **L307-L308.** A token used by the validator alone removes the clash; issuing
  one is the analyst's call.
  - Lands: `skill: Step 4 Rebuild the sheet`

## Runbook step 5: compare (lines 310 to 395)

- **L310-L311.** `compare <file>`, with `--moment <ISO time>` for a build within
  the last 7 days.
  - Lands: `skill: Step 5 Validate`
  - Lands: `code: cli.py::_parser`, already there
  - `validate` takes this over
- **L311-L312.** Before any query that bills, `compare` checks every confirmed
  comparison.
  - Lands: `code: compare.py::compare`, already there
- **L312-L314.** It skips an off comparison, saying why (`off on purpose`,
  `waiting on <task>`, or `no reason recorded`).
  - Lands: `tool: config.py::skip_line` ("Skipping comparison ...: off on
    purpose")
- **L314-L315.** A comparison with a problem is skipped with
  `Skipping <id>: <why>.` and the rest are compared.
  - Lands: `code: compare.py::compare`, already there
  - Lands: `guide: When a comparison is skipped`, already there
- **L315-L319.** Early skip reasons: a missing `dashboard_view` or `decimals`,
  no rebuild check, a sheet query changed since the check, a member Cube's model
  lacks, a workbook changed or one Tableau errs on, SQL that cannot be built
  today or at the run's moment.
  - Lands: `code: compare.py::compare`, already there
  - Lands: `guide: When a comparison is skipped`, already there
- **L319-L321.** A sheet the server's views do not publish is skipped without
  `unpublished: true`; the views are asked every run, and the check's recorded
  `published` does not decide.
  - Lands: `code: rebuild.py::unpublished_sheets`, already there
- **L321-L323.** On a pre-aggregation refusal, add a Cube-only `scope` on a
  never-null member the rollup does not carry, such as the fact's primary key,
  with `operator: set`.
  - Lands: `tool: cube_client.py` ("add a Cube-only `scope` on a never-null
    member the rollup does not carry")
  - Lands: `guide: When a comparison is skipped`, already there
- **L322-L323.** A dry run that fails skips the comparison.
  - Lands: `code: compare.py::compare`, already there
- **L323-L325.** A republished workbook whose sheet formulas, filters,
  datasource connection and filters are unchanged is kept, and said so.
  - Lands: `code: rebuild.py::workbook_check`, already there
- **L325-L329.** After the price it skips a comparison whose Cube SQL reads a
  changed `also_facts` table, whose 2 sides read a table that changed during the
  build, whose change scan fails, or whose query fails in BigQuery (spend stays
  counted).
  - Lands: `code: compare.py::compare`, already there (the failed change scan:
    to write)
  - Lands: `guide: When a comparison is skipped`, already there (a table
    changed)
- **L329-L330.** It skips a comparison whose dims put 2 rows in one cell: fix
  the dims so each cell is one row; the terminal names the cell, the skip reason
  does not.
  - Lands: `code: compare.py::DuplicateCell`, already there
  - Lands: `guide: When a comparison is skipped`, already there
- **L330-L332.** A BigQuery skip reason names the job id and reason code, never
  BigQuery's message: look the job up for the message.
  - Lands: `code: bq.py::job_failure`, already there
  - Lands: `guide: When a comparison is skipped`, already there
- **L332-L333.** A failed dry run has no job (`job ?`): run that dry run again
  by hand to see the message.
  - Lands: `skill: Step 5 Validate`
- **L333-L337.** `queryTooLarge` means the SQL passes BigQuery's 1024K-character
  limit even after the rewrite switches to reading each view once from a `WITH`
  clause (it switches once the inlined SQL passes half that limit);
  `resourcesExceeded` there usually means the planner calls the query too
  complex.
  - Lands: `code: bq.py::_PERMANENT`, already there
  - Lands: `code: timetravel.py` (module docstring and `as_of`), already there
- **L337-L338.** Both skip reasons say comparing again will not help: read the
  model fewer times in one query.
  - Lands: `tool: compare.py::_bigquery_skip` ("comparing it again will not
    help")
  - Lands: `guide: When a comparison is skipped`, to write
- **L338-L342.** The `WITH` switch changes the expanded SQL, so a comparison
  near the threshold can see its `group` or comparison decisions go to
  re-confirm after an unrelated upstream view edit; cause decisions, and formula
  decisions that record `kinds`, are not tied to the SQL.
  - Lands: `guide: Decisions`, to write
  - Lands: `code: timetravel.py::as_of`, to write
- **L342-L343.** A skipped comparison keeps its previous result.
  - Lands: `code: compare.py::compare`, already there
  - Lands: `guide: When a comparison is skipped`, already there
- **L343.** Fix what each skip reason names (most say to run `rebuild-sheet`
  again).
  - Lands: `skill: Step 5 Validate`
  - Lands: `guide: When a comparison is skipped`, already there
- **L344-L345.** Of BigQuery errors in a comparison's own dry run or queries,
  only a cap stops the run; `compare` refuses when every comparison is skipped.
  - Lands: `code: compare.py::compare`, already there
- **L346-L348.** `compare` names each comparison it will compare and why:
  `never compared`, `its entry or rebuild check changed`, `Cube's SQL changed`
  or `the dashboard SQL changed`.
  - Lands: `code: compare.py::compare`, already there
  - Lands: `code: results.py::stale_comparisons`, already there
- **L348-L350.** A plain `compare` compares only those; `--comparison <id>`
  (repeatable) the ones named; `--all` every one.
  - Lands: `code: cli.py::_parser`, already there
- **L350-L352.** Changed data alone does not make a result stale: run
  `compare --all` to re-validate after a data change.
  - Lands: `code: results.py::stale_comparisons`, already there
  - Lands: `guide: What a validation checks`, already there
- **L352-L354.** A dbt table model is read as data, so a plain `compare` cannot
  see a change to its SQL: after one, run `compare --all` (#6158 tracks catching
  it in CI).
  - Lands: `skill: Step 5 Validate`
  - Lands: `code: results.py::stale_comparisons`, to write
  - Lands: `guide: What a validation checks`, to write
- **L354-L356.** With nothing stale, a plain `compare` prints "Every
  comparison's latest result is current" and compares nothing; that is not a
  failure.
  - Lands: `tool: compare.py::ALL_CURRENT` ("Every comparison's latest result is
    current; pass --all")
  - Lands: `guide: When a comparison is skipped`, already there
- **L357-L359.** It dry-runs every query and fingerprint scan it will send and
  prints one total, `Compare: N queries, $X (dry run)`, plus the save script's
  reads of its temp table, which the dry run cannot price.
  - Lands: `code: compare.py::compare`, already there
  - Lands: `guide: What it costs`, already there
- **L360-L361.** It refuses past `--max-usd` or what is left of the daily cap,
  `--max-usd-per-day` (UTC day, shared by every run on this machine).
  - Lands: `code: cli.py::DAILY_MAX_USD`, already there
  - Lands: `code: bq.py::CostCapError`, already there
  - Lands: `guide: What it costs`, already there
- **L361-L363.** View versions found in BigQuery's job history are cached
  locally, so a repeat run does not pay to look them up again.
  - Lands: `code: bq.py::Warehouse.configure_local`, already there
- **L365-L367.** As each comparison finishes it prints
  `[HH:MM:SS UTC +<elapsed>] compare <id>: $<spent> spent` and keeps the result
  as that comparison's latest.
  - Lands: `code: report.py::Ticker`, already there
  - Lands: `code: compare.py::compare`, already there
- **L367-L369.** It prints "<id>: totals not matched" for a comparison whose
  rebuild check skipped the export's total rows or records no count.
  - Lands: `tool: compare.py::_unmatched_totals` ("totals not matched: unknown
    (the rebuild check records no count); re-run `rebuild-sheet`")
  - Lands: `code: compare.py::_unmatched_totals`, already there
- **L369-L370.** It prints "Comparison <id>: its cells cannot be covered
  (<why>)" for one without `rows` or whose dims sit in the row grain.
  - Lands: `code: compare.py::_say_caveats`, already there
- **L371-L372.** A skipped comparison keeps its totals line but gets no cells
  line.
  - Lands: `code: compare.py::_say_caveats`, already there
- **L372-L373.** A measure's "validated" covers its cells only; `ask-owner`
  lists the unchecked total rows under "Notes".
  - Lands: `code: report.py::analyst_notes`, already there
  - Lands: `guide: "Notes"`, already there
- **L373-L375.** A validation is each comparison's latest result, each at its
  own moment; `run.json` is composed from them.
  - Lands: `code: compare.py::compare`, already there
  - Lands: `code: latest.py` (module docstring), already there
- **L375-L376.** To add a comparison, `rebuild-sheet` it, then
  `compare --comparison <id>`: the others keep their results.
  - Lands: `skill: Step 5 Validate`
- **L376-L377.** Decisions are re-applied offline, with no new `compare`.
  - Lands: `code: results.py::reapply`, already there
  - Lands: `guide: The steps`, already there
- **L377-L379.** To check a mart change before it merges, pass
  `--fact-dataset zz_<user>_kipptaf_marts`.
  - Lands: `skill: Running a command`
- **L381-L384.** `compare` saves each comparison's unmatched rows to a table in
  `teamster-332318.cube_validation_scratch` (Data Team only; each table expires
  on its own) for `explain` and `sort`; the rows never reach the cache.
  - Lands: `code: saved.py` (module docstring and `SCRATCH_DATASET`), already
    there
  - Lands: `code: compare.py::save_script`, already there
  - Lands: `guide: What stays private`, already there
- **L384-L385.** Each table is named `<key>__<stamp>__<comparison>` and labeled
  `validation_file`.
  - Lands: `code: saved.py::table_id`, already there (see "Looks wrong or
    stale": the name also carries a hash)
- **L385-L386.** `compare` checkpoints each comparison in the run folder as it
  finishes, so a stopped `compare` loses at most the comparison in progress.
  - Lands: `code: checkpoints.py` (module docstring), already there
  - Lands: `code: compare.py::compare`, already there
- **L386-L390.** Started again, it resumes on its own under 24 hours ("Resuming
  the unfinished run of ..."); from 24 hours to 7 days it refuses until
  `--resume` or `--restart`; past 7 days only `--restart` works.
  - Lands: `tool: compare.py::_run_folder` ("pass --resume to finish it at that
    moment, or --restart to start a new run")
  - Lands: `code: compare.py::_run_folder`, already there
- **L390-L392.** A plain `compare --comparison <id>` also resumes an unfinished
  run folder at its old moment; `--moment` resumes that moment's unfinished run
  whatever its age.
  - Lands: `code: compare.py::_run_folder`, already there
- **L392-L393.** A comparison whose entry or SQL changed since its checkpoint is
  compared again.
  - Lands: `code: compare.py::compare`, already there
- **L393-L394.** `cost_usd` adds every process's spend.
  - Lands: `code: compare.py::compare`, already there

## Runbook step 6: sort (lines 396 to 519)

- **L396-L397.** `sort <file>` reads the latest run and writes `sort.json`
  beside its `run.json`.
  - Lands: `skill: Step 5 Validate`
  - Lands: `code: sort.py::sort_run`, already there
  - `validate` takes this over
- **L397-L399.** `sort` first names each confirmed comparison never compared,
  stale, or skipped as `<view>: comparison <id> <why>; compare it, then sort.`
  - Lands: `tool: sort.py::sort_run` ("compare it, then sort.")
  - `validate` takes this over
- **L399-L401.** Such a comparison waits: `ask-owner` lists it under "Still with
  the analyst" until it is compared.
  - Lands: `code: sort.py::comparisons_waiting`, already there
  - Lands: `guide: "Still with the analyst"`, already there
- **L401-L404.** `sort` puts every open item (row groups, cell sets, formula
  differences, missing cuts and filters) into one pile; a formula difference can
  sit under row causes, so the check runs on matched rows.
  - Lands: `code: sort.py::suggest`, already there
  - Lands: `code: formula.py` (module docstring), already there
- **L404-L405.** The piles, in order: `map_filters`, `filters_nothing`, `cause`,
  `investigate`, each with its label and evidence.
  - Lands: `code: sort.py::SUGGESTIONS` and `suggest`, already there
  - Lands: `guide: The sort piles`, already there
- **L405-L406.** It lists 25 items per pile; `sort.json` holds them all.
  - Lands: `code: sort.py::batch_lines`, already there
- **L406-L409.** Run `sort` after every `compare`: `explain`, `decide` and
  `ask-owner` read only the sort beside the latest run and refuse one of another
  moment, one missing any open item, or one whose explanation changed since.
  - Lands: `skill: Step 5 Validate`
  - Lands: `tool: sort.py::load_sort` ("run `sort` for <moment> UTC")
  - Lands: `guide: The steps`, already there
  - `validate` takes this over
- **L409-L410.** Items in `investigate` do not block the rest: `decide` writes
  the others and `ask-owner` asks what is ready.
  - Lands: `code: sort.py::checked_sort`, already there
  - Lands: `guide: The sort piles`, already there
- **L412-L414.** `sort`, `decide`, `record-answers` and `reapply` write the
  file's verdicts to `src/cube/validation/verdicts/<key>.json`; commit it with
  the decisions.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: verdicts.py` (module docstring), already there
  - Lands: `guide: The steps`, already there
- **L414-L415.** The verdicts file holds member names, roles, comparison ids,
  call names and fixed reason codes only.
  - Lands: `code: verdicts.py` (module docstring), already there
- **L415-L420.** Verdicts are written only from a production run: the run's fact
  and `also_facts` equal the file's, the file's fact is in the production marts,
  and the run was against production Cube or a `--local-main` run whose recorded
  `cube_source.tree` equals `origin/main`'s (fetched at write time); otherwise
  the reason is printed and verdicts stay.
  - Lands: `code: verdicts.py::from_production` and `not_production`, already
    there
  - Lands: `guide: The steps`, already there
- **L421-L424.** The `sort` must have run on the same Cube as the `compare`
  (`sorted_on`; a `--local-main` sort of main's current tree also serves a
  production run), or every writer leaves the verdicts and names the Cube.
  - Lands: `code: verdicts.py::sorted_elsewhere` and `vouches_now`, already
    there
  - Lands: `guide: The steps`, already there
  - `validate` takes this over
- **L424-L426.** A dev build (`--fact-dataset`, `--keep-also-fact`) or a
  hand-started local Cube neither writes the verdicts file nor marks it stale.
  - Lands: `code: verdicts.py::from_production` and `not_production`, already
    there
- **L426-L428.** A run saved before verdict files existed does not record
  `also_facts`, so its file needs a fresh production `compare` and `sort` before
  verdicts can be written.
  - Lands: `code: verdicts.py::not_production`, already there
  - Lands: `guide: The steps`, already there
  - `validate` takes this over
- **L428-L431.** A production `compare` marks the file stale, a later write
  clears that, a refused write marks it stale; a stale file fails all its
  members, and stderr says so.
  - Lands: `code: verdicts.py::mark_stale`, `mark_compared` and `write`, already
    there
  - Lands: `guide: The steps`, already there
- **L431-L436.** A comparison passes when every difference is settled by
  `deliberate` or `fix_dashboard`; it fails on an unsettled difference,
  `fix_cube`, `fix_source`, an unanswered `domain_owner`, or a cell the formula
  check could not compare, except a cell no rows both sides hold.
  - Lands: `code: verdicts.py` (module docstring and `outcomes`), already there
  - Lands: `guide: The steps`, already there
- **L436-L438.** "The rewrite differs", "a join fans out" and "rows bypass
  `rows`" need a code or config change; every other failure reason clears on
  `compare` or `sort` again, or on a higher `--max-usd` when a cap stopped it.
  - Lands: `guide: The steps` (verdicts paragraphs), to write
- **L438-L441.** A comparison's measure and its `rows.values` columns take its
  outcome: a member fails if any covering comparison fails and passes when all
  pass; dimensions and filters pass only through a passing comparison, else have
  no verdict, never a fail.
  - Lands: `code: verdicts.py::member_verdicts` and `comparison_roles`, already
    there
  - Lands: `guide: The steps`, already there
- **L441-L442.** A member in both roles fails if its measure role fails.
  - Lands: `code: verdicts.py::member_verdicts`, already there
  - Lands: `guide: The steps`, already there
- **L442-L443.** The Asana sync reads the verdicts from `origin/main`, so a
  verdict counts once it merges.
  - Lands: `code: verdicts.py` (module docstring), already there
  - Lands: `guide: The steps`, already there
- **L445.** Nothing goes to the owner as a question without a cause explained
  row by row.
  - Lands: `skill: Step 6 Explain causes`
  - Lands: `code: sort.py` (module docstring), already there
- **L446-L450.** A row group reaches `cause` only through a stored explanation,
  including `--bucket value_differs` and `--bucket dims_differ` (the group's
  columns are Cube's cell, its `d:` columns the dashboard's).
  - Lands: `code: sort.py` (module docstring), already there
  - Lands: `code: explain.py::bucket_rows_sql`, already there
- **L450-L453.** A missing cut or filter reaches `cause` from the workbook
  (`sheet filter <caption>` or `sheet cut`), and rows a `dashboard_filters`
  entry drops reach it from the run's own reconcile as `sheet filter <caption>`.
  - Lands: `code: sort.py::suggest`, already there
  - Lands: `guide: A cause`, already there
- **L453-L454, L528-L529.** A member description, a cell pattern or a trace
  count is a lead, never a cause; member descriptions have not explained a
  missing row.
  - Lands: `skill: Step 6 Explain causes`
  - Lands: `code: sort.py::suggest`, already there
  - Lands: `guide: A cause`, already there
- **L456-L460.** Differing cells close by coverage: a cell is covered when every
  row group with a row in it, under its cut, is in `cause` or decided; a covered
  cell needs no decision, and a cell set closes once every cell is covered.
  - Lands: `code: explain.py::link_cells`, already there
  - Lands: `guide: Decisions`, already there
- **L460.** A cell with a group that is neither in `cause` nor decided stays
  open.
  - Lands: `code: explain.py::link_cells`, already there
- **L460-L462.** A cell whose rows all matched on both sides is a formula
  difference: the 2 sides compute the number differently.
  - Lands: `guide: What a validation checks`, already there
- **L462-L464.** Each comparison's formula cells form one item, `<id>:formula`,
  which reaches `cause` on the run's own evidence ("N differing cells hold no
  unmatched row"), with no explanation file.
  - Lands: `code: sort.py::formula_evidence` and `suggest`, already there
  - Lands: `guide: A formula difference`, already there
- **L464-L466.** Decide a formula item with `formula: true`, usually
  `domain_owner`, and give the comparison `definitions:` so the owner sees both
  formulas.
  - Lands: `skill: Step 7 Decide`
  - Lands: `guide: A formula difference`, already there
- **L470-L473.** The formula check recomputes each differing cell on rows both
  sides matched; a cell that still differs joins `<id>:formula`, whose cause
  then reads "differing cells differ on matched rows", with one count line per
  origin.
  - Lands: `code: formula.py` (module docstring), already there
  - Lands: `code: sort.py::formula_evidence`, already there
  - Lands: `guide: A formula difference`, already there
- **L473-L476.** Its local evidence (terminal and `sort.json`) lists every
  formula cell tagged `(no unmatched row)` or `(filed by the formula check)`;
  the first tag means the cell reached the item without the check.
  - Lands: `code: sort.py::formula_evidence`, already there
- **L476-L477.** The posted evidence holds the masked counts only, never a cell.
  - Lands: `code: sort.py::formula_evidence`, already there
- **L477-L479.** The check is priced with the explanations: the same dry run
  prints `Formula check: N queries, $X (dry run).`, under `--max-usd` and the
  daily cap.
  - Lands: `code: sort.py::sort_run`, already there
  - Lands: `guide: What it costs`, already there
- **L479-L481.** A cell the check cannot check reads
  `formulas not compared: <why>`: it closes by coverage, the owner sees the
  comparison under "Notes", and `sort` and `ask-owner` still run.
  - Lands: `code: sort.py::sort_run`, already there
  - Lands: `guide: "formulas not compared"`, already there
- **L481-L487.** A check that ran is kept and reused unpriced while its result
  stands (including `no rows both sides hold` and
  `the rewrite does not reproduce the run's cells`); it runs again only after a
  new `compare` result or a validator update that changes the check, so a data
  or config cause clears on the next `compare`.
  - Lands: `code: sort.py::sort_run`, already there
  - Lands: `guide: "formulas not compared"`, already there
- **L487-L489.** If that re-run cannot run, the kept verdicts stand and `sort`
  prints
  `Formula check of <id>: kept the stored check; this run fell back: <why>`.
  - Lands: `code: sort.py::sort_run`, already there
- **L490-L491.** Any other reason (a cap, a BigQuery or Cube error) is never
  kept: fix it and `sort` again.
  - Lands: `code: formula.py::ran`, already there
  - Lands: `guide: "formulas not compared"`, already there
- **L491-L494.** `explain`, `decide` and `ask-owner` refuse a sort written
  before the formula check existed, one masked by an older rule (no current
  `posted_version`), or an older validator's `triage.json` with no `sort.json`:
  `sort` again.
  - Lands: `tool: sort.py::load_sort` ("the sort predates the formula check; run
    `sort` for ...")
- **L496-L498.** The trace runs only with `sort --trace`: on a real dashboard it
  takes most of an hour, and explanations close items without it.
  - Lands: `code: cli.py::_parser`, already there (comment on `--trace`)
  - Lands: `guide: What it costs`, already there
- **L498.** Trace only items no explanation has a lead for.
  - Lands: `skill: Step 6 Explain causes`
- **L498-L502.** The trace relaxes each step of the other side's SQL (WHERE and
  HAVING conjuncts, INNER JOINs, required LEFT JOINs, down 5 dbt models) and
  prints "lead: relaxing <step> brings back N of M rows" on each one-sided
  group.
  - Lands: `code: sqlsteps.py` (module docstring), already there
  - Lands: `code: trace.py` (module docstring), already there
  - Lands: `guide: A cause`, already there (the lead's format)
- **L501-L502.** A row in the tables that no single step brings back reads
  "lead: no single step brings it back".
  - Lands: `code: trace.py` (module docstring), already there
- **L502-L505.** A model whose SQL cannot run is skipped with its reason, "not
  traced: <model> skipped (<reason>)", and the trace goes on.
  - Lands: `code: trace.py::trace_run`, already there
- **L505-L507.** A bucket that stops, or ends with rows it could not attribute,
  prints its model chain with why.
  - Lands: `code: trace.py::trace_run`, already there
- **L507-L510.** It prices level 0 first and each later query before it runs,
  under `--max-usd` and the daily cap; a cap, `--trace-max-minutes`
  (default 120) or a failed level-0 dry run stops only that bucket, keeping what
  it found.
  - Lands: `code: trace.py::trace_run`, already there
  - Lands: `guide: What it costs`, already there
- **L510-L512.** It reads `src/dbt/kipptaf/target/prod/manifest.json`
  (`--manifest` for another) and, when compiled SQL is missing, refuses with the
  `dbt compile` command to run from the repository root.
  - Lands: `tool: trace.py::compile_command` ("uv run dbt compile --project-dir
    src/dbt/kipptaf")
  - Lands: `code: trace.py::check_ready`, already there
- **L512-L515.** At 5 models deep a live `sort` can refuse until models 4 and 5
  levels below have compiled SQL: run the printed command in a checkout whose
  dbt code built the tables, once for every view you sort.
  - Lands: `skill: Step 6 Explain causes`
- **L515-L517.** A comparison whose SQL changed since the run, or cannot be
  built today, waits: `sort` names it and leaves its row groups out of the
  trace; `compare` it, then sort again.
  - Lands: `code: sort.py::sort_run`, already there
  - `validate` takes this over
- **L517-L518.** `sort` prints a progress line after each explanation and each
  trace level.
  - Lands: `code: sort.py::sort_run`, already there
- **L518-L519.** Counts are exact in the terminal and `sort.json`; `ask-owner`
  quotes the masked copy (`evidence_posted`).
  - Lands: `code: sort.py::posted_sort`, already there

## Runbook step 6: explaining causes (lines 520 to 714)

- **L521.** Explain causes with the analyst, in short turns, not alone.
  - Lands: `skill: Step 6 Explain causes`
- **L522-L525.** Before any SQL, show the analyst the clusters: the summary's
  buckets, then the `investigate` groups counted by side and by each group-by
  column.
  - Lands: `skill: Step 6 Explain causes`
- **L523-L524.** Near-equal Cube-only and dashboard-only totals mean the grain
  fails to join, not lost rows.
  - Lands: `skill: Step 6 Explain causes`
  - Lands: `guide: new: Explaining a cluster`, to write
- **L526-L528.** Before any SQL, read each doc an item's
  `lead: read docs/models/...` line names, and search open issues
  (`mcp__github__search_issues`).
  - Lands: `skill: Step 6 Explain causes`
  - Lands: `code: sort.py::doc_leads`, already there (what the lead is)
- **L529-L530.** Then read the model SQL along the lineage, both sides.
  - Lands: `skill: Step 6 Explain causes`
- **L531-L534.** For each cluster, first split its rows by which pieces exist on
  the other side in one aggregate query (student, event or other key, only a
  code different), counts only; a whole key missing points straight at a cause.
  - Lands: `skill: Step 6 Explain causes`
- **L535-L537.** Then propose one hypothesis per cluster (its lead, the model
  predicate it names, the one aggregate query that tests it) and run it once the
  analyst agrees.
  - Lands: `skill: Step 6 Explain causes`
- **L537-L538.** Hypothesis queries return counts only; rows stay in BigQuery.
  - Lands: `skill: Rules`
- **L538.** Test each predicate of a `where` alone: one label can hide 2 causes.
  - Lands: `skill: Step 6 Explain causes`
- **L539-L540.** After 2 failed hypotheses on one cluster, or about $0.50 spent,
  stop and ask the analyst for context.
  - Lands: `skill: Step 6 Explain causes`
  - Lands: `guide: What it costs`, already there
- **L541-L543.** An explanation is one query per comparison and bucket that
  reads `{unmatched}` and returns exactly `__row, cause`, one row per unmatched
  row.
  - Lands: `code: explain.py` (module docstring), already there + skill pointer:
    Step 6 Explain causes
- **L543-L547.** `{unmatched}` holds `__row`, `item_key`, `side`, the group-by
  columns, the grain under its Cube names, `__rn` (past 1, a grain the other
  side holds twice), `__moved` and `__d_<col>` (NULL unless that column differs:
  read the dashboard's value as `COALESCE(u.__d_x, u.x)`).
  - Lands: `code: explain.py::unmatched_sql`, already there + skill pointer:
    Step 6 Explain causes
- **L547-L548.** A `CASE` in lineage order names each row's first failing
  predicate, copied literally from the model's SQL.
  - Lands: `skill: Step 6 Explain causes`
  - Lands: `code: explain.py` (module docstring), already there (lineage order)
- **L548-L551.** The cause is ONE `CASE` whose every `THEN` is a quoted cause
  name (no `IF()`, nested `CASE` or column) and which ends in
  `ELSE 'UNEXPLAINED'`, so a later run's rows of a new cause are never filed
  under an old one.
  - Lands: `tool: explain.py::_check_default` ("must end in ELSE 'UNEXPLAINED',
    so a row of a new cause is never filed under an old one")
- **L551-L554.** A row the join misses must fall to `'UNEXPLAINED'` too: test
  the join first (or use `EXISTS`), and join a table at the row's grain, since a
  finer one repeats rows.
  - Lands: `skill: Step 6 Explain causes`
- **L554-L558.** Name each table as dbt compiles it, every part in its own
  backticks; the 2 other forms are refused, and `explain` warns of a table named
  with no project and dataset.
  - Lands: `tool: timetravel.py::as_of` ("write it as dbt compiles it, each part
    in its own backticks")
  - Lands: `tool: explain.py` (warning: "reads <table> with no project and
    dataset")
- **L558-L560.** Tables are read as of the run's moment: the build start, or the
  build end for a table only the Cube side reads, refused if it changed during
  the build.
  - Lands: `code: explain.py::explanation_sql`, already there
- **L560-L562.** On that refusal, read the dbt model the table is built from
  instead: it is read at the build start, the data the build itself read.
  - Lands: `skill: Step 6 Explain causes`
- **L562-L563.** An explanation may open with its own `WITH`.
  - Lands: `code: explain.py` (module docstring), to write
- **L565-L576.** Worked example of an explanation: a `LEFT JOIN` on the record,
  a join-miss branch to `'UNEXPLAINED'`, 2 cause branches, `ELSE 'UNEXPLAINED'`.
  - Lands: `code: explain.py` (module docstring), to write + skill pointer: Step
    6 Explain causes
- **L578-L580.** Run
  `explain <file> --comparison <id> --bucket <...> --sql <draft.sql> --cause C1=dashboard:<plain words> ...`
  through the runner, with a `--cause` for every cause literal the query
  returns.
  - Lands: `skill: Step 6 Explain causes`
  - Lands: `code: cli.py::_parser`, already there (`--cause` help)
- **L580-L583.** `explain` counts the rows itself and refuses a row the
  explanation drops or repeats, a cause that is not the one `CASE`, any column
  but `__row` and `cause`, or a grain or ID column as the cause.
  - Lands: `code: explain.py::check_sql` and `outcomes`, already there
- **L583-L589.** It refuses a literal compared with a column that names or
  reaches a person (student column, `_name`, `_email`, `student_number`,
  `employee_number`, a phone number, a student's or staff member's id, key,
  number or identifier; a thing's id or a band or module number is fine), and an
  ID-like number or email in a comment or string.
  - Lands: `code: explain.py::_identifies` and `check_sql`, already there
  - Lands: `guide: What stays private`, already there
- **L589-L590.** These checks catch the common mistakes, not every one: read the
  explanation yourself.
  - Lands: `skill: Step 6 Explain causes`
- **L590-L591.** `explain` is priced and capped like any query.
  - Lands: `code: explain.py::explain`, already there
- **L591-L594.** It saves the explanation to
  `src/cube/validation/explanations/<key>/<comparison>__<bucket>.sql`, under
  lint opt-outs and its `-- cause <bucket> = <side>: <words>` block.
  - Lands: `code: explain.py::compose` and `explanations_dir`, already there
- **L594-L596.** It moves each fully explained item to `cause`; the rest stay,
  with "explanation <file> leaves N rows unexplained".
  - Lands: `code: explain.py::apply_outcomes`, already there
- **L596-L597.** It links the comparison's cells again and prints each cell left
  open, with why.
  - Lands: `code: explain.py::link_cells` and `explain`, already there
- **L597.** Those open-cell lines are unmasked: keep them out of GitHub.
  - Lands: `skill: Rules`
- **L597-L598.** `--items <ids>` narrows the printout only.
  - Lands: `code: cli.py::_parser`, already there
- **L598-L600, L854-L856.** To edit a saved explanation, copy it to a draft,
  edit the draft and pass `--sql <draft>`; never edit the stored file: `explain`
  refuses a stored file that differs from its `-- saved` line, since the version
  its decisions were made on is gone.
  - Lands: `tool: explain.py::explain` ("put the edit in a draft file and pass
    `--sql <draft>`")
  - Lands: `code: explain.py::explain`, already there
- **L600.** Run `explain` without `--sql` only to re-run a stored explanation
  unchanged.
  - Lands: `code: cli.py::_parser`, already there (`--sql` help)
- **L600-L602.** An explanation reads its comparison's unmatched rows from the
  table `compare` saved, so it never rebuilds both sides.
  - Lands: `code: explain.py::require_saved`, already there
- **L602-L605.** A missing saved table, or one whose labels name another run or
  SQL, refuses and names the next step: `compare --comparison <id> --moment <m>`
  within time travel, `compare --comparison <id>` at a new moment past it.
  - Lands: `tool: explain.py::require_saved` ("Run
    `compare --comparison <id> --moment ...` to save them again")
- **L605-L607.** Editing a comparison's entry after `compare` does the same:
  `compare` again, and only that comparison is compared again.
  - Lands: `tool: explain.py::require_saved` (labels differ: "labelled for
    another run or SQL")
- **L609-L614.** Give each owner cause a count query the owner can run after
  time travel ends: a `-- reproduce <bucket>:` block in the header, counting the
  cause's rows on today's tables with aggregates and their GROUP BY columns
  only, no `{unmatched}` and no time travel.
  - Lands: `skill: Step 6 Explain causes`
  - Lands: `code: explain.py::check_reproduce`, already there + skill pointer:
    Step 6 Explain causes
- **L615-L617.** `explain` refuses a reproduce query that names no cause of the
  explanation, returns a row, a grain or identifying column, or an ID-like
  literal, or fails its dry run, before the explanation runs.
  - Lands: `tool: explain.py::explain` ("the explanation has no cause <b>; name
    a bucket of its `-- cause` block")
  - Lands: `code: explain.py::check_reproduce`, already there
- **L617-L618.** The reproduce block is no part of the explanation's
  fingerprint, so adding one later re-opens nothing.
  - Lands: `code: explain.py::fingerprint`, to write
- **L620-L627.** Worked example of a `-- cause` line and a `-- reproduce C1:`
  block.
  - Lands: `code: explain.py::split_explanation`, to write + skill pointer: Step
    6 Explain causes
- **L629-L631.** Show the analyst the explanation file and the per-cause counts
  `explain` printed, and wait for an OK before the file is kept for commit; on a
  no, delete the file and run `sort` again.
  - Lands: `skill: Step 6 Explain causes`
- **L632-L635.** Explained means `UNEXPLAINED` is 0 for the item and each
  bucket's rule is a literal model predicate, not a paraphrase of a doc; for the
  rows a predicate drops, a second aggregate shows the value.
  - Lands: `skill: Step 6 Explain causes`
- **L637-L642.** Comparisons that differ only in `dims`, `measure` or what
  shapes their cells (same `dashboard_view`, same `rows` grain and values)
  usually reconcile the same rows: explain one, and its explanation also runs on
  the others' groups of that bucket, in `explain` and every `sort`, unless one
  has its own file, which wins even when it fails.
  - Lands: `code: config.py::explanation_key`, already there
  - Lands: `code: explain.py::run_stored`, already there (own file wins even
    when it fails: to write)
- **L643-L646.** A comparison with no file of its own runs every sibling's file
  for that bucket; a row group counts as explained when any one explains all its
  rows, and a group whose rows 2 files split stays in `investigate`.
  - Lands: `code: explain.py::run_stored` and `apply_runs`, already there (the
    split case: to write)
- **L646-L648.** `explain` prints "Also <comparison>: N of M items explained
  (<file>: n, ...)." after pricing every sibling file with its own query under
  one cap check.
  - Lands: `code: explain.py::run_stored`, already there
- **L648-L650.** Each comparison runs the shared explanations on its own rows,
  so a dim whose join drops or repeats rows shows as a refusal there.
  - Lands: `code: config.py::explanation_key`, already there
- **L650-L654.** A shared explanation that reads a column a sibling's
  `{unmatched}` lacks is skipped there before anything is priced, with one line.
  - Lands: `code: explain.py::run_stored` and `missing_columns`, already there
- **L654.** Delete a duplicate explanation file to share one.
  - Lands: `skill: Step 6 Explain causes`
- **L654-L656.** Work cause-first: explain a cause once on the comparison that
  shows it most clearly, let it run on every comparison of that model, then work
  comparison by comparison on what is left.
  - Lands: `skill: Step 6 Explain causes`
- **L658-L661.** Every `sort` re-runs every stored explanation on the new run's
  rows first (`--no-explanations` skips them), then traces only what no
  explanation explains; an item with rows an explanation no longer explains
  returns to `investigate`.
  - Lands: `code: sort.py::sort_run`, already there
- **L661-L663.** `sort` dry-runs every explanation and prints "Explanations: N
  to run, $X (dry run)"; a total over a cap refuses before any runs.
  - Lands: `code: explain.py::run_stored`, already there
- **L663-L665.** An explanation that cannot run prints why and moves nothing;
  the rest still run.
  - Lands: `code: explain.py::run_stored`, already there
- **L665-L668.** Each finished explanation's outcome is kept in
  `sort-progress.json`, so a stopped `sort` reuses them; an edited explanation
  or a changed set of open items runs it again.
  - Lands: `code: explain.py::run_stored`, already there
  - Lands: `code: explain_progress.py` (module docstring), already there
- **L668-L670.** `sort --comparison <id>` (repeatable) runs, traces and prints
  only those comparisons; `sort.json` still holds every item.
  - Lands: `code: sort.py::sort_run`, already there
- **L670-L671.** The explanation files are the durable record: commit them with
  the decisions, in the validation-file commit.
  - Lands: `skill: Step 7 Decide`
- **L671-L672.** Explanation files hold SQL only: no values, no names.
  - Lands: `code: explain.py` (module docstring), already there
  - Lands: `guide: What stays private`, already there
- **L672.** A formatting-only edit to an explanation re-opens nothing.
  - Lands: `code: explain.py::fingerprint`, already there
- **L672-L677.** After a full sort on a current result it prints "No longer
  needed (no rows carry this cause)": a cause decision whose explanation ran and
  gave the cause no row, or whose comparison holds no row group in the bucket a
  readable explanation names the cause for.
  - Lands: `code: sort.py::no_row_causes`, already there
- **L677-L678.** For a `fix_` call it names the task and says to delete the
  decision if the fix shipped; the tool deletes nothing.
  - Lands: `tool: sort.py::no_row_lines` ("if the fix shipped, delete this
    decision")
  - Lands: `skill: Step 7 Decide`
- **L678-L679.** A sheet-filter cause, or one whose explanation could not run or
  stopped naming it, is never listed as no longer needed.
  - Lands: `code: sort.py::no_row_causes`, already there
- **L679-L683.** It prints "Counts moved since the last sort", in the terminal
  and `sort.json` only, only after a full sort; a narrowed sort keeps the last
  full sort's counts, and "no rows, was N" prints only for a cause listed as no
  longer needed.
  - Lands: `code: sort.py::saved_counts` and `count_lines`, already there
- **L684-L686.** Investigate: no explained cause yet; never asked as a question;
  `ask-owner` counts it under "Still with the analyst" and lists it, masked with
  the trace's lead, in the open items' file.
  - Lands: `code: sort.py` (module docstring), already there
  - Lands: `code: report.py::unsettled_detail`, already there
  - Lands: `guide: The sort piles`, already there
- **L687-L690.** Map under `filters:`: once the analyst approves the batch, map
  the field under the comparison's `filters:` instead of recording a decision,
  then run `rebuild-sheet` again on the comparisons it sits on, since the
  rebuild check records the missing field.
  - Lands: `skill: Step 7 Decide`
  - Lands: `guide: The sort piles`, already there
- **L690-L692.** `same field, different coding` is not a map: the codes differ,
  and the item stays where `sort` put it.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: sort.py::value_check`, already there
- **L693-L696.** A sheet filter with no Cube mapping opens its evidence with a
  label; "Cube offers it as `<member>`, unmapped" is a lead: confirm the member
  is the same field, then map it.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: sort.py::Suggestion`, already there
- **L696-L698.** "Workbook-only field: no datasource column behind it" defaults
  to `deliberate`; "Cube has no member: a gap" defaults to `fix_cube`.
  - Lands: `tool: sort.py::batch_lines` (prints "default call: <call>")
  - Lands: `code: sort.py::_filter_label`, already there
- **L698-L699.** A `filters_nothing` item takes its label's default call,
  quoting the evidence; with a candidate member, check it and map it instead.
  - Lands: `skill: Step 7 Decide`
- **L700-L701.** A `cause` item is Deliberate when the explained step is
  intended on that side.
  - Lands: `skill: Step 7 Decide`
- **L702-L704.** A `cause` item is a Known issue when an open GitHub issue names
  the step: the call is the one that issue fixes (`fix_source` or `fix_cube`),
  with the issue as `task`.
  - Lands: `skill: Step 7 Decide`
- **L705-L708.** A `cause` item is Owner when only the owner can settle it
  (which side's rule is intended, which of 2 formulas is right): a
  `domain_owner` decision with an empty `task`, and only these become questions
  in `ask-owner`.
  - Lands: `skill: Step 7 Decide`
  - Lands: `guide: Decisions`, already there (only `domain_owner` becomes a
    question)
- **L710-L711.** `not compared: identifier column` means values were not
  compared, for privacy: never compare them by hand.
  - Lands: `skill: Rules`
  - Lands: `code: sort.py::value_check`, already there
  - Lands: `guide: What a validation checks`, already there
- **L711-L712.** An explained row group is decided on its causes, not its
  school: every group a cause explains shares one decision.
  - Lands: `code: answers.py::approved_decisions`, already there
- **L713-L714.** `CUBE_VALIDATION_CACHE` points every command at another cache,
  such as a copy of a run to rework.
  - Lands: `code: cli.py::CACHE_VAR`, already there

## Runbook step 7: decide (lines 716 to 864)

- **L717-L718.** `deliberate`: the difference is intended; say what the Cube
  member counts in its `description:`, and keep the reasoning in the decision.
  - Lands: `skill: Step 7 Decide`
  - Lands: `guide: Decisions`, already there (the call's meaning)
- **L719-L720.** `fix_dashboard`: the workbook or its view is wrong; task is the
  domain's Asana dashboard-fix task.
  - Lands: `guide: Decisions`, already there
  - Lands: `code: config.py::TASK_KEYS`, already there
- **L721-L722.** `fix_cube`: the Cube model is wrong; task is the domain's
  GitHub Cube-fix issue.
  - Lands: `guide: Decisions`, already there
- **L723-L724.** `fix_source`: the source data is wrong; task is the GitHub
  issue for that data's owner.
  - Lands: `guide: Decisions`, already there
- **L724-L725.** The tool does not read GitHub: when a `fix_source` issue
  closes, run `compare --all` again.
  - Lands: `skill: Step 7 Decide`
- **L726-L727.** `domain_owner`: the owner decides; task is the owner review
  issue, filled in after it is posted.
  - Lands: `code: config.py::CALLS_NEEDING_TASK`, already there
  - Lands: `guide: Decisions`, already there
- **L729-L732.** An issue opened for a call says `Refs #<validate>`, never the
  owner review issue, so cube-builder's Sweep lists it under the validate task.
  - Lands: `skill: Step 7 Decide`
- **L734-L737.** Draft a reason for every item so the analyst edits rather than
  writes: a close quotes the item's `evidence_posted` (masked), never the
  terminal's exact counts, or names the issue.
  - Lands: `skill: Step 7 Decide`
  - Lands: `guide: What stays private`, already there
- **L737-L738.** An owner item's reason names the explained step and the
  question it leaves.
  - Lands: `skill: Step 7 Decide`
- **L738-L740.** Show the analyst one batch, numbered across piles in pile
  order, owner items last; each line has the label, evidence, call and drafted
  reason.
  - Lands: `skill: Step 7 Decide`
- **L740-L742.** On "approve all" or "approve all but 2 and 6", the excluded
  items stay unrecorded until the analyst says where they go.
  - Lands: `skill: Step 7 Decide`
- **L742-L745.** Write the approved items, owner items included, to
  `approved.json` in the session scratchpad: a JSON list of
  `{"id", "call", "reason", "task", "item", "cause", "owner"}`.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: answers.py::approved_decisions`, already there + skill
    pointer: Step 7 Decide
- **L745-L747.** `item` is the sorted item id; `id` is a decision id not already
  in the file (a re-approval keeps the decision's own id); `task` is empty for
  `deliberate` and `domain_owner`.
  - Lands: `code: answers.py::approved_decisions`, already there
- **L747-L749.** `cause` is the cause's words, needed only on an item with
  several causes; give such an item one entry per cause, each with its own call.
  - Lands: `code: answers.py::approved_decisions`, already there
- **L749-L752.** `owner` is `true` only when the call is the owner's, relayed by
  the analyst: `decide` then writes `answer: <the call>` and re-approves in
  place the cause or formula decision the item has, whatever its call.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: answers.py::approved_decisions`, already there
- **L752-L753.** Name a decided formula difference `<comparison>:formula` even
  when the sort no longer lists it.
  - Lands: `code: answers.py::approved_decisions`, already there
- **L753-L754.** `decide` refuses `owner` with `domain_owner`, on a missing cut
  or filter, and on a whole-comparison entry.
  - Lands: `code: answers.py::approved_decisions`, already there
- **L754-L755.** Map items, items in `investigate` and cell sets are not in
  `approved.json`.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: answers.py::approved_decisions`, already there (it refuses the
    latter 2)
- **L755-L758.** `decide <file> <approved.json>`: an explained row group becomes
  one `cause:` decision per cause that has none yet, never a `group:` decision.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: answers.py::approved_decisions`, already there
- **L758-L759.** A cause already decided keeps its decision unless an entry says
  `owner`, so give every entry on one cause the same call.
  - Lands: `code: answers.py::approved_decisions`, already there
- **L759-L760.** An item is decided once every one of its causes is; approving
  it again without `owner` changes nothing.
  - Lands: `code: answers.py::approved_decisions`, already there
- **L760-L766.** A formula item becomes a `formula: true` decision (an entry
  without `owner` on a held one refuses) recording `fingerprints.kinds`,
  `measure`, `sheet` and `definitions`; a cause decision records
  `fingerprints.explanation` only; other items take their key fields from the
  stub; fingerprints come from the latest run and the explanation.
  - Lands: `code: answers.py::approved_decisions`, already there
  - Lands: `code: decisions.py::formula_fingerprints`, already there
- **L766-L768.** Items still in `investigate` wait; `decide` refuses an entry
  whose item is in `investigate`, or one that would close such an item.
  - Lands: `tool: answers.py::approved_decisions` ("is still in `investigate`;
    run `explain`")
- **L768-L770.** `decide` writes the whole batch or nothing, then re-applies
  every decision to the saved run offline, so `ask-owner` reads it with no new
  `compare`.
  - Lands: `code: cli.py::_decide`, already there (whole batch or none; the
    offline re-apply: to write)
- **L770-L771.** After a hand edit to `decisions:`, run `reapply <file>`.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: results.py::reapply`, already there
  - Lands: `guide: The steps`, already there
- **L773-L776.** When the analyst decides a whole comparison is not worth
  explaining, approve
  `{"id", "comparison": "<comparison id>", "call": "deliberate", "reason"}` in
  place of an `item`.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: cli.py::_parser`, already there (`decide` help)
- **L776-L781.** `decide` writes an `all_groups: true` decision with both SQL
  fingerprints; it closes every open row group of the comparison, `investigate`
  ones too, while the fingerprints hold, and groups new data adds while the SQL
  is unchanged; it leaves every group a `group` decision names to that decision.
  - Lands: `code: config.py::Decision.all_groups`, already there
  - Lands: `code: decisions.py::apply`, already there
- **L779-L781.** A stale `group` decision's groups stay open until it is
  re-confirmed, even under a comparison decision.
  - Lands: `code: decisions.py::apply`, already there
- **L781-L782.** A comparison decision closes no cells: a formula difference
  still files, and a cell set closes only by coverage.
  - Lands: `code: config.py::Decision.all_groups`, already there
- **L782-L784.** Use a comparison decision only on the analyst's word, never to
  clear `investigate` faster: its unexplained groups leave "Still with the
  analyst".
  - Lands: `skill: Step 7 Decide`
- **L785-L786.** Only `deliberate` is taken for a comparison decision; to ask
  for a fix or the owner's call, explain and decide the causes.
  - Lands: `tool: config.py::_comparison_decision` ("Decide a cause instead to
    ask for a fix or the owner")
- **L786-L787.** A changed SQL sends a comparison decision to re-confirm:
  approve the same entry under the same id.
  - Lands: `skill: Step 7 Decide`
  - Lands: `guide: Decisions`, already there
- **L787-L789.** One comparison decision per comparison; a cause decision with
  another call on one of its groups refuses.
  - Lands: `code: decisions.py::apply`, already there
  - Lands: `code: sort.py::check_closed`, already there
- **L789-L790.** Never hand-write a comparison decision; the loader refuses one
  that is not `deliberate`, has no reason or lacks a fingerprint.
  - Lands: `skill: Step 7 Decide`
  - Lands: `tool: config.py::_comparison_decision` ("is required; `decide`
    writes it")
- **L792-L795.** Before `ask-owner`, give the file a top-level `tasks:` block,
  `{cube_fix: ..., dashboard_fix: ...}`: `record-answers` takes a `fix_cube` or
  `fix_dashboard` answer's task from it and refuses the comment without it.
  - Lands: `skill: Step 8 Ask the owner`
  - Lands: `code: answers.py::answer_changes`, already there
  - Lands: `code: config.py::TASK_KEYS`, already there
- **L797.** Edit a decision by hand only to change one.
  - Lands: `skill: Step 7 Decide`
- **L797-L799.** A decision's keys: `id` (unique), `comparison`, `group`,
  `call`, `reason`, `task` (required for every `fix_` call), and `fingerprints`
  `{cube, dashboard}` from that comparison's run.
  - Lands: `code: config.py::Decision`, to write (`CALLS_NEEDING_TASK` already
    states the `task` rule)
- **L800.** `task` is an `https://` link or `#<issue>`; the loader refuses other
  text.
  - Lands: `tool: config.py::_task_ref` ("must be an https:// link or #<issue>")
- **L801-L802.** `group` is a mapping: `column` is the Cube member name, and
  `values` are compared as text, quoted exactly.
  - Lands: `code: config.py::Decision.group`, to write
- **L803.** YAML rewrites an unquoted `9.50`, `010` or `no`, so the loader
  refuses one.
  - Lands: `tool: config.py::_decision_values` ("quote it exactly as the sort
    line shows it")
- **L803-L805.** A decision covers its group only while both fingerprints hold;
  do not copy fingerprints from another run.
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: decisions.py` (module docstring), already there
- **L805-L808.** A missing cut or filter takes `missing_cut: <caption>` or
  `missing_filter: <caption>` in place of `group`, with no `comparison` and no
  `fingerprints`, and covers the field across the view.
  - Lands: `code: config.py::Decision.missing_cut`, already there
  - Lands: `tool: config.py::_decision` ("a missing cut or filter belongs to the
    view; drop it")
- **L808-L811.** A formula difference takes `formula: true` in place of `group`,
  with its `comparison` and `fingerprints`; in each run it covers the
  comparison's differing cells with no unmatched row plus the cells the formula
  check filed.
  - Lands: `code: config.py::Decision.formula`, already there
  - Lands: `code: decisions.py::apply`, already there
- **L811-L816.** A formula decision holds while the difference is of a kind it
  covered (`all_rows_matched`, `not_all_rows_matched`), Cube's measure and the
  sheet's formula are unchanged, and its recorded `definitions:` are unchanged.
  - Lands: `code: config.py::FORMULA_KINDS` and `KIND_NAMES`, already there
  - Lands: `code: decisions.py::formula_state`, already there
  - Lands: `guide: A formula difference`, already there
- **L815-L816.** More or fewer cells of a covered kind re-open nothing.
  - Lands: `guide: A formula difference`, already there
- **L816-L817.** A formula decision written before `kinds` holds while both SQL
  fingerprints hold and the difference stays within the kinds it had.
  - Lands: `code: config.py::FORMULA_KINDS` and `MATCHED_ONLY`, already there
  - Lands: `guide: Decisions`, already there
- **L817-L822.** Read a formula decision's state only after a full `sort`, never
  after `compare`: `compare` drops the kept formula check, so until a sort files
  the check's cells again a decision may read "no longer needed"; do not delete
  it on that reading.
  - Lands: `skill: Step 7 Decide`
  - `validate` takes this over
- **L822.** Never edit `kinds` or `matched_only` by hand.
  - Lands: `skill: Step 7 Decide`
- **L823-L824.** The loader refuses a `cells:` decision and every renamed key,
  naming what to write instead.
  - Lands: `tool: config.py::_decision` ("delete this decision; covered cells
    need none") and `RENAMED_KEYS` ("renamed; write it as")
- **L824-L826.** Never hand-write a `group:` decision for an item `sort` holds
  in `investigate`: `decide` and `ask-owner` refuse while one closes such an
  item.
  - Lands: `skill: Step 7 Decide`
  - Lands: `tool: sort.py::checked_sort` ("sort holds in `investigate`; delete
    the decision and run `explain`")
- **L826-L828.** An explained cause takes `cause: {side, label}` in place of
  `group`, `label` being the explanation's words with each ID-shaped number
  written `<n>`; `fingerprints` adds `explanation`.
  - Lands: `code: config.py::Decision.cause`, already there
- **L828-L831.** A cause decision names no group: each `sort` re-runs the
  explanations and marks an item `decided` when every cause has a holding
  decision, so a run never closes one.
  - Lands: `code: sort.py::mark_decided`, already there
  - Lands: `code: decisions.py` (module docstring), already there
- **L831-L832.** A cause decision holds while its explanation still gives its
  cause the same rows; changed SQL alone re-opens nothing.
  - Lands: `code: decisions.py::cause_state`, already there
  - Lands: `guide: Decisions`, already there
- **L832-L834.** A cause decision whose rows an explanation edit moved decides
  nothing until re-approved through `decide`, never by pasting new fingerprints.
  - Lands: `skill: Step 7 Decide`
- **L834-L837.** Re-confirm a cause or formula decision by approving the item
  again in `approved.json` and running `decide`, which rewrites the call,
  reason, task and fingerprints under the decision's own id (a formula decision
  is found by its comparison).
  - Lands: `skill: Step 7 Decide`
  - Lands: `code: answers.py::approved_decisions`, already there
- **L837-L839.** A `domain_owner` re-approval takes the entry's new id (refused
  if the file has it), so the owner's session asks it.
  - Lands: `code: answers.py::approved_decisions`, already there
- **L839.** Nothing is deleted by hand.
  - Lands: `skill: Step 7 Decide`
- **L839-L841.** `answer:` (on a cause or formula decision) says who made the
  call the decision holds; a re-approval drops it and `task` unless the entry
  supplies them (`"owner": true` writes `answer`).
  - Lands: `code: config.py::Decision.answer`, already there
  - Lands: `code: answers.py::approved_decisions`, already there
- **L842-L844.** When the owner's call still stands, mark the entry
  `"owner": true`, or the file stops saying the owner made it and a
  `domain_owner` call is asked again.
  - Lands: `skill: Step 7 Decide`
  - Lands: `guide: Decisions`, already there
- **L844-L845.** A decision on an off comparison is kept and listed under
  "Comparisons off", not to re-confirm.
  - Lands: `code: decisions.py::apply`, already there
  - Lands: `guide: Decisions`, already there
- **L845-L849.** The result's "To re-confirm" line gives the reason and the
  owner's answer it holds; a cause decision whose explanation moved is not
  listed there: its note opens its item's evidence in `sort`.
  - Lands: `code: report.py::_reconfirm_line`, already there (the
    moved-explanation case: to write)
- **L849-L853.** An edit passed as `--sql <draft>` keeps the decisions on each
  cause whose rows it left alone: `explain` runs both versions on the same rows
  and writes `-- unchanged <bucket> since <fingerprint>` for each such cause.
  - Lands: `code: explain.py::unchanged_causes` and `same_rows_sql`, already
    there
- **L853.** Never write or edit the `-- unchanged` or `-- saved` lines by hand.
  - Lands: `skill: Step 6 Explain causes`
- **L856-L857.** When the rows check cannot run, `explain` refuses and saves
  nothing.
  - Lands: `code: explain.py::explain`, to write
- **L857-L859.** Deleting the stored file saves the draft without the check and
  re-opens every decision on it: the analyst approves them again through
  `decide`.
  - Lands: `skill: Step 6 Explain causes`
  - Lands: `code: explain.py::explain`, to write
- **L859.** `decide` writes cause decisions; do not hand-write one.
  - Lands: `skill: Step 7 Decide`
- **L859-L862.** A cause decision and a `group` decision on one group with
  different calls refuse, in `decide`, `reapply` and `ask-owner`, even after the
  `group` decision closed the group.
  - Lands: `code: sort.py::check_closed`, already there
  - Lands: `code: results.py::check_claims`, already there
- **L862-L864.** That check reads the closed groups the latest `sort`
  classified, so run `sort` after `explain` saves a new explanation and before
  the next `decide`.
  - Lands: `skill: Step 7 Decide`
  - Lands: `guide: The steps`, already there

## Runbook step 8: ask the owner (lines 866 to 946)

- **L866-L869.** `ask-owner <files> --domain <domain>` prints the owner review
  issue's body: the numbered questions ready for the owner, each with the
  owner's hand checks, and a link to the questions JSON.
  - Lands: `skill: Step 8 Ask the owner`
  - Lands: `code: review.py::ask_owner`, already there
  - Lands: `guide: The steps`, already there
- **L869-L873.** Items in `investigate` and explained items with no decision are
  counted under "Still with the analyst", one line per comparison and bucket
  (items listed, those left out, row and cell totals masked).
  - Lands: `code: report.py::still_with_analyst`, already there
  - Lands: `guide: "Still with the analyst"`, already there
- **L873-L875.** Comparisons never compared, stale or skipped are listed there,
  except one a comparison decision still decides and whose entry has not changed
  since the run.
  - Lands: `code: sort.py::decided_whole`, already there
  - Lands: `guide: "Still with the analyst"`, already there
- **L875-L877.** What the run did not check (formulas not compared, total rows
  the rebuild check skipped) goes under "Notes", which reads "nothing left to
  explain" when nothing else is open.
  - Lands: `code: report.py::analyst_notes` and `render_review_issue`, already
    there
  - Lands: `guide: "Notes"`, already there
- **L877-L884.** The items one by one go to
  `reviews/<key>-still-with-analyst.md`, which the section links; it is posted,
  so masked, and an item under 10 rows or cells is not listed; the number left
  out shows only when 10 or more, else "fewer than 10", and never a total of all
  items.
  - Lands: `code: report.py::unsettled_detail`, already there
  - Lands: `guide: "Still with the analyst"`, already there (the file and its
    link)
- **L884-L885.** The owner can say if an item looks familiar; they are not
  questions, and `record-answers` never reads them.
  - Lands: `code: answers.py::questions_json`, already there
  - Lands: `guide: "Still with the analyst"`, already there
- **L885-L888.** A decision waiting to be re-confirmed is no question:
  `ask-owner` names those on stderr with their count and ids, pointing to
  `To re-confirm`; re-decide each as step 7 says, then render again.
  - Lands: `tool: review.py::ask_owner` ("to re-confirm, left out of the
    questions ...; see `To re-confirm` in its result")
  - Lands: `skill: Step 8 Ask the owner`
- **L888-L889.** Each comparison's moment shows in the issue; a question's
  moment is the earliest of its comparisons'.
  - Lands: `code: answers.py::questions_json`, already there
- **L889-L894.** `ask-owner` runs twice: the first run writes the JSON (named as
  in L30-L33) and the open items' file (rewritten to "Nothing is with the
  analyst." when an earlier one exists and nothing is open) and stops.
  - Lands: `code: review.py::ask_owner` and `report.py::nothing_unsettled`,
    already there
  - Lands: `guide: The steps`, already there
- **L894-L895.** Commit both files as a validation-file change and push.
  - Lands: `skill: Step 8 Ask the owner`
  - Lands: `tool: review.py::_review_file` ("commit and push it, then run
    `ask-owner` again")
- **L895-L896.** The next run links them at that commit and prints the body; it
  stops again whenever either changed or is not pushed as it stands.
  - Lands: `tool: review.py::_review_file` ("is not committed and pushed as it
    stands")
- **L896-L897.** Both files are masked like the body: read them before
  committing, as git keeps them.
  - Lands: `skill: Step 8 Ask the owner`
- **L897-L898.** A hand check leaves out pinned SQL over 20,000 characters a
  side, giving its lengths.
  - Lands: `code: report.py::without_sql`, already there
  - Lands: `code: answers.py::MAX_POSTED_SQL`, to write (a comment)
- **L898-L902.** A cause question's example cell needs 10+ of the cause's own
  students in that cell and cut, as the explanations counted them; `sort` and
  `explain` keep the counts in `sort.json` (`cause_students`).
  - Lands: `code: answers.py::example_cell`, already there
  - Lands: `code: explain.py::cause_students`, already there
- **L902-L903.** A formula question's example is a formula cell.
  - Lands: `code: answers.py::example_cell`, already there
- **L903-L906.** Each unanswered `domain_owner` cause is one question across the
  comparisons it is explained on, with its words, per comparison the count of
  groups and rows, and the model-doc leads; the owner's answer records onto
  every decision it lists.
  - Lands: `code: report.py::owner_questions`, already there
  - Lands: `code: sort.py::cause_asks`, already there
- **L907-L910.** Every count a question posts, in the issue and the JSON's
  `counts`, is a bound (`10+`, or `<10` under 10, "row groups" even for 1).
  - Lands: `code: report.py::bounded` and `owner_questions`, already there
  - Lands: `guide: What stays private`, already there
- **L910-L912.** Why: an earlier review's "Still with the analyst" file may have
  listed the same groups with small ones withheld, and an exact count less the
  posted ones would pin them.
  - Lands: `guide: What stays private`, to write
- **L912-L913.** Hand checks still show their example cell's values.
  - Lands: `code: answers.py::example_cell`, already there
- **L913-L917.** Every other call is listed under "Also decided (no answer
  needed)", one line per call, reason and task (a cause and its missing sheet
  filter decided alike print once), bounded, and kept out of the JSON so
  `record-answers` never reads one as an answer.
  - Lands: `code: report.py::also_decided`, already there
  - Lands: `guide: Decisions`, already there
- **L917-L920.** A comparison decision lists there as "every open row group of
  `<comparison>`" with its buckets, and a `group` decision with its column,
  never a group's values.
  - Lands: `code: report.py::also_decided`, to write (the wording)
- **L920-L925.** Each cause question gets a folded Reproduce block: each example
  cell as a Cube `load` query, each distinct `-- reproduce` query once (numbered
  only when several; labeled today's data), per explanation file a branch link
  and the `explain` that re-explains it, and the `compare --all` plus `sort`
  after time travel ends.
  - Lands: `code: answers.py::reproduce_json` and `merged_reproduce`, already
    there
- **L925-L926.** Commit and push the explanations before posting, or the link
  finds nothing.
  - Lands: `skill: Step 8 Ask the owner`
- **L926-L930.** When the checks and Reproduce blocks would pass GitHub's
  65,536-character cap, they move into numbered comment files stderr names: post
  the issue, then each file as a comment, in order.
  - Lands: `tool: cli.py::_dispatch` ("After posting the issue, post these as
    comments on it, in order")
  - Lands: `code: report.py::render_review_issue`, already there
  - Lands: `skill: Step 8 Ask the owner`
- **L930-L931.** stderr names any question with no sort evidence: `sort` that
  view and render again before posting.
  - Lands: `tool: review.py::ask_owner` ("no sort evidence; `sort` the view to
    add it")
- **L931-L933.** The footnote promises student and staff identifiers are hidden,
  which holds only if no reason or definition names a person: read them first.
  - Lands: `skill: Rules`
  - Lands: `guide: What stays private`, already there
- **L933-L938.** Show the draft to the analyst, then post it with
  `mcp__github__issue_write` as a new issue per run's questions, a sub-issue
  (`parent_issue_number`) of its wave's issue or of the validate issue when
  there are no waves, titled
  `Validate <dashboard> in Cube: owner review <YYYY-MM-DD>`, with the repo's
  issue template and `Refs #<validate>`.
  - Lands: `skill: Step 8 Ask the owner`
  - Lands: `guide: The steps`, already there (title and parent)
- **L938-L939.** Run cube-builder's Sweep for the validate task before the run
  starts and after it posts.
  - Lands: `skill: Step 8 Ask the owner`
- **L939-L941.** Then write `task: "#<issue>"` into each decision stderr lists;
  filling in a task needs no new `compare`.
  - Lands: `tool: review.py::ask_owner` ("After posting, fill in
    `task: \"#<issue>\"` on:")
  - Lands: `skill: Step 8 Ask the owner`
  - Lands: `code: decisions.py::decisions_fingerprint`, already there (`task` is
    left out of the hash)
- **L941-L942.** As more items settle, render `ask-owner` again and update the
  issue body.
  - Lands: `skill: Step 8 Ask the owner`
- **L942-L944.** Tell the analyst the owner answers in their own Claude Code
  session by saying "walk me through issue #N" (the `cube-validation-answers`
  skill).
  - Lands: `skill: Step 8 Ask the owner`
  - Lands: `guide: The owner's side`, already there
- **L944-L946.** When that session reports the pinned SQL expired, run
  `compare --all`, `sort`, render `ask-owner` again, and update the issue body.
  - Lands: `skill: Step 8 Ask the owner`
  - Lands: `guide: The owner's side`, already there (the expiry)
  - `validate` takes this over

## Runbook step 9: record the answers (lines 947 to 964)

- **L947-L948.** On "pick up the answers on #N", read only the comment the
  analyst names; if none is named, ask which, never take the latest.
  - Lands: `skill: Step 9 Record the answers`
- **L948-L949.** Save its body to a file in the session scratchpad and show the
  analyst its author's login.
  - Lands: `skill: Step 9 Record the answers`
- **L949-L951.** Check its notes for a student's or staff member's name; if one
  is there, the owner rewords it in a new comment.
  - Lands: `skill: Step 9 Record the answers`
- **L951-L954.** Run `record-answers <files> --comment <file> --author <login>`
  without `--yes`, show the analyst the printed changes, and on their
  confirmation run it again with `--yes`.
  - Lands: `skill: Step 9 Record the answers`
  - Lands: `tool: cli.py::_record_answers` ("Nothing written; confirm with the
    analyst, then re-run with --yes.")
- **L954-L955.** It re-applies the decisions to each file's saved run offline; a
  file it prints as "not re-applied" needs `compare`.
  - Lands: `code: cli.py::_reapply_written`, to write
  - Lands: `skill: Step 9 Record the answers`
- **L955-L957.** A refusal refuses the whole comment (stdout ends
  `Nothing written.`; the reason is on stderr).
  - Lands: `code: answers.py::answer_changes` and `AnswerError`, already there
  - Lands: `code: cli.py::_write_or_say_nothing`, already there
- **L957-L958.** On a refusal, tell the analyst why and ask the owner for a
  corrected comment; never edit the saved body to make it pass.
  - Lands: `skill: Step 9 Record the answers`
- **L958-L959.** An owner review issue closes when its answers are recorded.
  - Lands: `skill: Step 9 Record the answers`
  - Lands: `guide: The owner's side`, already there
- **L959-L961.** A wave issue closes once every comparison in it passes or is
  settled and its owner reviews are closed; wave 2 runs in groups as their
  blockers close, so it can hold several owner reviews.
  - Lands: `skill: Step 9 Record the answers`
  - Lands: `guide: The owner's side`, already there
- **L961-L964.** The validate issue closes when every wave issue is closed, or
  with no waves when every comparison passes or is settled: every question has a
  decision, every fix has its issue, PR or Asana task, and nothing is left with
  the analyst.
  - Lands: `skill: Step 9 Record the answers`
  - Lands: `guide: The owner's side`, already there

## Runbook step 10: describe (lines 965 to 978)

- **L965.** Tell Cube's users why a number differs on purpose.
  - Lands: `guide: The steps`, already there
- **L965-L969.** `describe <files>` (no credentials, writes nothing) lists per
  measure every `deliberate` decision, the analyst's or an owner's answer, as
  what differs and its reason, with a draft `meta.ai_context` sentence ("Differs
  from <dashboard> on purpose: ...").
  - Lands: `skill: Step 10 Describe`
  - Lands: `code: describe.py` (module docstring), already there
- **L969-L970.** The MCP chat reads `ai_context`, so an analyst asking why Cube
  does not match the dashboard gets the answer.
  - Lands: `code: describe.py` (module docstring), already there
  - Lands: `guide: The steps`, already there
- **L970-L972.** Show the analyst the draft and reword it with them: plain
  words, no student or staff value, under Cube's 2,000-character cap.
  - Lands: `skill: Step 10 Describe`
  - Lands: `tool: describe.py::render` ("Cube truncates `ai_context` past 2,000.
    Shorten it.")
- **L972-L975.** On a branch of its own off `origin/main`, Read
  `.claude/rules/cube-authoring.md` and add the sentence to the member's
  `ai_context` (the view's, for a note on reading the whole view; a view
  override restates the member's own), keeping any text already there.
  - Lands: `skill: Step 10 Describe`
  - Lands: `tool: describe.py::render` ("Where it goes: the member's
    `meta.ai_context` (or the view's ...), added to any text already there")
- **L976.** `description:` takes the sentence only when it defines the raw
  column.
  - Lands: `tool: describe.py::render` ("`description:` only when the sentence
    is a definition true of the raw column")
- **L976-L978.** Run `uv run pytest tests/cube/`, open the PR
  (`Refs #<validate>`), and merge it with the validation PR or after it.
  - Lands: `skill: Step 10 Describe`

## Renaming an existing validation file (lines 980 to 997)

- **L982-L983.** To give a file named for its view its dashboard key, run the
  rename once, on a branch rebased onto `main`.
  - Lands: `skill: Renaming a validation file`
- **L985-L988.** `git mv` the validation file to
  `src/cube/validation/<key>.yml`, its `explanations/<view>/` folder to
  `explanations/<key>/`, and each `reviews/<view>*` file to the new key's name;
  a review spanning several of one dashboard's files moves to
  `reviews/<dashboard>.json`.
  - Lands: `skill: Renaming a validation file`
- **L989-L990.** Move the run cache with the file:
  `mkdir -p ~/.cache/cube-validation/<key> && mv ~/.cache/cube-validation/<view>/* ~/.cache/cube-validation/<key>/ && rmdir ~/.cache/cube-validation/<view>`.
  - Lands: `skill: Renaming a validation file`
- **L991-L992.** `<key>/` may already exist as cube-builder's working folder,
  and a bare `mv` would nest the view's folder inside it.
  - Lands: `skill: Renaming a validation file`
- **L993.** Commit the moves as a validation-file change, apart from tool
  changes.
  - Lands: `skill: Renaming a validation file`
- **L994-L996.** Run `compare` again before `explain` or `sort`: scratch tables
  saved before the rename carry the old name and label, and their label mismatch
  reads like SQL drift.
  - Lands: `skill: Renaming a validation file`
  - `validate` takes this over
- **L996-L997.** That production `compare` and `sort` also write the key's
  verdict file: commit it.
  - Lands: `skill: Renaming a validation file`

## Gotchas (lines 999 to 1014)

- **L1003-L1005.** Confirm an assumption about which rows a dashboard holds
  ("one source system", "one region") in the data, not by reading SQL: a source
  can carry rows its code never names.
  - Lands: `skill: Step 6 Explain causes`
- **L1006-L1007.** A Cube member's `description:` can drift from its data: check
  the claim before quoting it.
  - Lands: `skill: Step 6 Explain causes`
- **L1008-L1009, L239-L240.** Do not start a `compare` between 8 pm and midnight
  ET on a Saturday: the week a `days_from_week_end` filter reads can shift if
  Tableau Server's clock is not Eastern.
  - Lands: `skill: Step 5 Validate`
  - Lands: `code: config.py::WEEK_END_KEY`, to write (the why)
- **L1010-L1014.** A `% of Total` on a distinct count (`COUNTD`) divides by
  `TOTAL(COUNTD(...))`, which Tableau recomputes over the partition, so a sheet
  query that divides by `sum(n) over (...)` counts an entity at 2 marks twice:
  divide by `count(distinct ...) over (...)` instead.
  - Lands: `skill: Step 3 Write the comparison`
  - Lands: `guide: new: Writing a sheet query`, to write

## Results (lines 1016 to 1029)

- **L1018-L1021.** A measure reads "validated" only when every cell passes and
  nothing is open; otherwise "differs", with its open items; a measure of a
  comparison not compared yet reads "not compared yet".
  - Lands: `skill: Reporting a result`
  - Lands: `guide: What a validation checks`, already there
- **L1022-L1024.** `scope` filters Cube's measure query, not only its rows: a
  scoped comparison checks a narrower number than an unscoped query returns, so
  say so when reporting a scoped measure.
  - Lands: `skill: Reporting a result`
  - Lands: `guide: What a validation checks`, already there
- **L1025-L1027.** A cut no rebuild check's export covered (a parameter cut, or
  one added since the check) is evaluated by the matched sheet query and listed
  under "Cuts to check in the browser".
  - Lands: `code: rebuild.py::rebuild_sheet`, already there (comment on `cuts`)
  - Lands: `code: tableau.py::split_cuts`, already there
  - Lands: `guide: What a validation checks`, already there
- **L1028-L1029.** Sources read as they are now (Google Sheets externals) are
  named in the result; carry that caveat into the owner review issue.
  - Lands: `skill: Reporting a result`
  - Lands: `code: timetravel.py` (module docstring), already there (external
    tables read live)
  - Lands: `guide: What a validation checks`, already there

## Lines that carry no rule

- L1-L8: front matter (name and trigger description; the runbook keeps it,
  rewritten for the new sections)
- L9-L11: blank, title, blank
- L17, L35, L37, L63, L65, L73, L98, L103, L122, L129, L140, L142, L166, L187,
  L195, L273, L278, L300, L309, L364, L380, L395, L411, L444, L455, L469, L495,
  L520, L564, L577, L608, L619, L628, L636, L657, L709, L715, L728, L733, L772,
  L791, L796, L865, L979, L981, L984, L998, L1000, L1002, L1015, L1017: blank
  lines
- L36, L64, L141, L980, L999, L1016: section headings
- L716: lead-in line "7. The calls:"
- L1001: lead-in line "What `read-sheet` cannot check:" (see "Looks wrong or
  stale")

## Could not place

None.

## Looks wrong or stale

- **L173-L174.** The skill says `read-sheet` "refuses a text measure".
  `read_sheet.py::text_measure` returns a blocking line that `read-sheet` prints
  under "Before rebuild-sheet"; nothing raises. Only `rebuild-sheet` refuses
  (`tableau.py::TEXT_MEASURE`, raised in `rebuild.py`). The wording should say
  `read-sheet` lists it as a blocker.
- **L384-L385.** The skill names the scratch table
  `<key>__<stamp>__<comparison>`. `saved.py::table_id` lowercases the name,
  replaces every character outside `[a-z0-9_]` with `_`, and appends
  `_<first 8 hex digits of sha256(comparison id)>`. The label is right
  (`validation_file`).
- **L337-L338.** The skill says both skip reasons tell you to "read the model
  fewer times in one query". The `queryTooLarge` text in `bq.py::_PERMANENT`
  says only "the SQL passes BigQuery's 1024K-character query limit; comparing it
  again will not help". Only the `resourcesExceeded` text mentions "a model read
  too many times".
- **L877-L879.** The skill calls the open items' file
  `reviews/<key>-still-with-analyst.md`. `review.py::still_file` names it after
  the questions JSON, so it is `<dashboard>-` or `<domain>-` when the review
  spans several files (L33-L34 says this correctly).
- **L258-L259.** The skill says the `asana_dashboard` gid has 16 digits.
  `config.py::_asana_gid` checks only that it is all digits, so the skill's
  length is a description, not a check.
- **L18-L26 against code docstrings.** The skill names files for the dashboard
  key. 3 code texts still say `<view>`: the `config.py` module docstring
  (`src/cube/validation/<view>.yml`), the `cli.py` positional help
  (`the validation file, src/cube/validation/<view>.yml`), and the `explain.py`
  module docstring (`explanations/<view>/<comparison>__<bucket>.sql`;
  `explain.py::explanations_dir` correctly says key). These are stale in the
  code, not in the skill.
- **L1001.** The heading "What `read-sheet` cannot check:" covers 4 items, and 2
  of them (the Saturday `compare` window and the `COUNTD` sheet query) are not
  about `read-sheet`. This is not a code disagreement. The runbook should drop
  the heading, and this ledger spreads the items to their own sections.
