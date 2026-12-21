# cube-match: show that Cube matches a dashboard

Refs #6859. Replaces the validator in `scripts/cube_validation/` (Refs #6415,
#6849).

## Why

Stakeholders will trust Cube only if it matches the Tableau dashboards they
already use. The current validator proves that, but it is too slow and too
fragile to hand to other analysts:

- A full DDI run took 3.5 hours, longer than the 2 to 3 hours between warehouse
  builds, so runs went stale before they finished.
- It pinned both sides to one warehouse build with time travel, checked that
  tables held still, replayed view definitions, and fingerprinted the Cube code.
  Each broke when the warehouse moved, and any Cube merge voided every verdict.
- Decisions were tied to groups of student rows, so they reopened whenever data
  changed, and each decision needed a pull request.
- Analysts hit hard stops they could not get past without the lead.

The old validator's value came from finding logic differences: dashboard bugs,
missing Cube measures, and policy questions for a domain owner. cube-match keeps
that and drops the machinery around exact timing.

## What "validated" means

A dashboard is validated when both of these hold:

1. **Every formula matched.** For each number the dashboard shows, its
   definition (the Tableau calculation and the dbt SQL under it) and Cube's
   member express the same rule, or the difference is a recorded rule. This part
   is all-or-nothing, with no sampling.
2. **The data matches, to a confidence interval.**
   - Every cell of every published sheet, in its published default state,
     matches exactly at the decimals the sheet displays.
   - Every value of every mapped filter, checked one filter at a time, matches
     the same way.
   - 60 sampled filter combinations show no unexplained difference, which
     supports "at 95% confidence, fewer than 5% of filter combinations of 10 or
     more students differ".
   - The default cells Cube actually serves (through its API, rollups included)
     match the logic check.
   - Differences a recorded rule explains do not count against any check.

One unexplained difference anywhere means the dashboard is not validated until
the difference is fixed or a rule explains it. The rerun then draws a fresh
sample.

Analysts and stakeholders read it as: the formulas are matched, and the data on
the dashboard matches the data in Cube, to a stated confidence.

## Goals

- A run checks one dashboard end to end in under 15 minutes.
- Any analyst can finish a run with Claude, with no hard stops: every run ends
  in a report of what matched, what differs, and what was not checked and why.
- Judgment calls happen in conversation. A session's decisions are saved in one
  pull request at the end of the session.
- The same sheet check runs before a merge (against a local Cube on a branch, or
  a dev dbt build) and after it (against production). It is a command the
  analyst runs, not CI.
- Results reach stakeholders in Cube's own descriptions, in the Asana dashboard
  task, and on a published docs page per dashboard.
- It works for any domain: assessments today, Operations, Culture, HR and others
  later.

## Non-goals

- Builder v2. The `cube-builder` skill, including its pre-merge check on builder
  PRs, keeps running on the old commands until its own spec moves it onto
  cube-match's shared tools.
- Updating `scripts/asana_sync.py` to read cube-match results; that rides with
  builder v2.
- Removing the old validator, its tests, its 2 skills and its guides. One later
  pull request does that, after builder v2.
- A scheduled daily check ("matched 23 days running"). A later add-on; see
  Approaches.
- Migrating old validation files. cube-match starts each dashboard fresh; the
  old files are read for ideas only.

## Anti-goals

These would make it a failure even if it technically works:

- **Bloat creeping back.** If setting up a sheet needs the old tool's apparatus
  (shelves, cuts, rebuild checks, fingerprints), or a run needs a new refusal
  for every edge case, the design has failed. A new edge case becomes a line in
  the report or a question for the analyst, not a new mechanism.
- **Waiting on time.** No step waits for a later warehouse build, pins a build,
  or reads with time travel.
- **A claim nobody can check.** The confidence line and "formulas matched" must
  rest on queries the run actually ran, not on prose.
- **Leaking student data.** Row-level values never reach git, GitHub, Asana or
  the docs page.
- **Anything of the old validator surviving.** No imports from, copies of, or
  edits to `scripts/cube_validation/`, `src/cube/validation/`, or the
  `cube-validation` and `cube-validation-answers` skills.

## Constraints

- **Snapshot.** BigQuery reads every table as of the moment a query starts
  (snapshot isolation). Running Cube's compiled SQL and the dashboard's SQL in
  one query makes both sides read the same data. A dbt build caught mid-write
  can still leave 2 tables seconds apart; the check reads the last-modified time
  of each table it touches, and reruns once if any changed in the last few
  minutes. It never waits for a build.
- **Tableau publishes dashboards, not worksheets.** Exporting a dashboard view
  returns only its first sheet. Exporting any sheet needs a copy of the workbook
  with that sheet unhidden, published to the `TEMP-CB` project. Tableau writes
  go to `TEMP-CB` only.
- **Credentials.** Tableau and the Cube API secret load only through the pytest
  secrets fixture in the main checkout. Credentialed commands run through a
  throwaway runner there, as the old validator's commands did.
- **Privacy.** Student-level output stays on the analyst's machine and in the
  session. Anything committed or posted is aggregate, with counts under 10
  masked as `<10`. Nothing committed names a person or holds an email; owners
  are named by role.
- **Runs never export from Tableau.** A run reads only the workbook's
  last-published date. Exports happen at setup, where the Tableau token shared
  with Dagster's refreshes can end a sign-in: an export retries once with a new
  sign-in, then setup reports the sheet as not set up.
- **Identity.** Cube compiles as a viewer with network-wide access, so no
  row-level filter narrows either side.
- **Cost.** A dashboard run should cost well under $1 of BigQuery. The BAN 1
  check in the experiment billed 2.6 GB (about 2 cents).

## Approaches

Three ways were considered:

1. **A thin toolkit, with the judgment in the skill (picked).** A small Python
   package does the repeatable work (reading workbooks, compiling Cube, running
   the one-query checks, sampling, publishing). Claude writes each sheet's SQL
   and the rules with the analyst in conversation. Runs come out the same every
   time, which is what makes the confidence line mean something, and analysts
   other than the lead get the same result.
2. **Skill only, no package.** Claude does every step with the Cube, BigQuery
   and Tableau connectors. The least code, but each session runs a little
   differently, the BigQuery connector caps results at 3,000 rows silently, and
   the Tableau connector exports only published views. Rejected: a "validated"
   claim would rest on how carefully a session followed the text.
3. **Checks inside dbt, on a schedule.** Each sheet becomes a dbt test comparing
   the dashboard SQL to Cube's compiled SQL after every build. It ties Cube's
   compiled SQL into dbt and does not help setup or decisions. Kept as a later
   add-on to approach 1 for a daily match signal.

## How it works

### The dashboard file

One YAML file per dashboard, `src/cube/match/<dashboard>.yml`, holds 3 things:

- **Header:** the workbook, the Cube views it reads, the domain owner's role
  (for example `Teaching & Learning`), and the Asana dashboard task.
- **Sheets:** per published sheet, the measure, the Cube query (measures,
  dimensions, filters), the sheet's SQL over its `rpt_tableau__*` source at the
  sheet's grain, the displayed decimals, and the filter map (sheet filter to
  dashboard column to Cube member, or "no Cube member"). A sheet left out gets
  one line saying why. Aim: about 15 lines per sheet; the experiment's 2 sheets
  needed 12 to 15.
- **Formulas:** per number, the dashboard's definition and Cube's member in
  plain words, as the analyst confirmed them at setup, with what setup saw: the
  workbook's last-published date and the text of each Cube member used (its
  `sql` and filters, from Cube's model list).
- **Rules:** each judgment call (below).

The builder's sheet map (sheet, measure, Cube view), copied by Claude from the
build issue at setup, is the starting point for the sheets section, so nothing
is mapped twice.

### Setup (once per sheet, again when the workbook changes)

1. Read the workbook offline: sheets, filters, parameters, fields and
   calculations.
2. Claude drafts each sheet's SQL, its Cube query, and the plain-words pair of
   definitions for each number; the analyst confirms them.
3. Publish one `TEMP-CB` copy of the workbook with the sheets unhidden, and
   export each sheet in its default state plus 2 or 3 non-default filter values.
4. Check that the sheet's SQL reproduces each export. This catches Tableau
   calculations that ignore filters on purpose (FIXED level-of-detail), which a
   plain WHERE clause would get wrong. A mismatch here is a mapping problem to
   fix in the sheet's SQL, not a Cube finding.

Setup time does not count against the 15-minute run.

### A run

Against production, or a local Cube on a branch, or a dev dbt build:

0. **Formulas still current.** Compare the workbook's last-published date and
   the text of each Cube member against what setup recorded. A formula whose
   inputs changed is marked "to reconfirm" and listed in the report; the run
   goes on. An unrelated Cube change touches nothing.
1. **Default cells.** For each sheet: compile the Cube query, then run one
   BigQuery query with the dashboard SQL and Cube's SQL joined on the sheet's
   dimensions. Compare every cell at the displayed decimals. Cube's SQL is
   compiled without rollups, so it is plain BigQuery SQL.
   - **Served numbers.** Fetch the same default cells through Cube's API, the
     way stakeholders get them, rollups included, and compare them with the
     logic result. A gap is reported as "served differs from logic", with the
     rollup's last refresh time. A gap the rollup's refresh lag explains (the
     rollup refreshed before the fact table last changed) is noted, not counted
     against validation; any other gap counts.
2. **Each filter.** For each mapped filter, the same query grouped by the
   filter's column, so every value is checked at once. Check each filter once
   per measure and Cube view, not once per sheet. Unmapped filters go in the
   report as "Cube can't filter by X".
3. **Combinations.** A combination is one sheet with a set of values for its own
   mapped filters and parameters. Draw 60 across the dashboard: at least one per
   sheet and per region, the rest random. Redraw a combination that lands on
   fewer than 10 students, and note it. A dashboard with fewer than 60 possible
   combinations checks them all.
4. **Rules.** Apply each rule to the side it names, as a filter over that side's
   student rows, and compare again. A cell that then matches is explained. Each
   rule's count (the rows it removes) is checked against its expected range, and
   a rule outside its range is flagged. This avoids doing arithmetic on rates
   and averages.
5. **Clusters.** Group unexplained differing cells by their dimension values
   ("one school", "every rate 2 points low", "every cell off", which points at
   the mapping).
6. **Drill.** For one cell per cluster, pull the students behind it on both
   sides and anti-join: dashboard only, Cube only, value differs, plus about 20
   sampled students, kept local. Do the same for 30 random matching cells, to
   show agreement goes below the totals.
7. **Report.** What matched, what differs (by cluster, with the drill counts),
   which rules applied, what was not checked and why, the confidence line, and
   the time and cost.

Steps run in that order within a fixed time budget. If the budget runs out, the
report says how far it got; steps 1 and 2 always finish.

### Rules

A rule records one judgment call:

- a plain sentence ("the dashboard counts students whose only enrollment is
  self-contained; Cube does not")
- which side is higher
- a filter over one side's student rows (mart or dashboard columns) that applies
  it, whose row count measures it
- an expected size range
- its kind: deliberate, dashboard fix, Cube fix, source fix, or a question for
  the domain owner
- a task link, for anything but deliberate

A rule must be writable as such a filter. A judgment that can't be written as
one stays an open question, never an accepted difference. Rules hold no student
values. Literacy's existing 45 decisions reduce to about 10 rules: 29 of them
were filter notes, which become filter-map lines, and 15 cause decisions shared
10 causes.

Decisions happen in conversation. Claude drafts the rule; the analyst says yes,
edits it, or picks another kind. At the end of a session Claude opens one small
pull request with that session's rules and result file, for the analyst to
merge.

### Questions for the domain owner

A rule of kind "question for the domain owner" goes out as an Asana approval
subtask, under the dashboard's existing decisions task. It holds the rule in
plain words, what it changes, and the proposed answer. Its second line starts
with `Rule`, not `Q`, so the old tools, which read `Q` subtasks, ignore it until
they are removed. Claude asks the analyst who in the owner's role should approve
it. When the answer comes back, the next session updates the rule's kind and
includes it in that session's pull request.

### Publishing

A run writes `src/cube/match/results/<dashboard>.json`: date, Cube source
(production or a branch), formula status, cell and filter counts, the confidence
line, and each rule's measured size (masked under 10). Only a production run's
result is committed. From it and the dashboard file:

- **Cube descriptions:** a drafted `ai_context` sentence per member for each
  deliberate rule, so anyone asking Claude about a Cube number hears the
  difference. It ships in its own pull request, after the session's pull request
  merges, following `.claude/rules/cube-authoring.md`.
- **Asana:** the dashboard task gets the confidence line; the `validated` tag
  follows the result once `asana_sync.py` reads it (with builder v2).
- **Docs page:** one generated page per dashboard under the published docs:
  validated or not, the date, the confidence line, differences on purpose, fixes
  in progress, and questions waiting on the domain owner. Generated from the
  same files, so it can't drift from them.

## Decided in conversation

- The match test is exact at the displayed decimals.
- 60 sampled combinations, for "fewer than 5% differ at 95% confidence".
- Rules live in the repo, one file per dashboard, saved in one pull request per
  session.
- Owner questions go to the dashboard's domain owner, named by role, through
  Asana approvals.
- Results reach stakeholders through Cube descriptions, Asana, and a docs page.
- cube-match replaces the builder's pre-merge check once builder v2 moves onto
  it; builder v2 follows in its own spec, then `asana_sync.py`, then one removal
  pull request.
- A run marks a formula "to reconfirm" when the workbook's last-published date
  or a Cube member's text changed since setup; no whole-tree fingerprint.
- Validation covers the numbers Cube serves: the logic check on raw SQL, plus
  the default cells fetched through Cube's API.
- Built fresh: new package, new skill, new folder.

## Calls made while writing

Settled by Claude, not discussed; flagged for the analyst to check:

- Runs read only the workbook's last-published date from Tableau; exports happen
  only at setup.
- The pre-merge check is a command the analyst runs, not CI.
- A filter combination is one sheet with values for its own mapped filters and
  parameters; the confidence line names "combinations of 10 or more students".
- One unexplained difference means not validated until fixed or explained; the
  rerun draws a fresh sample.
- A rule is applied as a filter and the cell compared again, instead of
  subtracting counts from rates.
- Cube compiles as a viewer with network-wide access.
- A served-number gap explained by rollup refresh lag is noted, not counted.
- Until builder v2, builder PRs keep the old pre-merge check; Claude copies the
  builder's sheet map from the build issue at setup.
- Owner questions sit under the existing decisions task with a `Rule` prefix.

## Left to the builder

- Names: the package (`scripts/cube_match/` is a working name), the skill
  (`cube-match`), the folder, and the commands.
- The dashboard file's exact schema, within the 3 parts above.
- How the time budget is split across steps, as long as steps 1 and 2 always
  finish.
- How a local Cube is started for a branch run.
- Where the docs pages sit in the published docs.
- Which old code to read for ideas (the Cube REST client, the Tableau export
  call); nothing is imported or copied wholesale.

## Done when

- Literacy and DDI each run end to end in under 15 minutes, against production.
- A second analyst finishes a run with no help from the lead.
- Each dashboard file holds no student values, and its rules each have a count
  query.
- A pre-merge run against a local Cube on a branch gives its result within a few
  minutes of a push.
