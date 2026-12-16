# Miami FAST Workbook Round Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** One more round on the KIPP Miami FAST review copy: current year only
(year-safe FIXED calcs), sublevels, a proficiency line, an Over time view, an
Overview roster that starts empty, new vs returning, sublevel labels in both
rosters, and the My students chip order.

**Architecture:** Every change is a `.twb` XML edit made by a script in the
gitignored build directory, on top of a fresh pull of the owner's refreshed
review copy. Each task runs the `tableau-workbook-xml` loop: assertion first and
watched failing, a mutant the assertion catches, both checkers, repack, publish
to the review copy, render and look. The year fix goes first because every later
number depends on it.

**Tech Stack:** Tableau `.twb` XML (Desktop 2025.1), `docs/tableau-xml/scripts/`
(`check_twb.py`, `check_geometry.py`, `mutate.py`, `repack.py`),
tableauserverclient through a throwaway pytest harness, BigQuery MCP
(`execute_sql_readonly`) for expected values.

**Spec:**
`docs/superpowers/specs/2026-12-13-miami-fast-workbook-round-design.md` in this
branch. Its section numbers (§1 to §8) are cited below.

## Global Constraints

- Two checkouts:
  - `$nw` =
    `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-miami-fast-workbook-round`,
    branch `anthonygwalters/feat/claude-miami-fast-workbook-round`. It holds
    only the spec and this plan.
  - `$wt` =
    `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-miami-fast-lean-rebuild`.
    It holds the build directory `$wb` = `$wt/.claude/scratch/miami-fast-wb`
    (gitignored) and runs the harness and checkers.
  - Use `git -C` and absolute paths on every call. Always `uv run`; local XML
    inspection runs `python3 -I`.
- This round lives in `$wb/r2/`: `base/`, `out/`, `render/`, `mut/`, `NOTES.md`,
  `publish.json`, `publish_log.json`, `expected.md`. The earlier round's
  `$wb/base/` is never overwritten.
- Edit scripts are `$wb/edits/r2_NN_<name>.py`, reading the previous snapshot
  and writing `$wb/r2/out/NN_<name>.twb`. Assertions are
  `$wb/edits/r2_NN_assert.py <twb>`, exit 0 on pass. Every task's verify runs
  all assertions so far, so a later edit that breaks an earlier one fails.
- Every substitution asserts its anchor matched exactly once and asserts the old
  and new string counts changed as intended. Read and write with
  `encoding="utf-8", newline=""`, and `ET.fromstring` before writing.
- New calc ids are `[Calculation_90000000000000000NN]` (19 digits), listed in
  each task's Interfaces. Captions as given there.
- Publish only to the review copy (workbook 9957,
  `fa0f9b22-b01d-4f74-a420-a3368d65ce6a`), overwriting it by name in project
  `c74d8e08-b856-4430-a759-ebacb061e376`. The harness asserts the project id and
  the `ZZ-REVIEW` name prefix before the call and records the revision first.
  Each publish drops the embedded credentials, so server refreshes fail until
  the owner re-embeds them.
- Counting (§ Constraints): every student count is a distinct count of
  `student_number` where `rn_test_fast = 1`; every percent of tested students
  divides by students with a score in the window.
- Colors: levels L1 `#e58f0a`, L2 `#fcd99b`, L3 `#b9caf0`, L4 `#2f5fc4`, L5
  `#001e62`. Sublevels Low L1 `#b86e00`, Mid L1 `#e58f0a`, High L1 `#f2b765`,
  Low L2 `#fcd99b`, High L2 `#fde9c7`, L3 `#b9caf0`, L4 `#2f5fc4`, L5 `#001e62`.
  Over time: This year `#001e62`, Last year `#9aa3ad`.
- Sublevel labels by `fast_sublevel_number`: 1 Low L1, 2 Mid L1, 3 High L1, 4
  Low L2, 5 High L2, 6 L3, 7 L4, 8 L5. No score shows `—`.
- Renders, `.twb` files, `publish.json` and expected-value query results stay
  local. Nothing from them reaches git, GitHub or an artifact. Read renders as
  cropped regions.
- No production publish in this plan. That is the earlier plan's Task 11 and
  needs the owner's two confirmations.

## Review Focus

1. A FIXED calc left without `[academic_year]` mixes last year into a
   current-year number with no visible error. Pinned in Task 2 (assertion over
   every `{ FIXED`, nested ones included, plus tile values against SQL).
2. Window = Latest resolving to last year's PM3 instead of this year's PM2.
   Pinned in Task 2 (Latest and PM2 renders must read the same).
3. A student whose `is_new_to_kipp` is null falls out of both New to KIPP and
   Returning, so the two groups stop adding up to All. Pinned in Task 1 (null
   count query) and Task 6 (New + Returning tested counts equal All).
4. An Over time click passes `administration_window`, which blanks a row-level
   PM1 or PM2 roster column for the other window. Pinned in Task 8 (assertion
   that no roster column calc tests `administration_window` outside a FIXED).
5. `Proficient rate` on Detail changing the mark grain, so the percent-of-total
   axis reads past 100% or the line misses the L3/L2 edge. Pinned in Task 4
   (axis-end crop reads 100%, line x matches the edge in two groups).

---

### Task 1: Fresh base, round-2 harness, expected values

**Files:**

- Create: `$wt/tests/test_zz_miami_fast_wb_r2.py` (copy of
  `$wb/test_zz_miami_fast_wb.py.keep` with `WB` pointing at `$wb/r2` and the
  production download removed)
- Create: `$wb/edits/verify_r2.sh` (copy of `verify.sh` with `--ref` and
  `--baseline` both `$wb/r2/base/base.twb`; drop the `base_renamed.twb`
  fallback)
- Create: `$wb/r2/NOTES.md`, `$wb/r2/expected.md`

**Interfaces:**

- Produces: `$wb/r2/base/base.twb` and `base.twbx` (the donor for every repack),
  `verify_r2.sh <snap> <assert>...` printing `verify rc=0` on pass,
  `expected.md` holding the numbers Tasks 2, 4, 5 and 7 compare against.

- [ ] **Step 1: Pull.** Copy the harness, run
      `uv run pytest tests/test_zz_miami_fast_wb_r2.py::test_download -s` from
      `$wt`. Expected: `r2/base/base.twbx` and `base.twb` exist and
      `r2/meta.json` holds `updated_at` and the revision. Copy both into
      `r2/NOTES.md`.
- [ ] **Step 2: Stop rule.** Assert `<remote-name>is_new_to_kipp</remote-name>`
      and `<remote-name>is_current_academic_year</remote-name>` each occur in
      `base.twb`. If either is missing, stop and ask the owner to refresh the
      data source in Desktop and republish (spec, Constraints).
- [ ] **Step 3: Diff against the last build.** Run `edits/inventory.py` on
      `r2/base/base.twb` and `out/09_mystudents.twb`, and read each
      `<parameter>`'s members from the XML (inventory.py skips them). Expected:
      same worksheets, dashboards, parameters and calcs; datasource columns
      differ by the two new ones. Write any other difference into `NOTES.md` and
      understand it before Task 2. Assert no existing id starts
      `Calculation_900000000000000`.
- [ ] **Step 4: Checkers on the untouched base.**
      `verify_r2.sh     r2/base/base.twb` with no assertions. Expected:
      `verify rc=0`; a failure here is a checker bug.
- [ ] **Step 5: Expected values** (BigQuery MCP, table
      `teamster-332318.kipptaf_tableau.rpt_tableau__miami_fast`), written to
      `r2/expected.md`:
  - Null check, by `academic_year`: `countif(is_new_to_kipp is null)`,
    `countif(is_current_academic_year is null)`. Expected 0 and 0; a non-zero
    count is a stop-and-rule before Task 7.
  - Proficient tile at ELA PM2, current year, `group by rollup` of
    `school_abbreviation`: `count(distinct student_number)` and
    `count(distinct if(is_proficient = 1, student_number, null))`, filtered
    `is_current_academic_year and rn_test_fast = 1 and scale_score is not null and discipline = 'ELA' and administration_window = 'PM2'`.
  - The two gains tiles at ELA PM2, translating the workbook's own
    `Counted in learning gains` and tile-key formulas (read them from
    `base.twb`, don't restate them from memory). Same rollup.
  - One school and grade, and one section, for the Task 2 filtered renders: the
    same three tiles. Record which school, grade and section by name in
    `NOTES.md` only.
  - Over time: proficient and tested counts by `academic_year`,
    `administration_window` and `school_abbreviation`, ELA, no window filter.
  - New vs returning: tested counts at ELA PM2 for `is_new_to_kipp` true, false
    and all, current year.

### Task 2: Year safety (§1)

**Files:**

- Create: `$wb/edits/r2_11_year.py`, `$wb/edits/r2_11_assert.py`,
  `$wb/r2/mut/11_*.twb`
- Output: `$wb/r2/out/11_year.twb`

**Interfaces:**

- Consumes: `r2/base/base.twb`.
- Produces: every `{ FIXED` dimension list holds `[academic_year]`; every
  worksheet carries the per-sheet filter `[none:is_current_academic_year:nk]` =
  `true` (no `filter-group`). Tasks 3, 5 and 7 clone this filter onto new
  sheets; Task 5 leaves it off Over time.

- [ ] **Step 1: Write `r2_11_assert.py`.**
  - Over every `<calculation formula>` in the FAST datasource, every match of
    `\{\s*FIXED\s+([^:]*):` has `[academic_year]` in its dimension list, and the
    match count is at least the base's (later tasks add FIXED calcs; none may
    disappear).
  - No `{ INCLUDE` or `{ EXCLUDE` in any formula (if the base has one, rule on
    it before editing).
  - Every worksheet except `Overview - Over time` has exactly one filter on
    `[none:is_current_academic_year:nk]` whose groupfilter keeps member `true`
    only, and no filter on `[none:academic_year:ok]`.
- [ ] **Step 2: Watch it fail** on `r2/base/base.twb`. Expected: FAIL naming the
      first FIXED without the year.
- [ ] **Step 3: Write `r2_11_year.py`.** Insert `, [academic_year]` at the end
      of each FIXED dimension list. Replace each sheet's `academic_year` filter
      with an `is_current_academic_year` filter keeping `true`, adding the
      column and column-instance to the sheet's datasource dependencies (mirror
      the `is_enrolled_fte` boolean filter's markup). Run it to
      `r2/out/11_year.twb`.
- [ ] **Step 4: Verify.** `verify_r2.sh r2/out/11_year.twb r2_11_assert.py`.
      Expected: `verify rc=0`.
- [ ] **Step 5: Mutants**, hand-written into `r2/mut/`: the year dropped from
      one nested FIXED inside `Student Grouping`; one sheet back on the
      all-members `academic_year` filter; the new filter keeping `false`.
      Expected: the assertion fails on each.
- [ ] **Step 6: Repack, publish, render** at ELA: Overview Window = PM2
      unfiltered; Overview Window = Latest unfiltered; Overview PM2 for the
      `NOTES.md` school and grade; My students PM2 for the `NOTES.md` section.
- [ ] **Step 7: Read.** Crop the three tiles in each render. Expected: every
      tile equals `expected.md`; the Latest and PM2 tile crops read the same
      numbers (Review Focus 1 and 2). A mismatch is a defect, not a tolerance.

### Task 3: Sublevels Show option and legend (§2)

**Files:**

- Create: `$wb/edits/r2_12_sublevels.py`, `$wb/edits/r2_12_assert.py`
- Output: `$wb/r2/out/12_sublevels.twb`

**Interfaces:**

- Consumes: Task 2's year filter markup; Level `_11`, In selected window `_03`,
  Is tested `_05`, the Levels sheet and zone `1007`.
- Produces:
  - `[Calculation_9000000000000000001]` "Sublevel number" =
    `{ FIXED [student_number], [fsa_subject], [academic_year] : MAX(IF [Calculation_8800000000000000003] AND [Calculation_8800000000000000005] THEN [fast_sublevel_number] END) }`.
  - `[Calculation_9000000000000000002]` "Sublevel" = `CASE` on `_001` to the
    eight short labels.
  - `[Calculation_9000000000000000003]` "Show sublevels" =
    `[Parameters].[Parameter 5] = 'Sublevels'`.
  - `[Parameter 5]` members, in order: Levels, Sublevels, Learning gains.
    Default Levels.
  - Worksheets `Overview - Sublevels` and `Overview - Sublevel legend`, zones in
    container `1006`.

- [ ] **Step 1: Write `r2_12_assert.py`.**
  - The three calcs exist with those captions and formulas; `_002` maps all
    eight numbers.
  - `[Parameter 5]`'s first three members are Levels, Sublevels, Learning gains,
    default `"Levels"`.
  - `Overview - Sublevels` exists with color and text on `_002`, a filter on
    `_003` = true, the year filter, and every `filter-group` filter
    `Overview - Levels` has, with the same group numbers.
  - The datasource color map for `_002` holds the eight sublevel hexes, with a
    column-instance for `_002` in the datasource.
  - `Overview - Sublevel legend` exists with mark Square, color and label on
    `_002`, filters `_003` = true and the year filter only.
  - Zones for both sheets sit in container `1006`, `show-title='false'`.
- [ ] **Step 2: Watch it fail** on `11_year.twb`.
- [ ] **Step 3: Write `r2_12_sublevels.py`.**
  - Clone the Levels worksheet (new `<simple-id>` uuid), its `<window>` entry,
    and zone `1007`; swap Level for `_002` on color and text and Show levels for
    `_003`.
  - Order: read how Levels puts L5 at 0% and mirror it; the labels sort wrong
    alphabetically, so give `_002` an explicit order L5, L4, L3, High L2, Low
    L2, High L1, Mid L1, Low L1.
  - The legend sheet: one row, eight square marks left to right Low L1 to L5,
    labels under each.
  - Split container `1006`'s height among its children so its
    parent-minus-children gap equals the base's.
- [ ] **Step 4: Verify.**
      `verify_r2.sh r2/out/12_sublevels.twb r2_11_assert.py     r2_12_assert.py`.
      Expected: `verify rc=0`.
- [ ] **Step 5: Mutants:** the Sublevels zone moved out of `1006`
      (`mutate.py reparent`); one sublevel hex changed; `_003` filter missing
      from the Sublevels sheet. Expected: FAIL on each.
- [ ] **Step 6: Repack, publish, render** Overview at ELA PM2 for Show = Levels,
      Sublevels and Learning gains.
- [ ] **Step 7: Read.**
  - Sublevels: L5 navy at the left of each bar, Low L1 `#b86e00` at the right
    (pixel-sample both ends of one bar); labels not clipped to `...`; legend
    shows all eight entries.
  - Levels and Learning gains: the chart fills the card as it did in Task 2, and
    no legend strip shows. If the legend sheet does not collapse when Show is
    not Sublevels, ledger a ruling and fall back to a native color legend zone
    for `Overview - Sublevels`.

### Task 4: Proficiency line (§3)

**Files:**

- Create: `$wb/edits/r2_13_refline.py`, `$wb/edits/r2_13_assert.py`
- Output: `$wb/r2/out/13_refline.twb`

**Interfaces:**

- Consumes: `Overview - Levels`, `Overview - Sublevels`; the `<reference-line>`
  on `Region - FAST Prof Roll-Up - Bars` in `$wb/prod/prod.twb`.
- Produces: `[Calculation_9000000000000000004]` "Proficient rate" =
  `COUNTD(IF [is_proficient] = 1 THEN [student_number] END) / COUNTD([student_number])`,
  percent format with no decimals. Task 5 plots it; Task 7's tooltip line shares
  these panes.

- [ ] **Step 1: Write `r2_13_assert.py`.**
  - `_004` exists with that formula and a percent default format.
  - On both sheets: `_004` is on Detail; exactly one `<reference-line>` with
    `scope='per-cell'`, `formula='total'`, `value-column` = the `_004` instance,
    `axis-column` = the sheet's `pcto:cnt` instance; it sits in the pane after
    `encodings` and before `customized-tooltip`.
- [ ] **Step 2: Watch it fail** on `12_sublevels.twb`.
- [ ] **Step 3: Write `r2_13_refline.py`.** Copy the production reference line,
      swapping `value-column` to `_004` and `axis-column` to the sheet's own.
      Label `<Value> proficient` (`label-type='custom'`); thin dark grey line in
      the workbook's label font.
- [ ] **Step 4: Verify** with assertions 11 to 13. Expected: `verify rc=0`.
- [ ] **Step 5: Mutants:** the reference line moved after `customized-tooltip`;
      `value-column` left on `avg:is_proficient`. Expected: FAIL on each.
- [ ] **Step 6: Repack, publish, render** Overview at ELA PM2, Show = Levels and
      Show = Sublevels, Group by School.
- [ ] **Step 7: Read.**
  - The axis end reads 100%, not 200% (Review Focus 5).
  - Each line label equals the school's rate in `expected.md`.
  - In two schools, the line's x pixel equals the L3/L2 edge (Levels) and the
    L3/High L2 edge (Sublevels) within 2 px.
  - If the custom label renders blank or literal, ledger a ruling and fall back
    to `label-type='value'`.

### Task 5: Over time (§4)

**Files:**

- Create: `$wb/edits/r2_14_overtime.py`, `$wb/edits/r2_14_assert.py`, a probe
  copy `$wb/r2/out/14_probe.twb`
- Output: `$wb/r2/out/14_overtime.twb`

**Interfaces:**

- Consumes: `_004`, the Group calc `[Calculation_2611595261418291209]`, the
  Levels sheet's shared filters.
- Produces:
  - `[Calculation_9000000000000000005]` "Year" =
    `IF [is_current_academic_year] THEN 'This year' ELSE 'Last year' END`.
  - `[Calculation_9000000000000000006]` "Show over time" =
    `[Parameters].[Parameter 5] = 'Over time'`.
  - `[Calculation_9000000000000000007]` "Students tested" =
    `COUNTD([student_number])`.
  - `[Parameter 5]` member "Over time" appended last.
  - Worksheet `Overview - Over time`, zone in container `1006`. Task 6 names it
    as an action source.

- [ ] **Step 1: Write `r2_14_assert.py`.**
  - The calcs as above; `[Parameter 5]` has four members, Over time last.
  - `Overview - Over time`: rows Group then `_004` (continuous), columns
    `administration_window`, mark Line, color `_005`, color map This year
    `#001e62` and Last year `#9aa3ad`; y axis fixed 0 to 1.
  - Filters: every `filter-group` filter of `Overview - Levels` except the
    Window one (In selected window `_03`), plus Is tested `_05` = true and
    `_006` = true. No filter on `is_current_academic_year` or `academic_year`.
  - `_007` on Tooltip; no `<customized-tooltip>` (the default tooltip lists
    year, window, rate and students tested without field tokens).
- [ ] **Step 2: Watch it fail** on `13_refline.twb`.
- [ ] **Step 3: Probe the dashed line** on a copy of the sheet in
      `14_probe.twb`: one candidate line-pattern encoding for Last year. Publish
      once, render. Dashes visible means keep it and add it to the assertion;
      otherwise ledger the fallback (solid grey, and "Marks → Path → Line
      pattern: Last year dashed" on the Task 10 checklist).
- [ ] **Step 4: Write `r2_14_overtime.py`** from the Levels skeleton. Row height
      lets the default Group by (School) show every school without scrolling;
      more groups scroll inside the sheet. Label This year points with `_004`;
      if the label calc makes labels vanish (skill, "Mark label ... vanishes"),
      ledger it and ship no labels.
- [ ] **Step 5: Verify** with assertions 11 to 14. Expected: `verify rc=0`.
- [ ] **Step 6: Mutants:** a year filter added to Over time; the Window filter
      left on it. Expected: FAIL on each.
- [ ] **Step 7: Repack, publish, render** Overview at ELA for Show = Over time,
      Group by School, unfiltered and for the `NOTES.md` grade.
- [ ] **Step 8: Read.** Each school's This year PM1 and PM2 points equal
      `expected.md`; the navy line stops at PM2; a group with no last-year rows
      has no grey line; the other three Show options still render as in Task 4.

### Task 6: New vs returning (§6)

**Files:**

- Create: `$wb/edits/r2_15_newret.py`, `$wb/edits/r2_15_assert.py`
- Output: `$wb/r2/out/15_newret.twb`

**Interfaces:**

- Consumes: `[Parameter 1]`, `[Parameter 4]`, the Group calc, Student group
  filter `_08`, both roster sheets.
- Produces: `[Calculation_9000000000000000008]` "New" =
  `IF [is_new_to_kipp] THEN 'New' END`, a roster column on both rosters right
  after ESOL.

- [ ] **Step 1: Write `r2_15_assert.py`.**
  - `[Parameter 4]` members: All, ESE, ESOL, Lowest 25%, New to KIPP, Returning.
    `_08` has `WHEN 'New to KIPP' THEN [is_new_to_kipp]` and
    `WHEN 'Returning' THEN NOT [is_new_to_kipp]`.
  - `[Parameter 1]` ends with "New / Returning"; the Group calc has
    `WHEN 'New / Returning' THEN (IF [is_new_to_kipp] THEN 'New to KIPP' ELSE 'Returning' END)`.
  - Both rosters have `_008` on rows right after `is_esol`, header "New".
  - Every bar or roster sheet that already has a `<customized-tooltip>` gains a
    run `New to KIPP: first year at KIPP Miami`, its earlier runs unchanged; no
    sheet gains a `<customized-tooltip>` it lacked (§6: add a run, don't
    rebuild; `Overview - Learning gains` has none today).
- [ ] **Step 2: Watch it fail** on `14_overtime.twb`.
- [ ] **Step 3: Write `r2_15_newret.py`.** The New column is about 45 px.
      Tooltip line: a line-break run then the static run, copying the sheet's
      run attributes.
- [ ] **Step 4: Verify** with assertions 11 to 15. Expected: `verify rc=0`.
- [ ] **Step 5: Mutants:** `NOT` dropped from the Returning branch; a tooltip
      run removed from Levels. Expected: FAIL on each.
- [ ] **Step 6: Repack, publish, render** Overview at ELA PM2 with Student group
      New to KIPP, Returning and All, and Group by New / Returning; My students
      for the `NOTES.md` section.
- [ ] **Step 7: Read.** The Proficient tile's tested count for New plus
      Returning equals All, and each equals `expected.md` (Review Focus 3); the
      New / Returning bars show two groups; both rosters show the New column
      unclipped.

### Task 7: Sublevel labels in both rosters (§7)

**Files:**

- Create: `$wb/edits/r2_16_sublabels.py`, `$wb/edits/r2_16_assert.py`
- Output: `$wb/r2/out/16_sublabels.twb`

**Interfaces:**

- Consumes: the eight-label mapping from Task 3, both rosters' PM1, PM2 and Last
  spring columns.
- Produces:
  - `[Calculation_9000000000000000009]` "PM1 sublevel" and
    `[Calculation_9000000000000000010]` "PM2 sublevel":
    `IFNULL(CASE { FIXED [student_number], [fsa_subject], [academic_year] : MAX(IF [administration_window] = '<PM1|PM2>' AND [Calculation_8800000000000000005] THEN [fast_sublevel_number] END) } WHEN 1 THEN 'Low L1' ... WHEN 8 THEN 'L5' END, '—')`.
  - `[Calculation_9000000000000000011]` "Last spring sublevel": the same `CASE`
    on row-level `[prev_pm3_sublevel_number]`, `IFNULL` to `—`.

- [ ] **Step 1: Write `r2_16_assert.py`.** The three calcs as above (Task 2's
      FIXED assertion still covers `_009` and `_010`); both rosters show them in
      place of their PM1, PM2 and Last spring fields, each column about 60 px;
      `Last spring` reads `prev_pm3_sublevel_number`.
- [ ] **Step 2: Watch it fail** on `15_newret.twb`.
- [ ] **Step 3: Write `r2_16_sublabels.py`.** Leave PM1 level and PM2 level in
      the datasource; other calcs read them.
- [ ] **Step 4: Verify** with assertions 11 to 16. Expected: `verify rc=0`.
- [ ] **Step 5: Mutant:** one roster still on `_30`. Expected: FAIL.
- [ ] **Step 6: Repack, publish, render** My students for the `NOTES.md`
      section, and Overview filtered to the `NOTES.md` school and grade (the
      Overview roster still lists students until Task 8).
- [ ] **Step 7: Read.** In both rosters "High L1" fits without `...`, and a
      student with no PM2 score shows `—`.

### Task 8: One roster action, empty roster, FIXED roster columns (§5)

**Files:**

- Create: `$wb/edits/r2_17_action.py`, `$wb/edits/r2_17_assert.py`
- Output: `$wb/r2/out/17_action.twb`

**Interfaces:**

- Consumes: the four Overview actions (`FAST bars > Roster` and the three tile
  actions), zones `1009`, `1010`, `1011`; Learning gain status
  `[Calculation_8900000000000000010]` and Points to a gain `_11`; Task 7's
  `_009` and `_010`, already on the roster.
- Produces: one action `Overview > Roster`, the only action targeting the
  Overview roster. Task 10's checklist clicks it.

- [ ] **Step 1: Write `r2_17_assert.py`.**
  - Exactly one action has target `Overview` and a `special-fields` param on the
    Overview dashboard: caption `Overview > Roster`,
    `<source dashboard='Overview' type='sheet'>` with `exclude-sheet` for
    `Overview - Title`, `Overview - Roster` and `Overview - Sublevel legend`
    only; params in order `exclude`, `on-empty` (`none`), `special-fields`
    (`all`), `target` (`Overview`); `exclude` lists every Overview sheet but the
    roster; activation `on-select`, `auto-clear='true'`.
  - No roster column calc on `Overview - Roster` tests `administration_window`,
    directly or through In selected window `_03`, outside a FIXED (Review Focus
    4).
  - Zone `1009` is fixed near 450 px; text zone `1010` reads
    `Students · Click a big number, bar, segment or point to list students`;
    Overview height is under 1300 px.
  - The My students actions are unchanged from `16_sublabels.twb`.
- [ ] **Step 2: Watch it fail** on `16_sublabels.twb`.
- [ ] **Step 3: Write `r2_17_action.py`.** First diff the four actions' params;
      anything but the source differing is a stop-and-rule. Then keep
      `FAST     bars > Roster` renamed, add the `on-empty` param, rewrite the
      exclusions, delete the three tile actions. Switch the roster's Learning
      gain and Points to gain fields to `89..10` and `89..11`. Fix zone `1009`,
      set the heading, and shrink the dashboard: recompute every zone's `y`/`h`
      for the new height so fixed zones keep their pixel size.
- [ ] **Step 4: Verify** with assertions 11 to 17. Expected: `verify rc=0`. If
      `check_geometry.py` flags gaps only because the page height rescaled the
      units, compare those gaps in pixels by hand and ledger the result.
- [ ] **Step 5: Mutants:** an extra tile action restored; `on-empty` dropped;
      `Overview - Over time` added to `exclude-sheet`. Expected: FAIL on each.
- [ ] **Step 6: Repack, publish, render** Overview at ELA PM2 default.
- [ ] **Step 7: Read.** The roster card is empty under its heading on first
      load; nothing clips at the page bottom; the chart card is unchanged.

### Task 9: My students chip order (§8)

**Files:**

- Create: `$wb/edits/r2_18_chips.py`, `$wb/edits/r2_18_assert.py`
- Output: `$wb/r2/out/18_chips.twb`

- [ ] **Step 1: Write `r2_18_assert.py`.** On the My students sheet that holds
      the reporting-category chip columns, the column order puts "No category
      scores" after every category (an explicit sort on the Category column
      field with that value last).
- [ ] **Step 2: Watch it fail** on `17_action.twb`.
- [ ] **Step 3: Write `r2_18_chips.py`.** Keep the categories' current order.
- [ ] **Step 4: Verify** with assertions 11 to 18. Expected: `verify rc=0`.
- [ ] **Step 5: Mutant:** the sort removed. Expected: FAIL.
- [ ] **Step 6: Repack, publish, render** My students for the `NOTES.md`
      section, ELA and Math.
- [ ] **Step 7: Read.** "No category scores" is the last column in both.

### Task 10: Full review and hand-over

**Files:**

- Create: `$wb/r2/CHECKLIST.md`
- Modify: `$nw` (open the docs PR)
- Delete: `$wt/tests/test_zz_miami_fast_wb_r2.py`

- [ ] **Step 1: Full render pass** on `18_chips.twbx` as published: every render
      the spec's Verification section lists. Read each crop for `####`, `...`,
      missing legend entries, overlaps and literal `[federated` tokens.
      Expected: none. Any number compared in Tasks 2 to 7 re-read once more.
- [ ] **Step 2: Write `r2/CHECKLIST.md`** for the owner: the empty roster on
      first load; a click on each source (each tile, a Levels bar, a Sublevels
      segment, a Learning gains bar, a This year Over time point) fills the
      roster; a Last year point leaves it empty; a second click replaces the
      first; the tooltip line on a bar and a roster cell; the dashed line if
      Task 5 fell back; the Desktop open of the `.twbx`; re-embed the
      credentials.
- [ ] **Step 3: Delete the throwaway harness** and confirm
      `git -C $wt status     --short tests/` is clean.
- [ ] **Step 4: Docs PR.** Push `$nw` and open a PR from
      `.github/pull_request_template.md` with the spec and this plan,
      `Refs #6570`. Expected: the PR shows two files changed.
- [ ] **Step 5: Hand over** in chat: the `.twbx` path, the review copy, what was
      verified by render and by number, what was inferred, the revision before
      the first publish of this round, the extract's `updated_at`, the
      checklist, and the rulings from the ledger. Production stays the earlier
      plan's Task 11, with both confirmations.
