# Enrollment & ADE any-date as-of Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Let every Enrollment & ADE page that has an as-of date use any day in
the school year, not only the 4 presets.

**Architecture:** The As of parameter gains a "Pick a date" member, and a new
date parameter supplies the date. Three existing as-of calculations (totals,
attrition, roster) gain a branch that reads it, clamped to the selected school
year. A label calculation puts the date used in page titles. The change is made
in the page specs and builders, and the whole build chain is rerun from the
untouched base, as the final review fixes were.

**Tech Stack:** Tableau `.twb` XML edited by Python build scripts; the
`tableau-workbook-xml` skill's loop (checkers, repack, gated publish, render);
`tableauserverclient` under pytest for publish and render; BigQuery for one
cross-check.

**Spec:**
`docs/superpowers/specs/2026-12-14-enrollment-ade-draft-dashboard-design.md`,
section _Revision 2026-12-22: any school day as the as-of date_. Background:
`docs/superpowers/specs/2026-10-19-enrollment-ade-data-model-design.md`, Goals.

Paths used below:

- `S` = `/workspaces/teamster/.claude/scratch/enrollment-ade-review-scripts`
  (specs, builders, checkers)
- `B` = `/workspaces/teamster/.claude/scratch/enrollment-ade-review` (base, out,
  renders); run every builder and checker with cwd `B`
- `X` = `/workspaces/teamster/docs/tableau-xml/scripts` (`check_twb.py`,
  `check_geometry.py`, `repack.py`)

## Global Constraints

- Publish only to project `GPA-monitor-temp`, id
  `c74d8e08-b856-4430-a759-ebacb061e376`. The review copy is
  `ZZ-REVIEW Ops Dashboard 2026-12-18`; the probe is
  `ZZ-REVIEW 2026-12-22 E&A any-date PROBE`. Never the Production project.
- Every publish shows only the 4 E&A views: use `test_publish_ea_only`'s
  `keep_only` from `S/tsc_review_session.py.txt`.
- No dbt change. The data views already carry every school day.
- Nothing from this build is committed. Workbook artifacts stay in `S` and `B`;
  the only commits on this branch are this plan and the spec revision.
- Renders that show the roster contain student names: read them locally, never
  post or upload them.
- Edits follow the skill's loop: assertion first and seen failing,
  `encoding= "utf-8", newline=""` on read and write, each anchor asserted once,
  `ET.fromstring` before writing, `check_twb.py --ref base/base.twb`.
- `<devicelayouts>` stays untouched.
- Hand-over order: Anthony makes his Desktop edits on this build's
  `out/final.twbx` after Task 5. No XML edits after hand-over.
- New ids: date parameter `[Parameter 13]`; calcs `cid(42)` (picked date in
  year) and `cid(43)` (as-of label), both on the Enrollment & ADE datasource.
- Copy: As of member `Pick a date`; date parameter caption
  `Date for Pick a date`, default `#2026-12-01#`; title label for a picked date
  `Mon D, YYYY` (e.g. `Dec 3, 2025`).

## Review Focus

1. A picked date outside the selected school year (before its first school day,
   or after its latest data date): the pages snap to that day and never go
   blank. Task 4 case C.
2. The 4 presets render exactly as before. Task 4 cases A and B.
3. A date before some schools' first school day but after others': those schools
   are absent and the rest count. Task 4 case C renders the year's first school
   day; the Definitions text says so.
4. Expected attrition for a picked date uses each region's latest attrition day
   on or before it, so after-attrition figures are never blank for a New Jersey
   region with attrition rows. Task 4 case D.
5. Desktop accepts the hand-built date parameter. Nothing here can prove it; the
   probe proves Server renders it, and Anthony's Desktop open in Task 5 is the
   check.

---

### Task 1: Probe the two unproven pieces

Two things have never been rendered in this workbook: a date parameter set
through the render API, and a calculated field token in a worksheet title.

**Files:**

- Create: `S/probe_asof.py`
- Create: `tests/test_zz_enrollment_ade_review.py` (copy of
  `S/tsc_review_session.py.txt`; deleted in Task 5)
- Output: `B/out/probe-asof.twb`, `B/out/probe-asof.twbx`

**Interfaces:**

- Produces: the title token form and render-API date format later tasks use, or
  a ledgered fallback.

- [ ] **Step 1: Write `probe_asof.py <in.twb> <out.twb>`.** From
      `out/brand.twb`: add `Pick a date` to `[Parameter 7]`'s members; declare
      `[Parameter 13]` (`datatype='date'`, `param-domain-type='any'`,
      `value='#2026-12-01#'`, formula `#2026-12-01#`) in the Parameters
      datasource; add `cid(42)` and `cid(43)` with the formulas in Task 2 Step 4
      to the Enrollment & ADE datasource; put `cid(43)` on Detail of worksheet
      `E&A · Overview - network`, with its column and column-instance in that
      worksheet's dependencies and `[Parameter 13]` in its Parameters
      dependency; prepend the runs `PROBE ` and
      `<[federated.1rg8qei1ow119t15bzi6r14taaop].[none:{cid(43)}:nk]>`, with
      `cid()` from `ea_spec.py` (CDATA, as `title_lines` writes `bp`), to that
      worksheet's title.
- [ ] **Step 2: Check and repack.**
      `uv run python X/check_twb.py out/probe-asof.twb --ref base/base.twb`,
      then
      `uv run python X/repack.py out/probe-asof.twb base/base.twbx out/probe-asof.twbx`.
      Expected: CLEAN; repack OK.
- [ ] **Step 3: Publish and render.** Add `test_probe_asof` to the throwaway
      test: publish `out/probe-asof.twbx` as the probe name with `keep_only` =
      the 4 E&A views, then render `E&A · Overview` 3 times: As of `Today`;
      School year `2025`, As of `Pick a date`, Date `2025-12-03`; the same with
      Date `2025-12-03 00:00:00` if the first leaves the title unchanged. Run
      `uv run pytest tests/test_zz_enrollment_ade_review.py -s -k test_probe_asof -p no:cacheprovider --tb=short`
      with output redirected to a scratchpad file. Expected: title line 1 reads
      `PROBE Today` on the first render and `PROBE Dec 3, 2025` on a pick-date
      render.
- [ ] **Step 4: Rule.** Title shows the label: titles use the field token from
      Task 3 on. Title blank or literal: `Ruling:` replace the title token with
      a one-mark text worksheet `E&A · As-of used` showing `cid(43)` as its mark
      label, placed at the right of each controls row in Task 3. Date never
      applies: `Ruling:` stop and ask, since Task 4 cannot render any pick-date
      case. Ledger the working date string format.

### Task 2: As-of logic

**Files:**

- Create: `S/run_chain.sh`, `S/check_asof.py`, `S/mut_asof.py`
- Modify: `S/ea_spec.py`, `S/sg_spec.py`, `S/build_overview.py`,
  `S/build_schools.py`, `S/build_attrition.py`, and any other builder that
  writes `param_lines` for `[Parameter 7]`
- Snapshot: `B/scripts-pre-asof/` (copy of `S` before any edit, for the final
  review's diff)

**Interfaces:**

- Consumes: Task 1's ruling.
- Produces: `ea_spec.P_DATE = "[Parameter 13]"`,
  `ea_spec.PD = "[Parameters].[Parameter 13]"`, `ea_spec.PICKED = cid(42)`,
  `ea_spec.ASOF_LABEL = cid(43)`;
  `ea_spec.ASOF == ["Today", "Oct 15", "Mar 15", "All year", "Pick a date"]`;
  `check_asof.py <twb> [--part logic|all]`.

- [ ] **Step 1: Snapshot and chain.** Copy `S` to `B/scripts-pre-asof/`. Record
      md5 of `out/brand.twb` and `out/brand-shown.twb`. Write `run_chain.sh`,
      which runs the 6 builders in order (overview, schools, definitions,
      attrition, trends, brand) for both the closed and the `-shown` variant,
      taking each builder's arguments from its own usage line. Run it. Expected:
      both md5s unchanged.
- [ ] **Step 2: Write `check_asof.py --part logic`** with literal expectations,
      not values imported from the specs:
  - `[Parameter 7]` members are exactly `Today`, `Oct 15`, `Mar 15`, `All year`,
    `Pick a date`, in that order.
  - `[Parameter 13]` is declared once in the Parameters datasource with
    `datatype='date'`, `param-domain-type='any'`, caption
    `Date for Pick a date`, value `#2026-12-01#`.
  - `cid(42)`, `cid(1)`, `cid(8)` and the roster's `cid(201)` formulas equal the
    literals in Step 4.
  - Every worksheet whose dependencies hold one of those calcs declares
    `[Parameter 13]` in its Parameters dependency.
- [ ] **Step 3: Run it RED.**
      `uv run python S/check_asof.py out/brand.twb --part logic`. Expected: exit
      1, every item reported missing.
- [ ] **Step 4: Edit the specs.** In `ea_spec.py`: add `P_DATE`, `PD`, the
      member, and
  - `cid(42)` "E&A picked date in year" (date, dimension, ordinal):
    `MAX({FIXED : MIN(IF [academic_year] = PY THEN [date_key] END)}, MIN(PD, {FIXED : MAX(IF [academic_year] = PY THEN [date_key] END)}))`
  - `cid(43)` "E&A as-of label" (string, dimension, nominal):
    `IF PA = 'Pick a date' THEN LEFT(DATENAME('month', [cid(42)]), 3) + ' ' + STR(DAY([cid(42)])) + ', ' + STR(YEAR([cid(42)])) ELSE PA END`
  - `cid(1)`: add `WHEN 'Pick a date' THEN [cid(42)]` before `ELSE`.
  - `cid(8)`: add
    `WHEN 'Pick a date' THEN MAX({FIXED : MIN(IF [academic_year (rpt_tableau__enrollment_attrition)] = PY THEN [as_of_date] END)}, PD)`
    before `ELSE`. No upper clamp: `cid(9)` already takes each region's latest
    attrition day on or before it.
  - In `sg_spec.py`, roster `cid(201)`: add
    `WHEN 'Pick a date' THEN MAX({FIXED : MIN(IF [academic_year] = PY THEN [entry_date] END)}, MIN(PD, {FIXED : MAX(IF [academic_year] = PY THEN [exit_date] END)}))`
    before `ELSE`, inside the existing `MIN(..., TODAY())`; add `[Parameter 13]`
    to its `params`. `PY`, `PA`, `PD` above stand for their `[Parameters].[...]`
    strings; each `params` list gains `P_DATE` where the formula reads it.
- [ ] **Step 5: Edit the builders.** `param_lines` writes `[Parameter 13]` (Step
      2's attributes); every place that writes `param_lines` for `[Parameter 7]`
      writes `[Parameter 13]` too, both in the Parameters datasource and in
      worksheet and datasource dependency blocks whose calcs read it.
- [ ] **Step 6: Mutants.** Write `mut_asof.py <twb> <dir>` writing one
      hand-broken copy per item: member removed; date parameter removed; branch
      removed from each of `cid(1)`, `cid(8)`, `cid(201)`; lower clamp removed
      from `cid(42)`; `[Parameter 13]` dropped from one worksheet's
      dependencies.
- [ ] **Step 7: Rebuild, GREEN, mutants.** `bash S/run_chain.sh`, then
      `check_asof.py --part logic` on `out/brand.twb` and `out/brand-shown.twb`,
      then each mutant. Expected: GREEN on both; every mutant CAUGHT.
- [ ] **Step 8: Regression checks.** The 7 page and brand checkers
      (`check_review_fixes`, `check_overview`, `check_schools`,
      `check_definitions` on both variants, `check_attrition`, `check_trends`,
      `check_brand` on both), `mut_brand.py out/brand.twb mut` 15/15, and
      `check_twb.py --ref base/base.twb` on both variants. Expected: all PASS
      and CLEAN. A checker that compares against a literal the change
      legitimately moves is updated, and the change is ledgered as a `Ruling:`.

### Task 3: Controls, titles, definitions

**Files:**

- Modify: `S/check_asof.py` (`--part all`), `S/mut_asof.py`, `S/ea_spec.py`,
  `S/sg_spec.py`, `S/att_spec.py`, `S/def_spec.py`, `S/build_overview.py`,
  `S/build_schools.py`, `S/build_attrition.py`

**Interfaces:**

- Consumes: Task 1's ruling (title token or `E&A · As-of used` sheet); Task 2's
  names.
- Produces: `out/final.twbx` and `out/final-shown.twbx` for Task 4.

- [ ] **Step 1: Extend `check_asof.py` (`--part all`).** In both variants:
  - A `paramctrl` zone with `param='[Parameters].[Parameter 13]'` appears
    exactly once on each of `E&A · Overview`, `E&A · Schools & grades`,
    `E&A · Attrition detail`, and on no other dashboard.
  - The titles of `E&A · Overview - network`, `E&A · Schools & grades - table`
    and `E&A · Attrition detail - table` carry the `cid(43)` token and no
    `[Parameters].[Parameter 7]` token, and `cid(43)` is on each sheet's Detail
    (or, under the fallback, `E&A · As-of used` sits in each of the 3 controls
    rows).
  - The Definitions method text contains the sentence in Step 3.
- [ ] **Step 2: Run it RED** on the Task 2 build. Expected: the new items fail;
      the logic items still pass.
- [ ] **Step 3: Edit.**
  - Titles: replace `("bp", PA)` in the 3 title specs with a field-token kind
    (`"bf"`) that writes the `cid(43)` instance; `title_lines` in each builder
    learns it; each of the 3 worksheets gets `cid(43)` on Detail.
  - Overview controls row: School year `x=0 w=14000`, As of `x=14000 w=14000`,
    Date `x=28000 w=14000`, Region `x=42000 w=18000`. The note (`x=60000`) and
    the Definitions button stay put, so `build_definitions.py`'s note anchor
    still matches.
  - Schools & grades: `ctrl_params` gains `P_DATE` after `P_ASOF`; widths follow
    from its existing formula.
  - Attrition detail: the controls become `[P_YEAR, P_ASOF, P_DATE]`, 18000
    each.
  - `def_spec.METHOD`'s As-of line gains: "Pick a date uses the Date control. A
    date outside the school year moves to that year's first school day or latest
    data date, and a school that had not opened by the date is left out."
- [ ] **Step 4: Mutants.** Add to `mut_asof.py`: date control removed from one
      dashboard; one title back to `[Parameter 7]`; `cid(43)` off one sheet's
      Detail.
- [ ] **Step 5: Rebuild, GREEN, mutants, regressions.** `run_chain.sh`;
      `check_asof.py --part all` on both variants; every mutant CAUGHT; Task 2
      Step 8's checks again;
      `check_geometry.py out/brand.twb "<dash>" --baseline base/base.twb` for
      `E&A · Overview`, `E&A · Schools & grades`, `E&A · Trends`,
      `E&A · Attrition detail`. Expected: all PASS, CLEAN, geometry OK.
- [ ] **Step 6: Repack.**
      `repack.py out/brand.twb base/base.twbx out/final.twbx` and
      `repack.py out/brand-shown.twb base/base.twbx out/final-shown.twbx`.
      Expected: byte check OK, 0 bare LF; record both md5s.

### Task 4: Publish and render

**Files:**

- Modify: `tests/test_zz_enrollment_ade_review.py` (add `test_render_asof`)
- Output: `B/renders/asof/` and crops

**Interfaces:**

- Consumes: `out/final.twbx`, `out/final-shown.twbx`; Task 1's date format.

- [ ] **Step 1: Publish.** Record the review copy's current revision (REST
      revisions list newest first) as the restore point. Publish
      `out/final.twbx` with `keep_only` = the 4 E&A views. Expected: the live
      views are exactly the 4.
- [ ] **Step 2: Render** Overview, Schools & grades and Attrition detail at the
      size the rev 20 renders used, crop the KPI tiles, tables and titles, and
      read each crop.
  - Case A (regression): School year `2026`, As of `Today`. Expected: data crops
    pixel-identical to the rev 20 renders in `B/renders/`; titles read
    `as of Today`.
  - Case B (equivalence): School year `2025`, Pick a date `2025-10-15` against
    As of `Oct 15`; and Pick a date `2026-03-15` against `Mar 15`. Expected:
    tiles, by-region table, Schools & grades table and attrition table
    pixel-identical between each pair; titles read `Oct 15, 2025` and
    `Mar 15, 2026`.
  - Case C (snap): School year `2025`, Pick a date `2024-01-10`. Expected: title
    shows the year's first school day from BigQuery (`MIN(date_key)` for
    academic year 2025 in `rpt_tableau__enrollment_ade_daily`) and no tile is
    blank. School year `2026`, Pick a date `2027-05-01`. Expected: title shows
    the latest data date and data crops match case A's.
  - Case D (mid-month): School year `2025`, Pick a date `2025-12-03`. Expected:
    by-region Enrolled equals the BigQuery query below for each region, and New
    Jersey's after-attrition figures and the attrition table are not blank.
  - Case E: `out/final-shown.twbx` panel open (publish it, render, then
    republish `out/final.twbx` so the review copy ends closed). Expected: the
    As-of method line is not clipped.

  ```sql
  with
      as_of as (
          select location_key, max(date_key) as date_key,
          from `teamster-332318.kipptaf_tableau.rpt_tableau__enrollment_ade_daily`
          where academic_year = 2025 and date_key <= '2025-12-03'
          group by location_key
      )

  select d.region_name, sum(d.n_students_enrolled) as enrolled,
  from `teamster-332318.kipptaf_tableau.rpt_tableau__enrollment_ade_daily` as d
  inner join
      as_of on d.location_key = as_of.location_key and d.date_key = as_of.date_key
  where d.academic_year = 2025
  group by d.region_name
  ```

- [ ] **Step 3: Ledger** each case's result, the restore point, and the new
      revision numbers.

### Task 5: Hand over

**Files:**

- Modify: `B/review-guide-draft.md` (the As of bullet)
- Delete: `tests/test_zz_enrollment_ade_review.py` (archive the updated copy as
  `S/tsc_review_session.py.txt` first)

- [ ] **Step 1: Review guide.** The As of bullet lists `Pick a date` and the
      Date control, and says a date outside the school year moves to its nearest
      day. Expected: no other line changes.
- [ ] **Step 2: Archive and delete the throwaway test.** Expected:
      `ls tests/test_zz_enrollment_ade_review.py` reports no such file.
- [ ] **Step 3: Hand over** `out/final.twbx` to Anthony for his Desktop edits,
      with: what was verified (cases A to E), what was inferred, the restore
      point and new revisions, the probe workbook left in `GPA-monitor-temp`,
      and the human checks: Desktop opens the file (the date parameter is
      hand-built), the Date control's calendar works, a roster row click under
      Pick a date, and, optionally, setting the Date parameter's "value when
      workbook opens" in Desktop.

## Final review

Run after Task 4 and before Task 5, so fixes land, and can be re-rendered with
the throwaway test, before hand-over. Dispatch one reviewer on the most capable
model with `diff -ru B/scripts-pre-asof S`, this plan, the spec revision, the
Review Focus section, and the ledger's `Ruling:` lines. Critical and Important
findings get one fix pass, each fix RED then GREEN with the full checker set
rerun and the affected Task 4 cases re-rendered.
