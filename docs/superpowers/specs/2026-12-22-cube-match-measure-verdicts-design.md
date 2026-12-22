# cube-match: a verdict for each measure

Issue: [#6983](https://github.com/TEAMSchools/teamster/issues/6983). Builds on
`docs/superpowers/specs/2026-12-17-cube-match-design.md`.

## Intent

Production access will later be gated on validated measures versus measures in
progress. Today cube-match gives 1 verdict per dashboard: 1 failing sheet holds
back every measure on it, and a `--sheet` run records nothing. This change gives
each Cube measure its own verdict, stores it in the Cube YAML so it reaches
`/v1/meta`, and turns the verdict off in the same pull request that changes the
measure's SQL or its mart. Git history of the YAML is the record of verdicts
turning on and off.

Today's goal: ship the mechanism and mark as many Literacy Dashboard measures as
a partial run supports.

## Goals

- 4 states per measure: `pass`, `fail` (numbers differ with no rule explaining
  them), `blocked` (setup is not done), `in_progress` (reset by a change).
- A measure passes only when every sheet that shows it passes, on every
  dashboard that shows it.
- A `--sheet` run records verdicts for the measures it checked.
- Evidence for each verdict: dashboard, sheets, dimensions sliced by, filters
  not sliced, date.
- A change to the measure's compiled SQL or to its mart's `.sql` file fails CI
  until the verdict is reset.
- `asana_sync` reads verdicts from the YAML on `origin/main`.

## Non-goals

- No access gate or warning yet. When the gate comes: a Cube `member_level`
  grant fails the whole query (`You requested hidden member`); it does not strip
  the member (`.claude/rules/cube-authoring.md`, _A field-level grant blocks_).
- Dimensions get no verdict. A dimension is present on a public view or not;
  `asana_sync` already ticks that.
- No per-measure confidence claim. The 95% line stays a statement about the run.
- No reset on upstream (`int_`, `stg_`) model changes; only the mart's own file.

## Anti-goals

- A verdict that reads `pass` after its SQL changed. The CI check exists to make
  this impossible on `main`.
- Student values or cell keys in the YAML or the result file. Counts stay masked
  (`<10`) as today.

## Approaches considered

1. **Verdicts in each dashboard's result file, reset by file hashes read in
   `asana_sync`.** No credentials, but coarse (any edit to a cube file resets
   all its measures), and the verdict never reaches Cube.
2. **Verdicts in the result files, reset by compiled-SQL fingerprints in a
   credentialed `verdicts` command.** Exact, but a change shows nowhere until
   someone runs the command.
3. **Verdicts in the Cube YAML `meta`, reset by a CI check of compiled-SQL and
   mart fingerprints (picked).** The verdict reaches `/v1/meta` and the future
   gate; `src/cube/compile-sql.js` compiles offline, so CI needs no credentials;
   the reset is a committed YAML diff. The user picked it: what Cube serves
   matters more than what Asana shows.

## Design

### Sheet verdict

Each checked sheet gets 1 of `pass`, `fail`, `blocked` from the run's existing
per-sheet counts:

- `blocked` when any of: a `not_checked` entry names the sheet; a formula on it
  is to reconfirm or still `confirmed_on: draft` (the code does not read `draft`
  today; this change adds it); it has no formulas; a rule applied to it is out
  of its expected range or is an `owner_question`; a filter on it drifted from
  its published default; the run stopped before step 4 (rules), so unexplained
  cells are unknown.
- `fail` when any of: unexplained default cells; unexplained filter-value
  differences; a sampled combination on this sheet differs unexplained; served
  numbers differ beyond refresh lag; `_rows_ok` is false; step 6 found
  differences hidden at the student level (`matching_hidden`); a difference is
  explained only by a `cube_fix` or `source_fix` rule, because Cube's number is
  still wrong until that fix ships.
- `pass` otherwise. A difference a `deliberate` or `dashboard_fix` rule explains
  does not stop a pass: Cube's number is the intended one.

Run-wide `not_checked` entries:
`("formulas", "Tableau error: workbook date not read")` blocks every sheet,
because no formula can be shown current. `("sheets", "partial run…")` and
`("sheets", "Tableau error: published sheets not read")` affect only the
dashboard-level `validated` flag.

Filters with no Cube member (`cube_gaps`) do not block. They are listed as "not
sliced" in the evidence.

Combinations are attributed to the sheet they were drawn on. A combination can
fail a sheet; few or none on a sheet does not block it.

### Measure verdict

A sheet shows the measures in its `cube_query.measures`. A skipped sheet has no
Cube query, so it never holds a measure back. For each measure, per dashboard:
`in_progress` until every unskipped sheet showing it has a current entry
(below); then `fail` if any of its sheets fails, else `blocked` if any is
blocked, else `pass`. The measure's overall `state` combines its dashboards the
same way, with `in_progress` ranking between `fail` and `blocked`.

Verdicts add up across `--sheet` runs: a measure on 13 sheets reaches `pass`
over several days of runs. Each sheet entry in the result file keeps its own
check date and the fingerprints it was checked under. An entry whose measure's
fingerprints changed since is not current: it stops counting until that sheet
runs again.

### Stored in the Cube YAML

On the cube measure that backs the view member:

```yaml
meta:
  contains_pii: false
  validation:
    state: pass
    checked_on: 2026-12-22
    dashboards:
      lit_dashboard: pass
    sql_fingerprints:
      student_assessment_expectations_view: 3f9a0c1d2e4b5a69
    mart_fingerprint: 81c2...
```

- `sql_fingerprints` is keyed by the view the dashboard queried, because
  compiling needs a public view member.
- `mart_fingerprint` is the git blob hash of the `.sql` file of the mart the
  cube's `sql_table` names (`kipptaf_marts.<model>` → `<model>.sql` under
  `src/dbt/kipptaf/models/marts/`).
- Both fingerprints are computed with `compile-sql.js` and a fixed security
  context, the same way in cube-match and in CI, so a Cube Cloud version
  difference cannot fake a change.
- Fingerprints describe `origin/main`. The writer refuses to write when the
  checkout's `src/cube/model/` or the measure's mart `.sql` differs from
  `origin/main`, so a `pass` is never recorded against SQL the run did not test.
  Known risk, not guarded: a run right after a merge, before Cube Cloud has
  deployed it, tests the old SQL under the new fingerprint.
- The writer's round trip must leave the YAML unchanged outside the `validation`
  block; a test checks it. A default ruamel dump reformats a whole file (it
  re-indented all of `lit_dashboard.yml` in a trial).
- A `--sheet` or full production run updates only its own dashboard's entry and
  recomputes `state`; other dashboards' entries stay.
- A measure with a view override (`- name: <member>` with `meta:`) gets the same
  `validation` block in the override, because an override replaces the whole
  `meta` in that view. A schema test checks the copies agree.
- Written with ruamel round-trip, as `scripts/sync_cube_descriptions.py` does,
  so comments and layout survive.
- Only a run with `target: production` and production's `cube_host` writes
  verdicts.

### Evidence in the result file

`src/cube/match/results/<dashboard>.json` gains a `measures` block: per measure,
its verdict on this dashboard and, per sheet, the sheet verdict, the dimensions
sliced by (cube query dimensions plus every filter with a Cube member), the
filters not sliced, and a reason code for `blocked` or `fail`. A `--sheet` run
now writes the result file, merging into the existing one: it replaces the
entries for sheets it checked and keeps the rest. The dashboard-level
`validated` flag stays for old readers and stays false after a partial run.

### Reset

- A test in `tests/cube/test_cube_schema.py` recomputes both fingerprints for
  every measure whose `state` is `pass`, `fail` or `blocked`, and fails naming
  the measure when either changed.
- `uv run python -m scripts.cube_match reset` (offline) sets each stale
  measure's `state: in_progress`, keeps its `dashboards` and `checked_on`, and
  refreshes nothing else. The author commits that diff with the SQL change.
- `.github/workflows/cube-model-check.yaml` adds
  `src/dbt/kipptaf/models/marts/**/*.sql` to its `paths`, so a mart change runs
  the check.

### Asana

`asana_sync` reads `meta.validation` from the cube and view YAML on
`origin/main`, maps each row's `<view>.<member>` to its cube measure, and tags a
measure row `validated` when every measure it names has `state: pass`. It
removes `validated` from dimension rows. Result files stop deciding the tag.

### Rules and docs

- `.claude/rules/cube-authoring.md`: `validation` becomes the second allowed
  `meta` key besides `ai_context`, written only by cube-match.
- `cube-match` skill: a run's end now names the measures that changed state.
  _Setup_ step 3 and _A run_ step 2 bring formula pairs to the analyst sorted
  into 3 groups: same rule with nothing open (confirmed together); different,
  with a recorded decision covering it (waits for its fix or becomes a rule);
  unsure or uncovered (asked 1 at a time, or sent to the owner). Confirming is
  part of every setup and build, never a separate pass.
- `cube-builder` skill: _Build_ step 8 ("A partial run never validates and
  writes no result file") and _Close-out_ step 2 (the sync reads result files)
  change to per-measure verdicts in the YAML: the production `--sheet` check
  after a build PR merges writes verdicts, so measures turn on as builds land.
  _Build_ step 5 brings the new entry's formula pairs sorted the same way.
- `scripts/CLAUDE.md`: update the `asana_sync.py` and `cube_match/` rows.

## Constraints

- BigQuery spend: $10 a day; 8 sheets cost about $2.40.
- Only the user runs `asana_sync`, against `origin/main`.
- The credentialed runner `/workspaces/teamster/tests/test_zz_cube_match_*.py`
  is never committed.
- No student values on GitHub or Asana.

## Order of work

1. Sheet and measure verdicts, the result file `measures` block, `--sheet` runs
   writing results.
2. The YAML writer, fingerprints, the CI check and `reset`.
3. A production `--sheet` run on the Literacy Dashboard that marks measures. It
   needs `lit_dashboard.yml`, which lives only on #6962's branch, so this branch
   merges into #6962's branch and the run happens there; nothing is stacked. 16
   of its 35 formula pairs were confirmed on 2026-12-22; 8 more need their Cube
   side moved to #6974's members first; 11 wait on #6950 and 1 pending owner
   approval.
4. `asana_sync` reader. May ship in a second pull request.

## Left to the builder

- How `reset` finds stale measures without duplicating the test's code.
- The fixed security context for fingerprints (any group that sees the views).
- Reason codes for `blocked` and `fail`.

## Revision 2026-12-22: no default tracking, Missing in Cube, check by measure

The first Literacy pass showed every sheet blocked by filters with no recorded
default: on each sheet, the "not checked" count equaled its unrecorded filters
(BAN 1: 14 of 14). Rechecking everything after each such change is the main pain
of validation. 3 changes, approved by the user:

1. **No default tracking.** Cube never opens on a dashboard default, so a
   default proves nothing about a measure or the dashboard.
   `freshness.filter_drift` and its `not_checked` entries go away. A filter's
   `values` in the dashboard file become an optional starting slice the analyst
   chooses. A filter with no `values` starts at every value, except the
   `year_filter`, which starts at the current academic year (July 1 starts a
   year) to keep year pruning. A published filter the file does not list blocks
   nothing; it is listed as Missing in Cube.
2. **Missing in Cube.** A filter the dashboard offers with no Cube member is
   named "Missing in Cube" everywhere: the report line, the result key
   `missing_in_cube` (replacing `cube_gaps` and "not sliced"), and `status`. It
   never blocks a measure. A filter Cube deliberately will not have carries
   `missing_in_cube: not_needed` and a `reason` in the dashboard file and drops
   off the list.
3. **Check by measure, skip what is done.** `check --measure <view.member>` runs
   exactly the unskipped sheets that show it. `check --pending` runs only sheets
   with no current entry, and combines with `--measure`. `status <file>`
   (offline, no BigQuery) prints per measure its state, sheets done out of
   total, reason codes and the sheets still to run, then each Missing in Cube
   filter once per dashboard with the sheets that need it.

## Revision 2026-12-22: final review

- `reset` sets every dashboard's entry in `dashboards` to `in_progress`, not
  only `state`: every dashboard's verdict rested on the changed SQL, so a rerun
  of one dashboard must not bring back another's old pass.
- The writer's comparison with `origin/main` sets `meta.validation` aside, so
  later runs in the same checkout still write; an untracked model file counts as
  a change.
- Any error while checking formulas blocks every sheet, not only an unread
  workbook date.

## Revision 2026-12-22: claude-review on #6984

- A sheet is `blocked` unless the run reached step 7: steps 5 and 6 drill the
  students behind cells, so a run that stops before them leaves student-level
  differences unchecked.
- A partial run keeps the last full run's dashboard-level summary in the result
  file and adds only its sheet entries.
- A cube measure reached through 2 views on 1 dashboard takes the worse of the 2
  verdicts there.
- The year filter starts at dbt's `current_academic_year` var, the year the
  marts hold, falling back to the July 1 rule.
- Only a run whose Cube host is production's writes verdicts.
