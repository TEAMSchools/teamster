# Miami FAST workbook round: design

Refs #6570. Written 2026-12-13.

## Why

The rebuilt KIPP Miami FAST Analysis workbook (an Overview dashboard and a My
students dashboard, built under
`docs/superpowers/plans/2026-12-12-miami-fast-lean-rebuild.md`) is in review as
a copy in the `GPA-monitor-temp` project. Its owner reviewed it and asked for
one more round before the production publish:

- finer levels (sublevels) next to the five levels;
- a proficiency marker on each bar;
- a view of how a group moved this year compared with the same group last year;
- an Overview that opens without a 450-row roster;
- a way to see new students apart from returning ones;
- one column-order fix on My students.

PR #6772 added last year's rows and two flags (`is_new_to_kipp`,
`is_current_academic_year`) to `rpt_tableau__miami_fast` to support this. The
owner refreshed the review copy's extract on 2026-12-13, so the review copy now
holds two years. Until this round's year fix lands, every number on it mixes the
two years.

Readers: KIPP Miami school leaders and regional leaders (Overview), and teachers
(My students).

## Goals

1. **Sublevels.** A third Show option on the Overview "FAST levels and learning
   gains by group" chart.
2. **Proficiency line.** A reference line at the Level 3/Level 2 edge of every
   Levels and Sublevels bar, labeled with that group's % proficient. Florida
   counts Level 3 and up as proficient.
3. **Over time.** A fourth Show option comparing this year's PM1 to PM3 %
   proficient with the same group last year.
4. **Empty Overview roster.** The roster starts empty, fills on a click, and
   sits in a fixed card about 450px tall that scrolls inside.
5. **New vs returning.**
   - Student group gains "New to KIPP" and "Returning".
   - Group by gains "New / Returning".
   - Both rosters gain a narrow "New" column.
6. **My students:** the "No category scores" chip column moves to the end.
7. **Sublevel labels in the rosters.** The PM1, PM2 and "Last spring" columns
   show the short sublevel labels (approved with the sublevel labels).
8. **Current year only.** Every sheet except Over time shows this year alone.
   This is required before production.

## Non-goals

- No dbt change. `rpt_tableau__miami_fast` already has every column this round
  reads.
- No PM3 roster column. It stays a deferred minor on #6771.
- The My students roster does not start empty. Its five click actions stay as
  they are.
- The other deferred minors on #6771 stay deferred. The one exception is "action
  filters stack across sources", which item 4's merged action fixes on Overview.
- No production publish inside the build tasks. Production comes after the
  owner's click test and Desktop open (see _Hand-over_).

## Anti-goals

- Any current-year number silently mixing in last year's rows: a tile, bar,
  reference line, roster cell or group list. A wrong number is worse than a
  missing one.
- A roster that stays empty after a click on a big number, a bar or a segment.
- Anything from a render or a `.twb` (student names, teacher names, small
  counts) reaching git, GitHub or an artifact.

## Constraints

- **Build method:** the `.twb` XML loop in the `tableau-workbook-xml` skill.
  Scripts are in `docs/tableau-xml/scripts/`. Credentialed steps run in a
  throwaway `tests/test_zz_*.py` under `uv run pytest -s`.
- **Build directory:** the gitignored
  `.claude/worktrees/anthonygwalters/feat/claude-miami-fast-lean-rebuild/.claude/scratch/miami-fast-wb/`.
  It already holds the edit scripts, assertions and mutants from the earlier
  build (`edits/`).
- **Base:** a fresh pull, with its extract, of the owner's refreshed review copy
  (workbook 9957, `fa0f9b22-b01d-4f74-a420-a3368d65ce6a`).
  - Record its `updated_at` and revision number.
  - Diff its worksheet and parameter lists against the last build
    (`out/09_mystudents.twb`). The expected difference is two new datasource
    columns, `is_new_to_kipp` and `is_current_academic_year`. Anything else is a
    change the owner made in Desktop; understand it before building on it.
  - The owner refreshed in Desktop and republished. In the earlier build, a
    Desktop refresh like this one brought the view's new columns into the
    workbook's metadata. If the pull lacks either column anyway, stop and ask
    the owner to refresh the data source in Desktop and republish. Nothing in
    the workbook can stand in for `is_new_to_kipp`, and a publish from here
    can't add a column to the extract.
- **Publishing:**
  - Publish only to that review copy, overwriting it by name in project
    `c74d8e08-b856-4430-a759-ebacb061e376`.
  - Record the revision before each publish.
  - A publish drops the embedded OAuth credentials, so a server-side extract
    refresh fails until the owner re-embeds them.
- **Counting:**
  - Every student count is a distinct count of `student_number` where
    `rn_test_fast = 1`.
  - Every percent of tested students divides by students with a score in the
    window.
- **Look:**
  - Both dashboards are 1366px wide.
  - Level colors: L1 `#e58f0a`, L2 `#fcd99b`, L3 `#b9caf0`, L4 `#2f5fc4`, L5
    `#001e62`.
- **Tableau version:** the file says Desktop 2025.1 (`source-build`).

## Approaches

- **A. Everything in the workbook file (chosen).** Every change is a `.twb` XML
  edit through the same loop as the earlier build, including the click-action
  setting. Every change except the clicks can be rendered and checked. The owner
  click-tests the review copy, then opens the `.twbx` in Desktop before
  production.
- **B. Hybrid.** XML for everything but the click actions. The owner merges the
  actions and sets "Exclude all values" in Desktop. This is safer if the merged
  action misbehaves. But the review copy can't show the empty roster until the
  owner has done it, and their save has to be pulled back and re-checked.
- **C. The owner builds in Desktop** from a written spec, and Claude checks the
  data and the renders. Nothing is hand-edited, but it is slowest for the owner.

The owner picked A. A became safe once the click setting's XML spelling was
found in a file Tableau wrote: the current production FAST workbook has two
actions with `<param name='on-empty' value='none' />`, Tableau's "Exclude all
values" on clear. If the owner's click test shows the merged action misbehaving,
that one piece moves to B.

## Design

### 1. Year safety (build this first)

**What's wrong today.** 25 calculations in the FAST datasource use
`{ FIXED ... }` on student and subject, or on school, grade, subject and window,
but not on year. Two examples are `Level` and the tile keys. FIXED ignores
ordinary filters. With two years in the extract, this happens even behind a year
filter:

- A student's `Level`, tile keys, `PM1 level`, `PM2 level`, learning-gain
  status, points to a gain, category results and group-builder groups all take a
  MAX over both years.
- `Selected window` resolves "Latest" with
  `{ FIXED [discipline] : MAX(IF [is_latest_window] ...) }`. That picks last
  year's PM3 over this year's PM2, so Latest shows PM3.
- The My students school and school/grade comparison rates mix both years.

**Decision.**

- Add `[academic_year]` to the dimension list of every `{ FIXED ... }`
  expression in the datasource: all 25 calculations, and every FIXED inside each
  one. The calculations are then correct on any sheet, Over time included.
- On every worksheet except `Overview - Over time`, replace the all-members
  `academic_year` filter with an `is_current_academic_year` filter that keeps
  `true` only. The earlier build reset it to all members; that filter is stale
  now.
- No datasource filter, because Over time needs last year.
- No context filter. Its XML is unverified in this corpus, and the FIXED fix
  makes it unnecessary.

**Checks.**

- An assertion that every `{ FIXED` dimension list contains `[academic_year]`.
  - Its mutant drops the year from one nested FIXED.
- An assertion that every worksheet except Over time has the
  `is_current_academic_year` filter holding `true` only, and that Over time has
  no year filter.
  - Its mutant leaves one sheet on the old all-members filter.
- A render check. The tiles at ELA PM2 must match a warehouse query on
  `kipptaf_tableau.rpt_tableau__miami_fast` filtered to
  `is_current_academic_year`:
  - Overview, unfiltered and for one school and grade;
  - My students, for one section.
- Window = Latest renders the same as Window = PM2, which is the current latest
  window.

### 2. Sublevels (Show option)

- **Show** (`[Parameter 5]`) members, in order: Levels, Sublevels, Learning
  gains, Over time. The default stays Levels. Each sheet swaps in the way the
  existing two do, through a `Show <option>` calc filter.
- **Sheet** `Overview - Sublevels`: a clone of `Overview - Levels`.
  - Color and label read a new FIXED calc: the student's `fast_sublevel_number`
    at the selected window when tested, per student, subject and year.
  - The calc maps that number to a short label:

    | Sublevel number | 1      | 2      | 3       | 4      | 5       | 6   | 7   | 8   |
    | --------------- | ------ | ------ | ------- | ------ | ------- | --- | --- | --- |
    | Label           | Low L1 | Mid L1 | High L1 | Low L2 | High L2 | L3  | L4  | L5  |

    The warehouse confirms the mapping: 1 to 3 are Low, Mid and High Level 1; 4
    and 5 are Low and High Level 2; 6 to 8 are Levels 3 to 5.
- **Order:** the same orientation as Levels, with L5 at 0% and Low L1 at the
  right end. That puts the L3/High L2 edge at the group's proficiency share. The
  labels sort wrong alphabetically, so the order is set explicitly (a manual
  sort, or a sort on the sublevel number).
- **Colors** (my call, the approved "3 oranges for L1, 2 light oranges for L2,
  the existing blues for L3 to L5"):

  | Label | Low L1    | Mid L1    | High L1   | Low L2    | High L2   | L3        | L4        | L5        |
  | ----- | --------- | --------- | --------- | --------- | --------- | --------- | --------- | --------- |
  | Color | `#b86e00` | `#e58f0a` | `#f2b765` | `#fcd99b` | `#fde9c7` | `#b9caf0` | `#2f5fc4` | `#001e62` |

  The datasource colour map needs a column-instance for the calc, or Tableau
  ignores it (earlier build note).

- **Legend:** all 8 entries visible. Size its height to its rows of swatches.
- **Clicks:** a segment click filters the roster, through the merged action
  (item 4).
- **My students:** the Sublevel group headers stay spelled out ("Low Level 1").

### 3. Proficiency line (Levels and Sublevels)

- **Value.** A new calc, `Proficient rate`:
  `COUNTD(IF [is_proficient] = 1 THEN [student_number] END) / COUNTD([student_number])`.
  It is evaluated inside each sheet's existing filters (selected window, tested,
  `rn_test_fast = 1`), which makes it the same count as the Proficient big
  number. It goes on Detail, which is safe because a measure on Detail does not
  change the mark grain.
- **Line.** A per-cell reference line on each bar's axis at `Proficient rate`,
  labeled with its value (for example "41% proficient").
  - Copy the reference-line XML pattern from the production workbook's
    `Region - FAST Prof Roll-Up - Bars`, its only sheet with a reference line,
    which drew a per-bar "% Proficient" line (`prod/prod.twb`).
  - In the pane, `<reference-line>` comes before `<customized-tooltip>` (Desktop
    error D2E8DA72 otherwise).
- **Style** (my call): a thin dark grey line, with the label at the line in the
  workbook's label font.
- **Checks.**
  - A render at ELA PM2 per Show option.
  - Pixel-sample that the line's x position matches the L3/L2 boundary in at
    least two groups.
  - Each label equals the warehouse rate for its group.

### 4. Over time (Show option)

- **Sheet** `Overview - Over time`.
  - Rows: `Group`, with the same calc and sort as the bars, so the rows line up
    with the bar chart's groups, and then `Proficient rate` (continuous). Each
    group row gets its own small line chart.
  - Columns: `administration_window` (PM1, PM2, PM3).
  - The y-axis is fixed from 0 to 100% on every row, so rows compare.
- **Year.** A new calc `Year`:
  `IF [is_current_academic_year] THEN 'This year' ELSE 'Last year' END`, on
  Color.
  - This year: `#001e62`, solid.
  - Last year: grey `#9aa3ad`, dashed.
- **Dashed line.**
  - Tableau Desktop has a per-member line pattern on the Path card (Inferred:
    added in 2023.x, so present in 2025.1). Its XML is not in this corpus.
  - Probe it on one sheet first.
  - If no working XML is found, ship the grey line solid and put "set Last year
    to dashed (Marks → Path → Line pattern)" on the owner's Desktop checklist.
    The owner sees the solid fallback in review and knows the dashing comes at
    the Desktop open.
- **Filters:**
  - The sheet takes the dashboard's School, Grade, Student group, Bucket,
    Subject and FTE filters, plus `Is tested = true`.
  - It takes no Window filter and no year filter.
  - Because every filter reads each row's own year, "same group" means each
    filter as it applied that year. Grade 5 last year is last year's 5th
    graders, and New to KIPP last year is the students new last year.
- **Missing data:**
  - A group with no rows last year draws no grey line.
  - A window with no scores yet this year (PM3 today) draws no point, so the
    navy line stops at the latest scored window.
- **Labels and tooltip** (my call): label each this-year point with its %; leave
  last year's points unlabeled. The tooltip on both lines shows year, window, %
  proficient and students tested.
- **Clicks:**
  - A this-year point passes `Group`, `administration_window` and
    `Year = This year` through the merged action. The roster lists that group's
    current-year students. Every student has a row at every window, so the
    window narrows nothing; an untested student shows "—" in that window's
    column. (My call: the approved wording was "that group's students at that
    window".)
  - A last-year point passes `Year = Last year`. No current-year roster row
    matches, so the roster stays empty. That is how "last year's points don't
    filter" lands.

### 5. Overview roster starts empty

- **One click action.** Replace the four Overview roster actions with one
  action, "Overview > Roster". The four are "FAST bars > Roster" and the three
  tile actions.
  - Source: the Overview dashboard, every sheet except `Overview - Title` and
    `Overview - Roster`. That is the three KPI tiles, Levels, Sublevels,
    Learning gains and Over time.
  - Target: Overview, excluding every sheet but the roster.
  - `special-fields` = `all`, activation `on-select` with `auto-clear='true'`
    (as today).
  - Add `<param name='on-empty' value='none' />`. Keep the param order from the
    production file: `exclude`, `on-empty`, `special-fields`, `target`.
  - One action means a new click replaces the last one instead of stacking with
    it. Four actions that each exclude all values when cleared would combine
    with AND, and the roster would stay empty.
- **Card:**
  - The roster card is fixed at about 450px; its rows scroll inside the sheet.
  - The Overview page height drops from 1700 to about 1250px. The exact value
    comes from the geometry.
- **Heading** (my call): the roster's title line reads "Students · Click a big
  number, bar, segment or point to list students". Tableau cannot show text only
  while a sheet is empty, so the line always shows. It adds "or point" to the
  approved wording for the Over time clicks.
- **Window columns:**
  - The roster's PM1, PM2, Learning gain and Points to gain columns switch to
    the per-student FIXED calcs My students already uses (year-aware after item
    1).
  - An Over time click passes the window. Under today's row-level `MAX(IF ...)`
    calcs, that would blank the other window's column and give wrong Learning
    gain and Points to gain values.
  - The Learning gains bar click keeps working as before, because "Counted in
    learning gains" stays on Detail.
- **Checks:**
  - An assertion that exactly one action targets the Overview roster, with
    `on-empty` = `none` and the source list above.
  - Its mutants: an extra tile action, a missing `on-empty`, and Over time left
    out of the sources.
  - A render shows the empty roster under the heading on first load. Clicks
    can't be rendered; they go on the owner's checklist.

### 6. New vs returning

- **Student group** (`[Parameter 4]`) members: All, ESE, ESOL, Lowest 25%, New
  to KIPP, Returning. `Student group filter` gains
  `WHEN 'New to KIPP' THEN [is_new_to_kipp]` and
  `WHEN 'Returning' THEN NOT [is_new_to_kipp]`.
- **Group by** (`[Parameter 1]`) gains "New / Returning", placed last. `Group`
  gains
  `WHEN 'New / Returning' THEN (IF [is_new_to_kipp] THEN 'New to KIPP' ELSE 'Returning' END)`.
- **Rosters:** both get a "New" column about 45px wide that reads "New" or is
  blank. It sits after ESOL (my call).
- **Definition** ("New to KIPP" means first year at KIPP Miami, from
  `is_new_to_kipp`):
  - PR #6772's review thread promised that the dashboard's tooltip carries this
    definition.
  - Add a static line, "New to KIPP: first year at KIPP Miami", to the bar
    tooltips and the roster cell tooltip.
  - A static line has no field tokens, which avoids the tooltip-token open
    question in the skill.
  - Copy each sheet's existing tooltip runs and add a run. Don't rebuild them.

### 7. Sublevel labels in the rosters

- The roster's PM1, PM2 and "Last spring" columns show the short sublevel labels
  from item 2 instead of "L1" to "L5". "Last spring" reads
  `prev_pm3_sublevel_number`.
- This applies to both rosters (my call: one label set across the workbook).
- No score stays "—".
- The columns widen to fit "High L1" (about 60px; set by render).

### 8. My students: "No category scores" last

The "No category scores" chip column sorts after every reporting-category
column, so the categories sit together.

### Layout sketch (Overview)

```text
┌ Title ─────────────────────────────────────────────────────────────┐
│ School · Grade · Student group · Bucket · Subject · Window · FTE   │
├ Proficient ─────┬ Learning gains ─────┬ Lowest 25% gains ──────────┤  160px
├ Show [Levels|Sublevels|Learning gains|Over time]   Group by [ ... ]┤
│ Royalty  ██▌░░░│░░▒▒▒▓▓   41% proficient          (Levels/Sublevels)│
│ Royalty  PM1 ●──●──      (navy this year, grey dashed last year)    │
│ legend                                                              │
├ Students · Click a big number, bar, segment or point to list ... ──┤
│ (empty until a click; ~450px, scrolls inside)                       │
└─────────────────────────────────────────────────────────────────────┘
```

## Verification

- **Every edit:** the skill's loop. Write the assertion first and watch it fail
  on the base. Break the output with a mutant and watch the assertion catch it.
  Run `check_twb.py --ref base` and `check_geometry.py --baseline base` (once
  per edited dashboard).
- **Renders** (both dashboards' edited regions, cropped and read):
  - Overview at ELA PM2 for each Show option, unfiltered and for one school and
    grade.
  - Group by New / Returning.
  - Student group New to KIPP.
  - My students at ELA PM2 for one section.
  - Both rosters' sublevel label columns and the New column.
  - Read each for `####`, clipped or "..." labels, missing legend entries and
    overlaps.
- **Numbers:** tiles, the proficiency labels and Over time points must equal
  warehouse queries on `rpt_tableau__miami_fast`, current year and last year as
  each one shows.
- **Not verifiable by render:**
  - every click: the empty start, each source on the merged action, and a
    last-year point leaving the roster empty;
  - hovers and the tooltip line;
  - the dashed line, if the probe fails;
  - the Desktop open. These go on the owner's checklist.

## Hand-over and production

- **Owner, on the review copy:** click-test from the checklist, then open the
  `.twbx` in Desktop.
- **Production publish** (Task 11 of the earlier plan):
  - The owner names production in a typed message, then answers yes to "Are you
    sure? This overwrites the production workbook and is visible to the whole
    network."
  - Warn first that the publish drops the embedded credentials.
- **The exposure stays as it is on this branch.**
  `kipp_miami_fast_iready_analysis` in
  `src/dbt/kipptaf/models/exposures/tableau.yml` is disabled on main.
  Re-enabling it is its own PR at cutover, as the earlier spec decided, so
  Dagster's nightly refresh never runs the old production workbook against the
  new column list. That PR also drops the label's "& i-Ready" and the two K-2
  refs. This branch carries only this design and its plan.

## Left to the builder

- Calc names and internal ids, zone ids, and exact geometry: page height, card
  heights, Over time row height, legend height.
- The reference-line label format, inside "label shows the group's %
  proficient".
- Whether the sublevel sort is a manual sort or a sort-by-field.
- How the New column draws "New" or blank: an alias or a calc.
