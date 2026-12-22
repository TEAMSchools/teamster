---
name: cube-match
description:
  'Use when checking that Cube matches a Tableau dashboard: "does Cube match
  <dashboard>", "validate <dashboard> in Cube", "run cube-match on <dashboard>",
  setting up a dashboard file in src/cube/match/, reading a cube-match report,
  or turning a difference into a rule.'
---

# cube-match

cube-match shows that Cube matches a Tableau dashboard, in under 15 minutes per
run. Design: `docs/superpowers/specs/2026-12-17-cube-match-design.md`. Code:
`scripts/cube_match/`. One file per dashboard: `src/cube/match/<dashboard>.yml`.

## What "validated" means

1. **Every formula matched.** Each number's dashboard definition (the workbook
   calculation and the dbt SQL under it) and its Cube member express the same
   rule, or a rule records the difference.
2. **The data matches.** Every default cell and every value of every mapped
   filter matches exactly at the decimals the sheet displays; the numbers Cube
   serves match its logic; and 60 sampled two-filter combinations show no
   unexplained difference: "At 95% confidence, fewer than 5% of two-filter
   combinations of 10 or more students differ."

One unexplained difference anywhere means not validated until it is fixed or a
rule explains it.

## A verdict per measure

Each Cube measure gets its own verdict, written into its Cube YAML as
`meta.validation` by every production `check`, whole or `--sheet`
(`scripts/cube_match/verdicts.py` has the rules):

- A sheet is `fail` when a number differs unexplained, or differs only where a
  `cube_fix` or `source_fix` rule explains it (Cube is still wrong); `blocked`
  when setup is not done (a draft or stale formula, an open owner question);
  else `pass`.
- A measure takes the worst verdict of the unskipped sheets that show it, on
  every dashboard, and stays `in_progress` until each of those sheets has a
  current entry in the result file.
- An entry stays current until the measure's compiled SQL or its mart's `.sql`
  changes, so a measure is never rechecked for nothing. That change fails CI
  until `reset` sets the verdict back to `in_progress`. A new, removed or
  reworded rule on a sheet also makes its entry pending, so the next
  `check --pending` reruns it.

## Rules for you

- Bring judgment calls to the analyst as plain questions, one at a time: "every
  rate at KURA is 2 points low; the drill shows 12 students only on the
  dashboard, all self-contained. Deliberate, or a dashboard fix?" Never open a
  pull request per decision.
- Report rows, drill samples and cluster labels stay in the terminal. Anything
  posted to GitHub or Asana is aggregate, with counts under 10 written `<10`.
- Nothing committed names a person or holds an email. The owner is a role.
- Tableau writes go to the `TEMP-CB` project only; `setup` does that itself.
- A run never refuses: it ends in a report. Fix what the report names; do not
  add a new check for a one-off case.

## Running a command

`workbook` and `publish` need no credentials:
`uv run python -m scripts.cube_match <command> ...` from the checkout.

`members`, `setup` and `check` need Tableau and `CUBE_API_SECRET`, which load
only through the pytest secrets fixture in the main checkout. Write a throwaway
runner `/workspaces/teamster/tests/test_zz_cube_match_<dashboard>.py`, run it
from `/workspaces/teamster` with
`uv run --project <worktree> pytest tests/test_zz_cube_match_<dashboard>.py -s --tb=short -p no:cacheprovider`,
and delete it after:

```python
import importlib.util
import sys

PKG = "<worktree>/scripts/cube_match"


def test_cube_match(monkeypatch):
    monkeypatch.setenv("CUBE_REST_URL", "<Cube Cloud REST base ending /cubejs-api/v1>")
    monkeypatch.setenv("CUBE_MATCH_EMAIL", "<a viewer with network-wide access>")
    spec = importlib.util.spec_from_file_location(
        "cube_match", f"{PKG}/__init__.py", submodule_search_locations=[PKG]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["cube_match"] = module
    spec.loader.exec_module(module)
    from cube_match import cli

    assert cli.main(["check", "<worktree>/src/cube/match/<dashboard>.yml"]) == 0
```

Never commit the runner: it holds the URL and the viewer's email. For a branch,
add
`"--target", "<branch>", "--cube-url", "http://localhost:<port>/cubejs-api/v1"`
with a local Cube started from the branch (the `cube-ops` skill shows how).

## Setup (once per sheet; again when the workbook changes)

1. Find the dashboard's workbook id on its exposure in
   `src/dbt/kipptaf/models/exposures/tableau.yml`. Download the workbook through
   the runner (`cli.make_tableau().download("<id>")`, written to the session
   scratchpad), then run `workbook <twb>` to list the published sheets, their
   filters, parameters and calculations.
2. Copy the builder's sheet map (sheet, measure, Cube view) from the dashboard's
   build issue. Each published sheet becomes a `sheets:` entry, or a skip with a
   one-line reason, under its exact published name (trailing spaces included).
   `check` names every published sheet the file does not list, and any such
   sheet blocks validated.
3. For each sheet, draft with the analyst:
   - `sql`: the dashboard side at the sheet's grain over its `rpt_tableau__*`
     source, returning `keys` plus `value`, with the `{where}` and `{dims}`
     slots (see `compare.py`'s docstring). It holds only the sheet's fixed
     logic; a filter's starting slice goes on the filter, never in `sql` or
     `cube_query`, so a run can reach every other value;
   - `cube_query`, `keys` (one per Cube dimension, same order), `decimals`,
     `percent`, and `export_names` (each key's and the value's export header);
   - `filters`: every sheet filter, its dashboard column, its Cube member (or
     none), and optional `values`: the slice every check starts from, chosen by
     the analyst, not a copy of Tableau's default. With none, a filter starts at
     every value, except the `year_filter`, which starts at the current academic
     year. A filter Cube deliberately lacks gets `missing_in_cube: not_needed`
     and a `reason`;
   - `rows_sql`, `student_column`, `cube_rows_query` and `student_member`: the
     students behind each cell (`rules.py`'s docstring has the column names);
   - `formulas`: each number's two definitions in plain words, confirmed by the
     analyst (bring them sorted, below), with the workbook's last-published time
     and each Cube member it uses under `member_fingerprints`, first with an
     empty value, and an empty `workbook_fingerprint`: the first `check` lists
     the formula to reconfirm and prints both fingerprints to copy in. Once
     recorded, a republish asks again only for sheets whose own calculations
     changed.
   - Parameters: a workbook parameter that changes the number (a start or end
     window) gets one sheet entry per value that matters, named for it ("Growth
     by School (BOY to MOY)"), each with its own `sql` and `cube_query`,
     `parameters` set to that value, and `worksheet` set to the Tableau
     worksheet they share. Runs never vary parameters.
   - `zero_is_blank: true` on a count sheet where Tableau shows no mark for 0,
     so Cube's 0 against a blank cell reads as a match. Never on a rate: a blank
     rate has no denominator, which is not 0%.
4. Set the file's top-level keys once per dashboard:
   - `raw_members`: per Cube view, a member that is never null and that no
     rollup holds, such as the view's primary key. A check filters on it to keep
     Cube off its rollups; without it, every sheet on a view with a matching
     rollup reads "not checked: Cube used a rollup". A member that can be null
     quietly drops those rows from Cube's side.
   - `prune` and `year_filter`: the facts a run may limit to one academic year
     (`{table, column}`) and the filter caption that holds the year. Add a fact
     only after a run's pruning guard shows the limit changes no default cell.
5. Run `setup`. A sheet whose SQL does not reproduce an export needs its SQL
   fixed; that is a mapping problem, not a Cube finding.

**Bring formula pairs sorted, never one by one cold.** Check each pair against
the Cube measure's YAML, the workbook calculation and the dashboard's decisions
task, then bring 3 groups: same rule with nothing open (the analyst confirms the
group at once and `confirmed_on` gets the date); different, with a recorded
decision covering it (it waits for that fix to ship, or becomes a rule); unsure
or uncovered (1 question at a time, or an owner question). Confirming is part of
every setup and build, never a separate pass.

## A run

1. Run `status <file>` (offline, no BigQuery): each measure's verdict, sheets
   done out of total, reason codes, the sheets still to run, and each Missing in
   Cube filter once. Then run `check --pending` (only sheets with no current
   verdict, leaving out sheets whose formulas are still `draft`), or
   `check --measure <view.member>` for 1 measure's sheets. Name sheets with
   `--sheet` to leave out ones you know will still fail. A full `check` is for
   the dashboard-level `validated` flag only. Read the report with the analyst.
2. **Formulas to reconfirm:** bring them sorted (_Setup_), and update each
   `confirmed_on`, `workbook_published`, `member_fingerprints` and
   `workbook_fingerprint` from the fingerprints the report prints. A known
   dashboard bug does not make a pair stale; only a change to the sheet's own
   calculations or the Cube member's SQL does.
3. **Default cells and filters:** "Missing in Cube: X" lines are a filter the
   dashboard offers with no Cube member: a builder task (a "needs cube" row), or
   `missing_in_cube: not_needed` with a reason when the analyst decides Cube
   will not have it. They never block a measure.
4. **Unexplained clusters:** one cluster at a time, with the drill counts and
   sample. Find the cause in the dbt SQL on both sides, then draft a rule.
5. **Served numbers:** a gap the rollup's refresh lag explains is noted; any
   other gap is a Cube finding.

## Rules

A rule is a plain sentence, which side is higher, a `students` query returning
the column `student` (the students it covers), an expected range, a kind
(`deliberate`, `dashboard_fix`, `cube_fix`, `source_fix`, `owner_question`) and
a task link unless deliberate. A cell is explained when every student behind its
difference is covered on the side the rule names: a `higher: dashboard` rule
covers students only the dashboard counts (or counts differently), never
students only Cube counts. A judgment that cannot be written as a `students`
query stays an open question. Draft each rule; the analyst says yes, edits it,
or picks another kind. Set the expected range from the measured count, with a
margin.

## Owner questions

An `owner_question` rule goes to the dashboard's domain owner (`owner_role`) as
an Asana approval subtask under the dashboard's decisions task: line 1 the rule
in plain words and the proposed answer, line 2 starting `Rule <id>`. Ask the
analyst who in that role approves. Show the analyst the subtask before creating
it. When the answer comes back, update the rule's kind in the next session.

## End of a session

1. One pull request with the dashboard file and, for a production run, its
   result file (`src/cube/match/results/<dashboard>.json`) and the Cube YAML
   files whose `meta.validation` it wrote, `Refs` the dashboard's validate
   issue. The analyst merges it; the verdicts reach `/v1/meta` and Asana from
   `main`.
2. After it merges, run `publish`: it writes `docs/cube-match/<dashboard>.md`
   (add it to `docs/cube-match/index.md`), prints `ai_context` drafts for the
   deliberate rules, and prints the Asana update. The `ai_context` text ships in
   its own pull request, following `.claude/rules/cube-authoring.md`.
