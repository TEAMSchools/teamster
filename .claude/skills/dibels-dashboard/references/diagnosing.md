# Diagnosing and verifying

What to do before reporting a gap, and the checks a field change runs before
anyone trusts it.

## What's in here

- Explain a gap before reporting it
- Tested yesterday, Not Tested this morning: compare build times first
- A whole region missing: read Amplify's file before tracing any join
- Not Tested here, but Amplify shows a score: check the collision warn tests
- Two Benchmark sittings in one window: the SIS-grade one wins
- Round Incomplete in the marts: undated sittings sit on the window's last day
- In the extract but not on the dashboard: three causes outside the SQL
- The dashboard's BANs against the extract: a QA baseline
- SY2026-2027 header rename: null ids are a column move, not missing data
- Verifying a year that is not in prod yet -- go to the source
- "It should match prod" means diff every column, not the row count
- Check the paste before anyone trusts it
- Every field change runs this check sequence before you report it
- The PM branches cannot match prod's row count, and should not
- PM probe rows: a baseline, and what an ungated count looks like
- A student's two grade columns can disagree -- known, and not fixable
- A stale dev relation will hide a filter you removed
- Comparing two builds: one roster row can flip, and one query cannot hold both
- The expectation bridges against the dashboard: a QA baseline
- PM rows on the expectation bridge: a baseline
- PM scores in the fact against the dashboard: a baseline
- Cube against the dashboard: roster, growth, Internal verdict and ⏳, a
  baseline
- A view built with its upstream unselected reads prod

## Explain a gap before reporting it

Missing DIBELS data usually has a boring, checkable cause, and this model has
the calendar that explains most of them. **Before presenting an absence as a
finding, a limitation, or a constraint on someone's plan, spend the one query it
takes to find out why.** Both of these were stated to the user as facts to work
around, and both dissolved on a single lookup:

- "Miami has no AY2026 BOY scores yet, so its calculations cannot be verified."
  `reporting__terms` says Miami's BOY window is 9/8 to 9/25 and the date was
  9/6. It had not opened. The other three regions opened in mid-August, which is
  why only they had scores. Nothing to plan around -- it resolved that week.
- "`grade_band` also holds `ES` and `MS`, so how should the CTE treat them?"
  Those rows are AY2010-2022 and expected assessments starts at AY2023, so they
  can never reach the model on the year join. The question was moot.

The checks worth reaching for first, in order: is the window open yet
(`reporting__terms` dates against `current_date`), is the year switched off
(`assessment_include`), does the region run that measure at that grade at all
(the T&L doc), and does the year even overlap the other side of the join.

`rpt_gsheets__dibels_pm_goal_setting` returning zero rows is the same class of
thing -- it filters `academic_year = current_academic_year`, so it is empty
whenever the new year's PM calendar has not been entered. Empty is the expected
state mid-rollover, not a defect.

## Tested yesterday, Not Tested this morning: compare build times first

`int_assessments__dibels_pm_expected` and
`int_assessments__benchmark_expected_tests` build once a night on a cron, set in
their properties yml, meant to fall between Amplify's daily file and the
Literacy Dashboard's morning refresh. Nothing holds either build for the file:
Amplify's scores reach them through `int_assessments__dibels_all_assessments`, a
view, so the cron condition's in-progress guard never sees the Amplify models.
When the file loads after the tick, the table keeps the previous day's scores
and the refresh copies them. A class that tested yesterday then reads Not Tested
for a day, every student at once; the scores appear on the next morning's
refresh.

Before tracing any join, compare the latest materialization time of
`int_amplify__mclass__pm_student_summary` (or
`int_amplify__mclass__benchmark_student_summary`) with the intermediate's last
build in Dagster. If the Amplify model finished second, that is the cause. To
fix today's dashboard, rematerialize the intermediate and then refresh the
Literacy Dashboard extract. If it recurs, the file is landing later than the
tick: move the tick as the comment on the cron says.

Dead end: the BigQuery MCP cannot read `INFORMATION_SCHEMA.JOBS_BY_PROJECT`
(access denied), so take build times from Dagster materializations, not job
history.

## Not Tested here, but Amplify shows a score: check the collision warn tests

Before tracing any join, check the uniqueness warn tests on
`stg_amplify__mclass__sftp__benchmark_student_summary`,
`stg_amplify__mclass__sftp__pm_student_summary` and
`stg_amplify__mclass__sftp__pm_student_summary_aimline` in the amplify package.
A collision there means Amplify filed 2 results under 1 student ID, or 2
benchmark sittings on 1 day, and the mCLASS intermediates (for the aimline file,
its kipptaf staging model) dropped every row in it on purpose. Do not "restore"
the rows in SQL or pick one of them. The fix is in mCLASS: Amplify or the school
moves the result to the right student, and the next load brings it back. The
drop changes reported counts, so it is a business rule: Anthony Walters confirms
it with T&L or replaces it. It covers same-day sittings at 2 grades too, which
the data team treats as mistakes.

## Two Benchmark sittings in one window: the SIS-grade one wins

When a student has 2 sittings in one Benchmark window, the models keep the one
at the student's SIS grade, even if the other has more scores. Only when neither
matches does the later one win. This is academics' rule (approved under #6508,
built in #6606), not a bug: do not switch `rn_sitting` back to "latest". The
SIS-grade sitting can hold fewer scores than the other, such as Maze only. Then
the student shows no composite for that window and gets no PM rows from it.

## Round Incomplete in the marts: undated sittings sit on the window's last day

A Benchmark sitting with measure scores but no Composite comes from Amplify with
no `client_date` and no `sync_date`. The dashboard counts these students Round
Incomplete and averages their measure scores. The scores fact keeps them too:
`assessment_date_key` is the window's last day and `test_date_key` is null. Do
not "fix" the null test date with an anchor, and do not filter the fact on
`test_date_key is not null`: that drops these students and Round Incomplete
reads 0 again, with Not Tested above the dashboard. Until 2026-12-21 the fact
did exactly that. The rule and the query are under _A Benchmark sitting with no
Composite has no date_ in the reference document's _Known issues_.

Baseline, 2026-12-21, undated Benchmark sittings in
`int_assessments__dibels_all_assessments` (any section): AY2025 BOY 161
students, MOY 92, EOY 59; AY2026 BOY 90. 0 of those rows is a Composite. With a
resolved section, AY2026 BOY: 43 students (cube-match diagnosis, 2026-12-18).

After, 2026-12-21 (dev build of `fct_assessment_scores_enrollment_scoped`
against prod): DIBELS Benchmark rows with a null `test_date_key`, all measure
rows, each on its administration's `window_end_date`: AY2025 BOY 278 rows and
143 students, MOY 155 and 85, EOY 85 and 58; AY2026 BOY 171 and 74. Of the 74,
44 are on the expectation scaffold and 30 are outside it. 0 rows already in the
fact changed date, reporting quarter or section.

## A whole region missing: read Amplify's file before tracing any join

When the calendar checks above pass and an entire region still has no scores,
**the export itself is the first suspect, not the pipeline.** On 2026-09-15 I
gave the user three wrong causes for Miami's empty AY2026 dashboard -- a missing
union member, a crosswalk gap, then the `is_self_contained` exclusion -- before
checking the top of the hierarchy, where the answer was sitting: Amplify's
SY2026-2027 export contained no Miami schools at all on that date.
`is_self_contained` was the wrong cause for that incident, but it is a real
trap: keep `is_self_contained is not true`, because `not is_self_contained`
drops every Miami row (Focus records no self-contained placement). By 2026-09-22
Amplify had added 4 Miami schools back under a new `district_name`,
`Kipp Florida` (the NJ schools moved to `Kipp New Jersey`). The export moves
under you; re-run the query, do not trust the last answer.

Run this before anything else:

```sql
select
    school_year,
    district_name,
    school_name,
    count(*) as n_rows,
    count(distinct student_primary_id) as n_students,
    cast(max(sync_date) as string) as last_sync,
from `teamster-332318`.kippnewark_amplify.benchmark_student_summary
where school_year = '2026-2027'
group by school_year, district_name, school_name
order by school_name
```

That is the external over the landed file -- the top of the hierarchy, no
dependencies. Swap the year to see the contrast with SY2025-2026.

Four rules for this class of question:

- **`kippmiami_amplify` is deliberately absent from the union.** Amplify exports
  one network account and it lands in `kippnewark`'s bucket; region comes from
  `int_people__location_crosswalk`. Do not "fix" the union.
- **Amplify renames schools between years, and the rename is not the bug until
  you prove it.** `Kipp Hatch Middle` became `Kipp Hatch Academy` and
  `Kipp Sumner Elementary` became `Kipp Sumner Academy` for SY2026-2027; the
  crosswalk absorbed both. A rename it misses produces a **null region**, not
  missing rows -- so compare row counts layer by layer and check for null
  regions before concluding anything. Identical counts across layers means
  nothing is being dropped at the join. Example: `Kipp Legacy Elementary` and
  `Kipp Legacy Middle` (Miami, ~205 students) arrived in the SY2026-2027 file
  with no crosswalk row and read as null region until Ops added them to the
  sheet on 2026-09-22. The fix is a sheet row, not dbt; verify it by reading the
  sheet external through ADC (the MCP cannot), then wait for the staging
  rebuild.
- **Confirm by student number, not by school name.** Matching the file's student
  id against enrollment rules out a rename entirely, because it never touches a
  name. That is the check that actually closes the question. Which column holds
  the id depends on the year -- see the header rename below.
- **Reading the raw SFTP file is available and cheap.** A throwaway pytest (root
  CLAUDE.md _Tooling_) using
  `SSH_RESOURCE_AMPLIFY.process_config_and_initialize()` plus
  `setup_for_execution(build_init_resource_context())` can list the tree and
  download a file. Do not report an export as empty without it when the question
  is whether the vendor sent the data. Print aggregates only, never student
  rows.

Two facts about the remote layout, current as of 2026-09-15: SY2025-2026 files
live under `/25-26/BM` and `/25-26/PM` while SY2026-2027 files are at `/BM` and
`/PM`, and every file is a daily cumulative snapshot (704 of them), so the asset
takes the newest match by mtime. Since 2026-09-22 the kippnewark assets list the
`/YY-YY/<BM|PM>` archive directory when the current directory has no match for
the partition (`archive_remote_dir` in the kippnewark assets module), so a
closed-year re-pull works and a just-closed year still resolves while Amplify
has not moved it yet. The sensor still matches only `/BM` and `/PM`; it never
triggers on the archive folders. Amplify keeps refreshing the archived year
daily (2026-09-22: the newest `/25-26/PM` file was dated 2026-09-21), so a
re-pull lands a newer snapshot of the same export.

## In the extract but not on the dashboard: three causes outside the SQL

When `rpt_tableau__dibels_dashboard` has the rows and the Literacy Dashboard
does not show them, check these before touching dbt. All three came up on
2026-09-28, the day Miami first reached the extract.

- **The data source filter `User Filter 1 - Region` is row-level security.** It
  maps each Tableau group (and a few named users) to the regions that group may
  see. Miami was on none of the lists, so it was hidden from everyone, even on a
  new sheet with nothing else on it. A region joining the extract needs adding
  to every group that should see it, in Desktop. A render through the Tableau
  MCP runs as one fixed identity, so it cannot prove what another group sees.
- **A new extract column needs the extract recreated, not refreshed.**
  `benchmark_goal_gap` did not appear in the Data pane after a refresh; it
  appeared once the owner recreated the extract.
- **The workbook filters `enroll_status = 0`, the student's status today.** The
  extract keeps 0, 2 and 3; the filter is on the Tableau sheets. On a completed
  year it keeps only students still enrolled, in every region; Miami's past
  years follow the same rule since
  [#5607](https://github.com/TEAMSchools/teamster/pull/5607). It is not a
  workbook bug; do not widen the filter to 2, which adds every student who
  transferred out.

After any publish, render the dashboard with no `viewFilters` and read the
filter bar. Desktop saves the filter state at publish time; a Region filter left
on one region shipped as the default once on 2026-09-28.

- **Rendering the Aimline pages at Measure or Round needs a filter too.**
  Setting `Aimline Granularity Parameter` through the render API leaves the
  `Granularity Options` filter on its Measure Standard value, so every tile
  renders blank, and two blank renders compare equal. Pass
  `vf("Granularity Options", ...)` as well: a measure code such as `NWF` at
  Measure, `Select from Admin Window (Current)` at Round.
- **Make a calc-only change in web authoring on the production workbook,** not a
  REST API publish. An API publish drops embedded credentials (the
  `tableau-workbook-xml` skill, `references/build-workflow.md`), and this
  workbook's three BigQuery connections carry them, so its extract refresh would
  fail. Verify a web-authoring change afterwards by downloading and rendering.

## The dashboard's BANs against the extract: a QA baseline

The Aimline BAN tiles follow the Granularity selector, whatever the Comparison
Item is set to (see `aimline-method.md` -> The switcher grid). At the default,
Measure Standard, they count `aimline_category`, except the ⏳ tile, which
counts students still testing from `round_test_status` and
`measure_test_status`. To QA them at that granularity, run the same filters as
the Region Overview - Aimline sheets and compare with a render:

```sql
select
    count(distinct student_number) as ban_denominator,
    count(distinct if(aimline_category in ('Meeting Aimline, Not Yet at Benchmark', 'Meeting Aimline, Meeting Benchmark'), student_number, null)) as ban1_meeting,
    count(distinct if(aimline_category = 'Below Aimline', student_number, null)) as ban2_below,
    count(distinct if(missed_aimline_consecutive = 1, student_number, null)) as ban3_missed_twice,
    count(distinct if(aimline_category = 'Meeting Aimline, Not Yet at Benchmark', student_number, null)) as ban4_hidden_risk,
    count(distinct if(round_test_status = 'Round Incomplete' and measure_test_status = 'Tested', student_number, null)) as ban5_incomplete,
    count(distinct if(aimline_category = 'Not Tested', student_number, null)) as ban7_not_tested,
from `teamster-332318`.kipptaf_tableau.rpt_tableau__dibels_dashboard
where
    academic_year = 2025
    and model_type = 'Aimline'
    and enroll_status = 0
    and grade_level_int between 3 and 8
    and expected_round_selection = 'BOY->MOY: R3'
    and expected_measure_standard = 'Decoding (NWF-WRC)'
```

Measured 2026-09-28, all regions: 336 students; 86, 192, 152, 60, 36 and 22. The
render matched every tile. These counts drift without any code change, because
`enroll_status` is the student's current status. #5607 also moved Miami's AY2025
students to their current status, and the baseline predates scoring the measures
of partial rounds, which moves students still testing into tiles 1, 2 and 4.
Re-measure before comparing with this baseline.

## SY2026-2027 header rename: null ids are a column move, not missing data

Amplify dropped the parenthetical qualifiers from the id headers in the
SY2026-2027 BM and PM files, so `slugify` produced new column names:
`student_primary_id_studentnumber` -> `student_primary_id`,
`enrollment_teacher_staff_id_teachernumber` -> `enrollment_teacher_staff_id`,
`assessing_teacher_staff_id_teachernumber` -> `assessing_teacher_staff_id`,
`secondary_student_id_stateid` -> `secondary_student_id`,
`additional_student_id_primarysisid` / `_sisid` -> `additional_student_id`. Each
year populates only its own column.

Two failure shapes follow from it, and they look different:

- **BM**: the Avro schema already carried both names, so the new column landed
  in the warehouse with values and the old one went null. The staging model
  coalesces the two columns. A repeat fails the staging `not_null` gate on the
  id. That gate exists because the benchmark intermediate drops all-null-id rows
  as collisions, which would otherwise show every student as Not Tested with no
  failed build.
- **PM**: the Avro schema (`PMStudentSummary` in
  `src/teamster/libraries/amplify/mclass/sftp/schema.py`) lacked the new names,
  so `fastavro` dropped the columns and SY2026-2027 PM rows had NO id column at
  all. The 5 fields were added to the schema on 2026-09-22 and both PM
  partitions were re-pulled that day. The PM staging model keeps the OLD names
  in its contract and folds each new column into its old one; the new
  `additional_student_id` maps to `additional_student_id_sisid`, because that is
  the column SY2025-2026 PM rows fill (61,387 of 61,387; `_primarysisid` is
  empty). The re-pull alone broke prod: `select *` passed the 5 new columns
  through and the contract failed with "missing in contract". Any future Avro
  field add on a contracted `select *` staging model needs the staging change in
  the same deploy as the re-pull.
- **Miami school ids went alphanumeric in SY2026-2027** (`2332A`, `2008A`), so
  the PM `cast(school_primary_id as int)` failed with `Bad int64 value`. Both PM
  staging models now keep it as a string, like BM. The user chose this over
  `safe_cast` on 2026-09-22 so the vendor id is not silently nulled. The kipptaf
  PM intermediate casts both coalesce inputs to string, so it works whether a
  district copy is still int64 or already string. Nothing downstream joins on
  `school_primary_id`; region and school come from the crosswalk on
  `school_name`.

A `dibels8_PM_CUSTOM_2026-2027` aimline file was not on the server as of
2026-09-22; that asset partition is expected to be missing.

## Verifying a year that is not in prod yet -- go to the source

When you need to check something about an academic year whose rows are not in
prod (or not pasted into the sheet yet), **verify against the document the rows
came from, not against rows you generated**. Your own generated output is a
transcription; checking it against itself proves nothing about the source.

The T&L PM rounds document is that source:
<https://docs.google.com/document/d/12ZDlAJY_IgSS4yElBAFWouJ6_M8982j1Fb1B93-INjU>

For **benchmark** goals -- the foundation goals paste, not PM rounds -- the
academics source is a separate sheet:
<https://docs.google.com/spreadsheets/d/1-fLmFQz94yAuotVYkzTxOxv6O129V3I2LDhdPY16HIc>

Academics replace this each year, so re-read it rather than trusting the values
recorded here, and update this link if they move it.

**Reading it needs ADC from Python -- both MCP routes fail.** The BigQuery MCP
cannot read Sheets externals
(`.claude/context/claude_ai_Google_Cloud_BigQuery.md`), and the **Drive MCP
reads it, then `check-output.sh` redacts the whole response** as containing a
high-entropy string, which any real spreadsheet has somewhere.
`read_file_content` and `get_file_metadata` both come back as
`[redacted: secret material]` with no content.

What works is `scripts/read_sheet_tabs.py`, which requests
`spreadsheets.readonly` and `drive.readonly` through ADC and writes each tab to
a local TSV:

```bash
uv run --with google-api-python-client --with google-auth python \
    .claude/skills/dibels-dashboard/scripts/read_sheet_tabs.py \
    <spreadsheet_id> .claude/scratch dibels
```

The third argument filters tabs by substring, which matters on the academics
workbook -- it carries 15+ tabs and only `DIBELS Goals` is the goal source. Then
Read the TSVs.

Two things that make it work, both easy to undo by accident. It prints only tab
names and row/column counts, never cell values, so the output scanner has no
payload to catch -- if you add a line that echoes sheet contents, the whole run
gets redacted again. And keep the output directory free of UUIDs: passing a path
containing the session id redacts the run, because the scanner reads the UUID
itself as high-entropy.

What the sheet decides:

**Grades 6-8 are goal-set at EOY only.** Verified identical in AY2025 and
AY2026: grades K-5 carry both MOY and EOY foundation goals, grades 6-8 carry EOY
alone. This is academics' intent, not a truncated paste -- confirm the shape
before reporting a gap.

The BM calculation fills the gap from EOY.
`int_assessments__dibels_all_assessments` sets `benchmark_goal_season` to the
goal season a row is measured AGAINST, which is the NEXT one: a BOY row carries
`MOY`, an MOY row carries `EOY`, an EOY row carries null.
`rpt_gsheets__dibels_bm_goals_calculations` joins
`a.benchmark_goal_season = f.period`, so a BOY row needs an MOY foundation goal.
It reads `int_assessments__benchmark_goals`, which adds an MOY copy of the EOY
goal for every (year, region, grade, population, goal type) that has no MOY row
of its own, so grades 6-8 at BOY are measured against their EOY goal. K-5 are
untouched: they carry a real MOY goal.

Consequence for the rollover: a year's first BM Goals paste covers K-8. Before
that fallback (commit `b9c2f814fc`, 2026-09-14) it covered K-5 only, so compare
a region's paste date with that date. The AY2026 rows were replaced in full on
2026-09-15, after the change (`goal-setting.md` records why) (measured
2026-09-14: 49 rows, BOY, grades 0-5, 16 schools), so a BOY paste taken before
the change is missing 6-8 by design, not from a broken foundation paste.

**Reading the foundation goals columns.** Two columns decide which goal a row
gets, and neither name says so on its own:

- `period` is the administration the goal is FOR -- an `MOY` row is the goal for
  the MOY administration, an `EOY` row the goal for EOY. It is not the date the
  goal was set.
- `grade_goal_type` selects WHICH foundation aggregate applies: `At/Above` or
  `Well Below`. On the assessment side the counterpart is
  `foundation_measure_standard_level`, the student's own composite bucket, and
  `rpt_gsheets__dibels_bm_goals_calculations` joins the two so a student is
  measured against the aggregate matching their level.

K-2 is the only band with `grade_range_goal` populated. Verified against AY2026:
grades 0-5 have 6 MOY and 6 EOY rows each, grades 6-8 have 0 MOY and 6 EOY, and
only grades 0-2 have non-null range goals.

**Do not treat the AY2025 `bm_goals` tab as a specification.** Its grades 6-8
rows at `period = 'BOY'` were hand-filled before the calculation reused the EOY
goal, and they carry errors that prove it: Paterson grade 6 reads `0.53` against
a foundation EOY of `0.30`, and grade 7 reads `0.34` against `0.33`, both of
them Newark's value. The tab is a manual-freeze record; check a goal against the
foundation goals sheet, not against that tab.

Separately, Miami's rows in that tab before AY2026 were entered by hand, with no
foundation goals behind them. From AY2026 Miami has foundation goals and goes
through the same lineage as NJ.

It is a Google Doc, not a Sheet, so
`mcp__claude_ai_Google_Drive__read_file_content` returns the whole thing with
its region headings intact (`# Newark & Paterson`, `# Camden`, `# Miami`) --
provenance comes for free, unlike the multi-tab Sheet problem described in
`.claude/context/claude_ai_Google_Drive.md`. It reads as the USER's identity, so
it works even when the doc is not shared with the ADC service account.

Worked example. Asked whether SY26-27 would repeat SY25-26's null
`benchmark_goal` rows (Miami testing Word Reading at grades 4-5, above its 0-3
goal range, and Reading Accuracy at grade 0, below its 1-8 range), checking the
generated rows said no. Confirming against the doc is what made that answer
trustworthy: Miami's SY26-27 set has no Word Reading at any grade, and Kinder
gets PSF and NWF only. The single Word Reading combo in SY26-27 is Newark and
Paterson's Kinder at rounds 7-8, which `dibels_goals_long` does cover.

`stg_google_sheets__dibels_goals_long` carries no `academic_year` -- goals are
year-agnostic, so its coverage table serves every year at once. A year "clears"
by having its measure/grade/season combos land inside that one table.

**That table is University of Oregon's, not ours, and it has not changed
since 2020.** Verified against UO's own PDF, which states
`Goals Updated: July 2020` and `Reformatted: October 2025`:
<https://dibels.uoregon.edu/sites/default/files/2026-06/dibels-benchmark-goals-all-grades.pdf>
Do not read the `2026-06` in that path as a new edition -- it is the CMS upload
folder for the 2025 reformat, and the goal values are still 2020's. The PDF also
confirms the coverage boundaries are the assessment's design rather than a
transcription gap: Word Reading appears only in the Grades K-3 section with no
Grades 4-8 table at all, ORF Accuracy leaves the three Kinder columns blank, and
Maze leaves Kinder and First blank. `stg_google_sheets__dibels_goals_long`
matches that exactly -- WRF 0-3, ORF-Accuracy 1-8, Maze 2-8 -- so treat the
sheet as a faithful copy rather than something to extend. So a missing goal is
never a KTAF data-entry gap to fill -- UO defines no goal where the measure is
not designed to be administered at that grade (Word Reading is a K-3 measure;
Reading Accuracy needs oral reading, so not kindergarten). A null
`benchmark_goal` downstream therefore means **a measure was assigned outside its
valid grade range** on the Expected Assessments sheet. Raise it with academics
as a testing-assignment error; do not propose adding rows to the goals table,
and do not treat the null as noise -- it makes the at-or-above-benchmark
comparison unevaluable, which is exactly the test that separates On Track &
Meeting Aimline from Meeting Aimline, Not Yet at Benchmark.

## "It should match prod" means diff every column, not the row count

When the user says a model should match prod, a row-count and key-set comparison
is not enough -- and on a model whose prod copy is fanned out, the counts cannot
match by construction anyway. Compare `distinct` full rows, then join on the key
and `countif(p.col is distinct from d.col)` per column. On the internal
`pm_expectations` port that check passed on `round_number`, `month_round`,
`start_date`, `end_date`, `pm_round_days`, `pm_days`, `pm_goal_include` and
`benchmark_goal`, and isolated the entire delta to two window columns -- which
is what identified the cause in one query instead of a model-by-model hunt.

**Which years and grades are live is a sheet decision, not a SQL one.**
`assessment_include` is the off switch: null means live, non-null means
excluded, and consumers express that as `assessment_include is null`. Do not add
year filters to the model -- flip `assessment_include` instead. Currently off:
all AY2024 PM rows on V1 (the by-levels range starts at AY2025), and 99 AY2023
Benchmark rows (upper grades did not sit Benchmark that year).

## Check the paste before anyone trusts it

Four checks against `stg_google_sheets__dibels_pm_goals` after a rebuild. The
failure modes are paste-shaped -- a fanned-out source, a shifted column, a
partial selection -- and these catch all of them.

1. Rows equal distinct rows on `academic_year`, `region`, `admin_season`,
   `assessment_grade_int`, `measure_standard`, `round_number`.
2. Each season's last round equals `benchmark_goal_padded`. The calculation pins
   it there, so a deviation is a paste problem, not rounding.
3. Every earlier round equals the running sum of `round_growth_words_goal`.
4. `benchmark_goal` equals `goals_long.grade_level_standard`, and
   `benchmark_goal_padded` that plus three -- confirms the row landed against
   the right measure and grade, not just that the arithmetic is self-consistent.

Known state as of this branch: AY2025 passes all four but for one row whose last
round sits 11 words under target; AY2024 has 24 rows off on check 2 and 8 on
check 3, which is hand arithmetic from before the automation rather than a
defect. Show the AY2025 row to academics rather than fixing it -- the sheet
records what the goals were.

## Every field change runs this check sequence before you report it

Standing instruction from the dashboard owner (Anthony Walters), 2026-09-19,
after a week in which unverified model changes made the Tableau build harder
than the data warranted. Run ALL of it after ANY column add, rename, drop or
logic change in the DIBELS chain. Do not report a change as done on a subset.

1. **Read back what changed.** `git diff --name-only`, then `git diff` on the
   SQL. A scripted edit is not evidence it landed where intended.
2. **Union-branch balance**, whenever `rpt_tableau__dibels_dashboard` is
   touched:
   `uv run python .claude/skills/dibels-dashboard/scripts/diff_union_branches.py <abs path>`.
   All three branches must report the same projection count and **0 mismatched
   ordinals**. BigQuery binds UNION ALL by POSITION, so a column added or
   removed on one branch needs the same on the other two.
3. **Contract column count matches the SQL.**
   `grep -c "^      - name: " <properties yml>` against the projection count
   from step 2. A rename can silently leave a DUPLICATE entry when the new name
   already exists in the yml; grep the new name and confirm it appears once.
4. **Dev build, green.** From the main checkout:

   ```bash
   uv run dbt build --project-dir <worktree>/src/dbt/kipptaf \
     --favor-state --defer --state /workspaces/teamster/src/dbt/kipptaf/target/prod \
     --select <every changed model and its extract>
   ```

   `--favor-state` ALONE is not enough -- it does not shadow a stale personal
   dev copy, and this chain has one (`int_amplify__mclass__pm_student_summary`
   in at least one developer schema predates the `device_date` rename, failing
   with `Name device_date not found inside p`). `--defer --state` is what fixes
   it, and from a worktree the state path must be ABSOLUTE.

5. **Dev values against prod.** Query `zz_<user>_kipptaf_tableau` and
   `kipptaf_tableau` side by side, grouped by `model_type`, counting each
   distinct value of the changed column including nulls. For a rename or a
   refactor every cell must match exactly; for a logic change, the deltas must
   be the ones you intended and no others.
6. **Column presence.** `INFORMATION_SCHEMA.COLUMNS` on the dev relation -- the
   new name present, the old name absent.
7. **Lint** per root CLAUDE.md _Linting_.
8. **Update this skill and the reference document in the same turn**, not later.
   Also flag any Tableau workbook exposure you could not verify -- the
   datasource is embedded and VizQL returns 500 on those, so a dropped or
   renamed column breaks a bound calc SILENTLY on the next extract refresh
   rather than erroring. That check needs a human in Desktop.

`dbt` and `trunk` output both trip the output scanner on high-entropy strings
and come back fully redacted. Redirect to a file and pull specific patterns
(`grep -oE "PASS=[0-9]+|ERROR=[0-9]+"`) rather than re-running to see it.

## The PM branches cannot match prod's row count, and should not

Do not treat a PM row-count difference against prod as a regression to fix. The
branches drop scores from students who were never PM-eligible. Measured on
AY2025, prod carried 8,253 such rows -- 8,170 for 3,024 students whose composite
was At/Above Benchmark, and 83 for 28 students with no benchmark row at all.

Those students were already invisible downstream -- the participation roster and
the dashboard each re-derive eligibility independently, and both return zero
rows for them. Verify that before accepting the drop, then treat the change as
consolidating one gate from three places to one.

## PM probe rows: a baseline, and what an ungated count looks like

Measured 2026-12-07 on the probe-grain build (#6611), PM rows of
`int_assessments__dibels_all_assessments` by academic year:

| Year | Probes | No round | Best in a round (`rn_highest = 1`) |
| ---- | -----: | -------: | ---------------------------------: |
| 2022 |     22 |       22 |                                  0 |
| 2023 | 23,956 |   23,956 |                                  0 |
| 2024 | 40,018 |   14,081 |                             25,396 |
| 2025 | 67,984 |    9,020 |                             56,949 |
| 2026 | 38,716 |    4,886 |                             32,800 |

AY2024 probes do get rounds: the Expected Assessments sheet holds AY2024 rows,
but every one is switched off with `assessment_include`, so neither gate keeps
an AY2024 probe. No round means `After EOY` or a day outside every window.

Probes that tie on the pick's order (same student, measure, day and score): 88
groups in AY2025, 47 in AY2026. Tied probes never differ in `aimline_status` or
`sync_date`, so the `probe_number desc` tie-break changes no verdict. Before it,
64 gated rows (36 Internal, 28 Aimline) flipped between builds on
`probe_number`, `total_number_of_probes` and `sync_date` only; exclude those 3
columns when comparing against a build from before #6611.

The same build matched prod on every reported number: each gated method's probes
against prod's per-method rows (Internal 63,853, Aimline 61,778), the results
union against the 2 models it replaced, the roster (170,330), and both PM
expected intermediates by fingerprint. The dashboard matched too: 654,042 rows,
0 differing, at 22:40 UTC.

Getting that dashboard match took 2 corrections, and the next comparison needs
both. A plain dev-against-prod diff showed 67 and 39 differing Benchmark rows,
and none of them came from the change. Prod's
`int_assessments__benchmark_expected_tests` and
`int_extracts__student_enrollments_subjects` are tables that were built before
their upstreams refreshed, while the dev build read the fresh upstreams.

- Compare against prod's stored view SQL
  (`INFORMATION_SCHEMA.VIEWS.view_definition` of
  `rpt_tableau__dibels_dashboard`) instead of the prod view's rows. Replace each
  stale table in that SQL with the model's own compiled SQL, its refs pointed at
  prod schemas, so both sides read the same live upstreams.
- Rebuild dev and run the comparison in 1 command. Prod rebuilt the benchmark
  summary 2 minutes after a dev build, and that alone moved 14 rows.

Select from `int_amplify__mclass__pm_student_summary` down, not from
`all_assessments`. With `--favor-state`, an unselected changed upstream resolves
to prod's old copy, and the build fails on a missing column.

A PM count well above the best-in-round column above means the reader skipped
its method gate (`model-architecture.md` -> PM rows are 1 per probe).

When you test the probe-key grain test locally, run `dbt test` without
`--favor-state` after a dev build. With it, the test reads the prod relation,
which until #6611 merges holds a row per method, and reports about 62,000
duplicates that are not there.

## A student's two grade columns can disagree -- known, and not fixable

On a PM row, `assessment_grade` comes from the score side (the grade the probe
was administered at) and `assessment_grade_int` comes from the benchmark side
(the grade the student was benchmarked at). A student who changes grade level
mid-year has both, and they differ. Measured on AY2025: one student, four rows,
`assessment_grade = '4'` against `assessment_grade_int = 3`.

**This is known and accepted. Neither column is wrong** -- the student really
did sit their benchmark at one grade and their progress monitoring at another.
Do not "fix" it by sourcing both from one side. Both from the score side matches
prod, but the row would then claim grade 4 while carrying the round windows and
expected measures that came from grade 3's gate row. Both from the benchmark
side keeps the row coherent with its expectations, but discards the grade the
probe was actually sat at.

**The dashboard is unaffected; the participation roster is not.** An earlier
version of this section said it "settles at the reporting layer" full stop. That
was too broad -- the two consumers join the grade differently.

`rpt_tableau__dibels_dashboard`'s PM branch drives off the student's enrollment
record -- `int_extracts__student_enrollments_subjects` joined to
`int_google_sheets__dibels_pm_expectations` on `s.grade_level = e.grade` -- so
the ENROLLED grade decides which expectations the student is held to, and the
score is attached with a LEFT JOIN on year, season, round, measure and student
number, **with no grade predicate at all**. Whichever grade the PM row carries,
the score lands on the enrolled-grade expectation row.

`int_students__dibels_participation_roster` DOES put grade in its score join
(`s.grade_level = a.assessment_grade_int`), so a PM row keyed to the benchmark
grade misses a student enrolled at the probe grade and `actual_row_count`
reads 0. Measured on AY2025: one row, Newark grade 4, BOY->MOY round 2, prod 2
against 0. `completed_test_round` is false on both sides, so nothing reported
moves -- the count is just understated. Expect it when every measure in a round
landed at the other grade.

The remaining consequence is internal: these rows key to a different grade than
prod does, so a prod-versus-branch comparison always shows them as branch-only.
Confirm the count is still tiny, then move on.

What _must_ match prod is the Benchmark half. That was verified byte-for-byte:
337,073 rows, 38 columns, zero differing values.

## A stale dev relation will hide a filter you removed

After the `assessment_grade_int >= 3` floor was removed from
`int_amplify__mclass__pm_student_summary_aimline` (since merged into
`int_amplify__mclass__pm_student_summary`), downstream queries still returned
grades 3-8 only. The SQL was correct; the dev relation was not rebuilt, and dbt
prefers an existing dev relation over the deferred prod one. Rebuild the edited
model before reading anything downstream of it, and reach for `--favor-state`
when deferring. Same trap with the Google Sheets externals: the external reads
the sheet live, but `stg_*` is frozen at its last build, so a fresh paste is
invisible until you rebuild the staging model.

Watch for orphaned relations from renames too -- `__dibels__` (double
underscore) renames left single-underscore copies of both by-levels models in
the dev and PR schemas. They resolve, they hold stale data, and nothing points
at them.

## Comparing two builds: one roster row can flip, and one query cannot hold both

Two things look like a regression in a dev-versus-prod comparison and are not.

One roster row can differ between two reads of the same data. The roster keeps
one row per round with a pick ordered by exit date only, and its join to
`int_assessments__dibels_all_assessments` is at measure grain. When that model
carries two different `actual_row_count` values inside one round, the surviving
value is arbitrary. Before tracing a lone `actual_row_count` or
`round_test_status` difference, run the query under _The roster's actual count
is arbitrary_ in the reference document's _Known issues_. A student it returns
is this case.

A query that references `rpt_tableau__dibels_dashboard` twice fails with "query
is too complex", so a full join or `except` between two builds will not run. Run
one query per build and compare a row fingerprint by `model_type` and
`academic_year`: `sum(cast(farm_fingerprint(to_json_string(t)) as bignumeric))`.
Equal sums with equal row counts mean identical rows. To narrow a difference,
repeat it with the suspect students filtered out of both builds.

## The expectation bridges against the dashboard: a QA baseline

Measured on a dev build, 2026-12-03, all years and regions. Rerun it after any
change to the bridges, the resolver or the Benchmark intermediate, and explain
any change in these numbers before reporting.

- Every dashboard Benchmark student-window matches exactly 1 DIBELS Benchmark
  row (administration `test_type = 'Benchmark'`) on one of the two bridges, at
  the same grade, with no duplicate keys. Since 2026-12-11 the enrollment bridge
  also holds PM rows, so a check that filters only on the DIBELS assessment
  counts them too.
- Fewer than 10 student-windows are on the bridges only: AY2026 Miami MOY and
  EOY, grades 6 and 8, at 1 school. Those students have no Reading row in
  `int_extracts__student_enrollments_subjects`, so the dashboard's inner join
  drops them, in prod as well. That is a difference for the domain owner, not a
  bridge bug.
- Students whose teacher changes when the dashboard moved to the resolver's
  section, AY2026: Camden 24, Miami 20, Newark 136, Paterson 16 (196). Across
  all years, 1,362 student-windows changed teacher.
- Scored DIBELS student-windows with no section, after the dropped-section fix
  in `base_powerschool__course_enrollments`: AY2023 14, AY2024 32, AY2025 23,
  AY2026 0 (69). Before the fix, prod had 214. The rest are mid-year section
  ends and Miami.

The dashboard has no `_dbt_source_project` column. To reproduce a bridge
`assessment_expectation_key` from it, use `concat('kipp', lower(region))` as the
project, `'Benchmark'` as the administration's 8th key input (`test_type`), and
a null `response_type_code` as the key's 3rd input (since 2026-12-11). Read the
dashboard once in a CTE and aggregate: several scalar subqueries over the view
run out of memory in the BigQuery MCP.

## PM rows on the expectation bridge: a baseline

Measured on a dev build, 2026-12-11, all years and regions. Rerun it after any
change to the union's PM branch, the resolver or the PM expectations.

- Internal measure rows 99,091 and aimline measure rows 94,326, each equal to
  the rows of `int_assessments__dibels_pm_expected` for that method whose
  student-round has a resolved section. Round rows 43,704, 1 per such
  student-round.
- 71 student-rounds have no section and are dropped. The spec's 90 counted
  AY2024 rounds, which the `assessment_include` filter now removes.
- No AY2024 row. Every internal measure row has a goal key; no other PM row
  does.
- Benchmark rows are unchanged: 82,591 Benchmark expectation keys, identical to
  prod, key for key.

To reproduce a PM bridge key: the administration key takes `'dibels'`,
`'Composite'`, null date, the year, the project, the round label
(`BOY->MOY: R2`), null id and `'Progress Monitoring'`; the expectation key adds
the section key before it and `response_type_code` (the measure, or null for the
round row) after it.

## PM scores in the fact against the dashboard: a baseline

Measured on a dev build of `fct_assessment_scores_enrollment_scoped`,
2026-12-11, AY2026, against prod `rpt_tableau__dibels_dashboard`. Rerun it after
any change to the PM branch of `int_assessments__benchmark_scores`, the fact's
PM branch or the resolver.

- Grain: the fact's `standard` rows against the dashboard's distinct student and
  `expected_measure_standard` rows with a `client_date`, per region and round.
  All 13 region-rounds match exactly.
- Internal: `is_mastery` not null equals the dashboard's Internal rows;
  `is_mastery` true equals `met_measure_standard_goal = 1`.
- Aimline: `is_progress_goal_met` not null equals the dashboard's Aimline rows
  with a non-null `met_measure_standard_goal` (22,135), and true equals
  `met_measure_standard_goal = 1` (11,726).
- Wrong check: the aimline status columns
  (`measure_name_code_aimline_benchmark_status`) are at the measure code level,
  not the measure standard. Comparing `is_progress_goal_met` against them gives
  a false gap in every cell.
- Non-PM rows: no value changed on any shared key against prod. Dev-only keys
  were all in administrations prod already holds, from upstream data newer than
  prod's last fact build.

## Cube against the dashboard: roster, growth, Internal verdict and ⏳, a baseline

Measured on 2026-12-21 on a local Cube over the branch's model and the
production marts, against prod `rpt_tableau__dibels_dashboard` computed with
each sheet's own formula. Rerun it after any change to these members, to
`is_expected`, or to the bridge or the scores fact under them. Distinct students
unless a line says otherwise.

- Roster (`count_students` with `is_expected` true, `response_type` overall):
  AY2026 BOY 8,656 on both sides (8,738 without the filter); AY2025 BOY, MOY and
  EOY 8,197, 8,271 and 8,137 on both. AY2026 BOY level shares match to 0.1
  point. The dashboard side is students with a non-null
  `schedule_student_number`.
- Growth (`count_students_with_dibels_composite` by `dibels_composite_growth_*`,
  AY2025, every window): 8,736 students on both sides. Missing Assessment equal
  in all 3 comparisons: 901 (BOY to MOY), 1,094 (BOY to EOY), 792 (MOY to EOY).
  MOY to EOY equal in every group. BOY to MOY and BOY to EOY each have 1 student
  in a different group (No Change against 1+ Negative, 1 Level against 1+
  Negative); not traced. Grouped by school, the sums are 8,752 on both sides, a
  student counted at each school with a composite.
- Internal verdict (`count_internal_students` by `padded_benchmark_status`,
  AY2026 current round, by measure standard): all 15 cells equal the dashboard's
  `met_admin_benchmark_goal` counts, null as No Data. Filter the dashboard to
  `academic_year`: its `expected_round_selection = 'Current'` also marks last
  year's final rounds.
- ⏳ (`count_aimline_round_incomplete` over `count_aimline_students`, AY2026
  current round): 45 of 4,836 at round level, and 29, 29, 15, 15 and <10 for
  NWF-WRC, NWF-CLS, ORF-Accu, ORF and PSF, on both sides.
- Wrong check: the growth dashboard does not filter `expected_test`, so its
  total is the year's students, not one window's roster. A comparison that
  filters `administration_period` drops the students who reached the year only
  in another window.

## A view built with its upstream unselected reads prod

A `--defer --favor-state` build resolves every unselected `ref()` to prod. A
view keeps that reference, so a dev `int_assessments__expected_tests_union`
built without `int_assessments__dibels_pm_expected` in the selection reads
prod's PM rows, AY2024 included, after a filter was added on the branch. On
2026-12-11 that showed 25,697 AY2024 rows that the branch had already removed.
Select the changed upstream in the same build before checking a view.
