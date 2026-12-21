# Automatic Retention Label Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development or superpowers:executing-plans to
> implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** Students who meet a sheet-defined automatic retention rule show
"Automatic Retention" on the Promotional Status Dashboard. An Off-Track student
never shows as On-Track there.

**Architecture:** The policy sheet labels the overall rule groups.
`int_students__promotional_status` picks the label of the lowest fired, labeled
overall group into `overall_status_detail`, mirroring
`attendance_status_hs_detail`. `rpt_tableau__promo_status` passes it as
`promo_status_overall_detail`. The workbook's two display calcs are edited as
`.twb` XML: first a guard so warnings never cover an Off-Track student, then a
branch that shows the label.

**Tech Stack:** dbt (BigQuery), Google Sheets policy table, Tableau `.twb` XML
via the `tableau-workbook-xml` skill and `tableauserverclient`.

**Spec:**
`docs/superpowers/specs/2026-12-17-automatic-retention-label-design.md`

## Global Constraints

- Worktree:
  `/workspaces/teamster/.claude/worktrees/anthonygwalters/feat/claude-automatic-retention-label`
  (`$WT` below). Branch `anthonygwalters/feat/claude-automatic-retention-label`,
  linked to #6776. Use `git -C $WT` and absolute paths on every call.
- dbt: `<dbt flags>` below means
  `--project-dir $WT/src/dbt/kipptaf --target dev --defer --state /workspaces/teamster/src/dbt/kipptaf/target/prod`.
  Run `uv run dbt deps --project-dir $WT/src/dbt/kipptaf` once first, in its own
  Bash call.
- Label text, exactly: `Automatic Retention`.
- New columns: `overall_status_detail` (int), `promo_status_overall_detail`
  (rpt), both `string`, `contains_pii: true`.
- Workbook color for the label: `#c85200`. Roster shape: `KPI/09.png`.
- Policy sheet `1bRd3cI3WlTdizm5ja7IxGxGjJDzXrOX6i2G731h9yr8`, tab
  `'Promo Status Policies '` (trailing space).
- Workbook LUID `5698ccc2-b952-4123-878b-48166b686b16`, in project Production
  (`06ea0687-69ec-40e1-8a9b-e60f35cca63c`), revision 34 as of the 12/17 pull.
  Production is never a publish target unless the owner names it in a typed
  message and then answers yes to "Are you sure? This overwrites the production
  workbook and is visible to the whole network."
- Exemptions beat the label. `rpt_deanslist__promo_status` and report cards are
  untouched.
- No student-level values or cells under 10 in commits, the PR, or issue
  comments.
- Workbook work follows the `tableau-workbook-xml` skill loop. Its scripts are
  in `$WT/docs/tableau-xml/scripts/`. Throwaway scripts and pulls go under
  `$WT/.claude/scratch/tableau/promo/`, which is gitignored.

## Review Focus

- An exempt student who meets an automatic retention rule shows the exemption,
  not the label. Task 7's assertion checks that the label branch sits after the
  exemption branch, and its data check counts this case.
- A student with no overall status (no matching rule) shows blank, never a
  Warning. Task 5's transition query asserts no row moves to NULL.
- With the Detail Type parameter on "HS Detail", K-8 students still get the
  guard and the label. Tasks 5 and 7 render both parameter values.
- A student Off-Track only through an unlabeled rule still shows "Off-Track".
  This is unit-test student 2 in Task 2, plus the `<> 'Off-Track'` test in Task
  7's calc.
- A worksheet's private copy of a calc left unedited would show the old logic on
  that sheet. Tasks 5 and 7 assert every copy (5 Standard, 4 HS Detail) changed,
  and the mutant step proves the assertion catches a missed copy.

---

### Task 1: Label the policy sheet rows

**Files:** the policy sheet only, no repo files.

**Interfaces:**

- Produces: overall rows carrying `detail_label` = `Automatic Retention`. The
  prod engine ignores them until Task 2 ships, because the overall CTEs do not
  select `detail_label`.

- [ ] **Step 1: Read the tab and confirm the anchors.** Run `get_values` on
      `'Promo Status Policies '!A47:L53`. Expected: rows 49–51 are the Newark,
      Camden, and Paterson overall group 3 rows (`ada_term_running`,
      `less_than`, `0.7`) with column L blank, and row 52 is empty. If anything
      differs, stop and report.
- [ ] **Step 2: Confirm with the owner in plain text**, naming the sheet, the
      range L49:L51, and the new row 52. Then write with two explicit-range
      `update_values` calls:
  - `L49:L51` = `Automatic Retention` (three rows)
  - `A52:L52` =
    `2026 | Camden | 5 | 8 | All | overall | 4 | n_failing_core | greater_than_or_equal | 3 | not_met | Automatic Retention`
- [ ] **Step 3: Read back `A47:L53`.** Expected: exactly the values above,
      numbers stored as numbers, and nothing else changed.
- [ ] **Step 4: Rebuild the stg model in dev and run its tests.** Run:
      `uv run dbt build --select stg_google_sheets__reporting__promo_status_policies <dbt flags>`.
      Expected: PASS, including `__detail_label_consistent`,
      `__rule_group_single_scope`, and `__current_year_coverage`.

### Task 2: Overall-rule labels in `int_students__promotional_status`

**Files:**

- Modify:
  `src/dbt/kipptaf/models/students/intermediate/int_students__promotional_status.sql`
- Modify:
  `src/dbt/kipptaf/models/students/intermediate/properties/int_students__promotional_status.yml`
- Modify:
  `src/dbt/kipptaf/models/google/sheets/staging/properties/stg_google_sheets__reporting__promo_status_policies.yml`
  (the `detail_label` description)

**Interfaces:**

- Consumes: `stg_google_sheets__reporting__promo_status_policies.detail_label`
  (existing column).
- Produces: `int_students__promotional_status.overall_status_detail string`. It
  holds the `detail_label` of the lowest-numbered fired, labeled overall rule
  group. Otherwise it holds `overall_status`; it is NULL only when
  `overall_status` is NULL.

- [ ] **Step 1: Write the failing unit test.** Append to `unit_tests:` in the
      int yml. The existing three tests assert column subsets and need no
      change.

```yaml
- name: test_promo_status_overall_detail_label_precedence
  description: >-
    Verifies overall-rule labels. Group 1 (2+ core failures) is unlabeled, group
    3 (ADA under 0.7) is labeled Automatic Retention, group 4 (3+ core failures)
    carries a second label. Student 1 fires groups 1 and 3, so the label beats
    the lower unlabeled group. Student 2 fires only group 1 and falls back to
    Off-Track. Student 3 fires all three and takes group 3, the lowest labeled
    group. Student 4 fires nothing (On-Track). Student 5 is in a region with no
    rules (NULL).
  model: int_students__promotional_status
  given:
    - input: ref('int_students__promotional_status_metrics')
      format: sql
      rows: |
        select 1 as student_number, 2025 as academic_year,
          'Q1' as term_name, true as is_current, 'Newark' as region,
          5 as grade_level, 0.50 as ada_term_running,
          0.0 as n_absences_y1_running,
          0.0 as n_absences_y1_running_non_susp,
          0.0 as n_absences_y1_running_non_susp_no_tardy,
          0 as iready_reading_levels_below,
          0 as iready_math_levels_below,
          cast(null as int64) as dibels_composite_level,
          cast(null as int64) as star_ela_level,
          cast(null as int64) as star_math_level,
          cast(null as int64) as fast_ela_level,
          cast(null as int64) as fast_math_level,
          2 as n_failing, 2 as n_failing_core,
          cast(null as float64) as projected_credits_y1_term,
          cast(null as float64) as projected_credits_cum,
          cast(null as string) as iready_reading_recent,
          cast(null as string) as iready_math_recent,
          cast(null as string) as dibels_composite_level_recent_str,
          cast(null as string) as exemption,
          cast(null as string) as manual_retention
        union all
        select 2, 2025, 'Q1', true, 'Newark', 5, 0.95, 0.0, 0.0, 0.0,
          0, 0, null, null, null, null, null, 2, 2, null, null,
          null, null, null, null, null
        union all
        select 3, 2025, 'Q1', true, 'Newark', 5, 0.50, 0.0, 0.0, 0.0,
          0, 0, null, null, null, null, null, 3, 3, null, null,
          null, null, null, null, null
        union all
        select 4, 2025, 'Q1', true, 'Newark', 5, 0.95, 0.0, 0.0, 0.0,
          0, 0, null, null, null, null, null, 0, 0, null, null,
          null, null, null, null, null
        union all
        select 5, 2025, 'Q1', true, 'Miami', 5, 0.50, 0.0, 0.0, 0.0,
          0, 0, null, null, null, null, null, 3, 3, null, null,
          null, null, null, null, null
    - input: ref('int_students__promotional_status_metrics_unpivot')
      format: sql
      rows: |
        select 1 as student_number, 2025 as academic_year,
          'Q1' as term_name, 'Newark' as region, 5 as grade_level,
          'n_failing_core' as metric, 2.0 as metric_value
        union all
        select 1, 2025, 'Q1', 'Newark', 5, 'ada_term_running', 0.50
        union all
        select 2, 2025, 'Q1', 'Newark', 5, 'n_failing_core', 2.0
        union all
        select 2, 2025, 'Q1', 'Newark', 5, 'ada_term_running', 0.95
        union all
        select 3, 2025, 'Q1', 'Newark', 5, 'n_failing_core', 3.0
        union all
        select 3, 2025, 'Q1', 'Newark', 5, 'ada_term_running', 0.50
        union all
        select 4, 2025, 'Q1', 'Newark', 5, 'n_failing_core', 0.0
        union all
        select 4, 2025, 'Q1', 'Newark', 5, 'ada_term_running', 0.95
        union all
        select 5, 2025, 'Q1', 'Miami', 5, 'n_failing_core', 3.0
        union all
        select 5, 2025, 'Q1', 'Miami', 5, 'ada_term_running', 0.50
    - input: ref('stg_google_sheets__reporting__promo_status_policies')
      format: sql
      rows: |
        select 2025 as academic_year, 'Newark' as region,
          5 as grade_min, 8 as grade_max, 'All' as term_name,
          'overall' as domain, 1 as rule_group,
          'n_failing_core' as metric, 'greater_than_or_equal' as comparator,
          2.0 as `value`, 'not_met' as if_missing,
          cast(null as string) as detail_label
        union all
        select 2025, 'Newark', 5, 8, 'All', 'overall', 3,
          'ada_term_running', 'less_than', 0.7, 'not_met',
          'Automatic Retention'
        union all
        select 2025, 'Newark', 5, 8, 'All', 'overall', 4,
          'n_failing_core', 'greater_than_or_equal', 3.0, 'not_met',
          'Other Label'
  expect:
    rows:
      - {
          student_number: 1,
          overall_status: Off-Track,
          overall_status_detail: Automatic Retention,
        }
      - {
          student_number: 2,
          overall_status: Off-Track,
          overall_status_detail: Off-Track,
        }
      - {
          student_number: 3,
          overall_status: Off-Track,
          overall_status_detail: Automatic Retention,
        }
      - {
          student_number: 4,
          overall_status: On-Track,
          overall_status_detail: On-Track,
        }
      - { student_number: 5, overall_status: null, overall_status_detail: null }
```

- [ ] **Step 2: Run it and watch it fail.** Run:
      `uv run dbt test --select "int_students__promotional_status,test_type:unit" <dbt flags>`.
      Expected: the three existing unit tests PASS. The new one ERRORs or FAILs
      on `overall_status_detail` (the column does not exist).
- [ ] **Step 3: Implement in the SQL, mirroring the attendance label path.**
  - `overall_conditions`: select `p.detail_label` after `p.rule_group`.
  - `overall_rule_groups`: add `max(detail_label) as detail_label` after
    `is_fired`, as `rule_groups` does.
  - `overall_status`: add the same
    `array_agg(if(is_fired, detail_label, null) ignore nulls order by rule_group limit 1)[safe_offset(0)] as detail_label`
    that `domain_status` uses.
  - Final select, directly after `attendance_status_hs_detail`:
    `coalesce(os.detail_label, case os.is_off_track when true then 'Off-Track' when false then 'On-Track' end) as overall_status_detail`.
- [ ] **Step 4: Run the unit tests again.** Same command. Expected: all four
      PASS.
- [ ] **Step 5: Document the column and the sheet field.**
  - Int yml: add an `overall_status_detail` column after `overall_status`
    (`data_type: string`, `contains_pii: true`). Description: the overall status
    with its policy label. It is the `detail_label` of the lowest-numbered fired
    overall rule group that carries one (e.g. Automatic Retention), otherwise
    `overall_status`, and NULL when `overall_status` is NULL.
  - Stg yml `detail_label`: say that a label on an attendance group is emitted
    as `attendance_status_hs_detail`, and on an overall group as
    `overall_status_detail` (in `int_students__promotional_status`). Within a
    domain, the lowest fired labeled `rule_group` wins, and an unlabeled group
    never overrides a label.
- [ ] **Step 6: Build and check the values in dev.** Run
      `uv run dbt build --select stg_google_sheets__reporting__promo_status_policies int_students__promotional_status --favor-state <dbt flags>`.
      Expected: PASS, including the unique-combination grain test. Then query
      the dev view (the `zz_<user>_kipptaf_students` schema) for
      `academic_year = 2026`, grouped by
      `overall_status, overall_status_detail`. Expected: `Automatic Retention`
      appears only with `Off-Track`. On-Track rows read `On-Track`, unlabeled
      Off-Track rows read `Off-Track`, and NULL pairs with NULL.
- [ ] **Step 7: Commit.**
      `git -C $WT add -u && git -C $WT commit -m "feat(dbt): carry overall-rule labels into overall_status_detail" -m "Refs #6776"`
      (the commit body states that the unit tests and the dev build passed).

### Task 3: Pass the label to the dashboard extract

**Files:**

- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/rpt_tableau__promo_status.sql`
- Modify:
  `src/dbt/kipptaf/models/extracts/tableau/properties/rpt_tableau__promo_status.yml`

**Interfaces:**

- Consumes: `int_students__promotional_status.overall_status_detail` (Task 2).
- Produces: `rpt_tableau__promo_status.promo_status_overall_detail string`. This
  is the field name the workbook's calcs reference in Task 7.

- [ ] **Step 1: Add the column to the SQL.**
      `ps.overall_status_detail as promo_status_overall_detail,` goes directly
      after `ps.overall_status as promo_status_overall,`.
- [ ] **Step 2: Update the yml.** Add `promo_status_overall_detail` after
      `promo_status_overall` (`data_type: string`, `contains_pii: true`). The
      model is modified, so `.claude/rules/dbt-yaml.md` requires a model
      `description:` and one on every column. Copy each pass-through column's
      description from its upstream yml (`int_extracts__student_enrollments`,
      `stg_google_sheets__reporting__terms`,
      `int_students__promotional_status`). Reword only where the alias changes
      the name (`lastfirst`, `advisor_name`, `school_abbreviation`, `term`,
      `promo_status_overall`).
- [ ] **Step 3: Build the contract and grain test.** Run
      `uv run dbt build --select int_students__promotional_status rpt_tableau__promo_status --favor-state <dbt flags>`.
      Expected: PASS, with the contract enforced and the `student_number, term`
      grain test at error.
- [ ] **Step 4: Check the extract shape in dev.** Query the dev
      `rpt_tableau__promo_status` for the current term, grouped by
      `promo_status_overall, promo_status_overall_detail`. Expected: the same
      pairs as Task 2 Step 6, with `Automatic Retention` present. Also count
      rows with label = `Automatic Retention` and `exemption` not null. Record
      that count for Task 7's exemption check; do not post it if it is under 10.
- [ ] **Step 5: Commit.** As in Task 2, message
      `feat(dbt): expose promo_status_overall_detail to the promo status dashboard`.

### Task 4: Open the PR

**Files:** none new.

- [ ] **Step 1: Lint.**
      `cd $WT && /workspaces/teamster/.trunk/tools/trunk check --force --no-fix <changed .sql .yml .md> </dev/null`.
      Expected: no lint findings. Formatting-only notes are left for the commit
      hook.
- [ ] **Step 2: Parse.**
      `uv run dbt parse --no-partial-parse --project-dir $WT/src/dbt/kipptaf`.
      Expected: no errors.
- [ ] **Step 3: Push and open the PR** from `.github/pull_request_template.md`,
      with `Closes #6776` and the Summary from
      `git diff --stat origin/main...HEAD`. The Reviewer Notes say the workbook
      edits ship outside the PR (Tasks 5 and 7).
- [ ] **Step 4: Ask the owner** how to track Tasks 6–7 after merge: merging
      closes #6776 through the linked branch. The choices are to reopen it, or
      to track the rest on its Asana task (due 12/22). Then offer to watch CI
      and handle the `claude-review` findings (`pr-ci-review`).

### Task 5: Workbook edit 1, the Warning guard (no new data needed)

Gate: the workbook's `updated_at` is on or after 2026-12-18 10:00 UTC (the 5 AM
refresh that brings in the under-70% rows). This task does not wait on Tasks
2–4.

**Files (all throwaway, under `$WT/.claude/scratch/tableau/promo/`):**
`pull-<YYYYMMDD>/base.twb(x)`, `edit1.py`, `assert_edit1.py`, `edit1.twb`,
`edit1.twbx`. Plus `$WT/tests/test_zz_promo_status_tableau.py`, deleted at the
end of the task.

**Interfaces:**

- Produces: `edit1.twbx`, the base for Task 7's diff once the owner publishes
  it.

- [ ] **Step 1: Pull fresh.** Copy `docs/tableau-xml/scripts/tsc_session.py` to
      `$WT/tests/test_zz_promo_status_tableau.py` and set `WORKBOOK_LUID`. Set
      `OUT` to `.../promo/pull-<YYYYMMDD>`. Lower the extract-size guard to
      `500_000` bytes: this workbook's extracts are about 1.7 MB, not 20 MB. Run
      `cd /workspaces/teamster && uv run pytest $WT/tests/test_zz_promo_status_tableau.py -k test_download -s --tb=short`.
      Expected: PASS. Record `updated_at` and the revision number.
- [ ] **Step 2: Diff against the 12/17 base.** That base is
      `.../promo/base.twb`; move it into `pull-20261217/` first. Diff the
      worksheet and parameter lists (skill recipe). Expected: no worksheet or
      parameter changes. If anything changed outside `<datasources>`, stop and
      report it.
- [ ] **Step 3: Write `assert_edit1.py <twb>`, which exits 1 unless all of these
      hold:**
  - every copy of `Calculation_1208653583569915904` (5) and
    `Calculation_6836323538891632640` (4) has the edit-1 formula below,
    character for character after decoding
  - no formula in the file contains `[school_level] = 'MS' AND [n_failing_core]`
  - the file differs from the base only inside those 9 formula attributes
    (compare with each formula attribute blanked)
- [ ] **Step 4: Run it on the base.** Expected: exit 1.
- [ ] **Step 5: Write and run `edit1.py <base> <out>`.**
  - Read the old encoded formula from the file, not from this plan.
  - Assert that decoding then re-encoding the old formula (`&apos;`, `&gt;`,
    `&lt;`, `&amp;`, newline as `&#10;`) round-trips byte for byte.
  - Replace it with the new formula, encoded the same way. Assert the old count
    goes 5→0 and 4→0 and the new count 0→5 and 0→4.
  - Run `ET.fromstring`, and use `newline=""` on read and write.

  Standard (`Calculation_1208653583569915904`) becomes:

  ```text
  IF [promo_status_overall] = 'Off-Track' AND NOT ISNULL([exemption]) THEN [exemption]
  ELSEIF [promo_status_overall] = 'On-Track' AND NOT ISNULL([manual_retention]) THEN 'Off-Track'
  ELSEIF [school_level] = 'HS' THEN [promo_status_overall]
  ELSEIF [attendance_status] = 'On-Track' AND [academic_status] = 'On-Track' THEN [promo_status_overall]
  ELSEIF [promo_status_overall] = 'On-Track' AND [attendance_status] = 'On-Track' AND [academic_status] = 'Off-Track' THEN 'On-Track (Academic Warning)'
  ELSEIF [promo_status_overall] = 'On-Track' AND [attendance_status] = 'Off-Track' AND [academic_status] = 'On-Track' THEN 'On-Track (Attendance Warning)'
  ELSE [promo_status_overall]
  END
  ```

  HS Detail (`Calculation_6836323538891632640`) keeps its two blank lines and
  becomes:

  ```text
  IF [school_level] = 'HS' AND [attendance_status] = 'Off-Track' THEN [attendance_status_hs_detail]

  ELSEIF [school_level] = 'HS' AND [academic_status] = 'Off-Track' THEN 'Off-Track (Credits)'

  ELSEIF [promo_status_overall] = 'On-Track' AND [attendance_status] = 'Off-Track' AND [academic_status] = 'On-Track' THEN 'On-Track (Attendance Warning)'
  ELSEIF [promo_status_overall] = 'On-Track' AND [attendance_status] = 'On-Track' AND [academic_status] = 'Off-Track' THEN 'On-Track (Academic Warning)'
  ELSE [promo_status_overall]
  END
  ```

- [ ] **Step 6: Run the assertion on the output.** Expected: exit 0. Then the
      mutant: copy the output, restore one worksheet copy of the Standard
      formula, and run the assertion. Expected: exit 1.
- [ ] **Step 7: Check display transitions against prod data.** In one BigQuery
      query over `kipptaf_tableau.rpt_tableau__promo_status`, compute the old
      and new Standard calc as SQL `case` expressions and group the differing
      rows by (old, new, `promo_status_overall`). Expected: every differing row
      goes from a Warning to `Off-Track`, with `promo_status_overall` =
      `Off-Track`. No row moves to NULL or to anything else. Report the counts.
- [ ] **Step 8: Check the file and repack.**
  - `check_twb.py edit1.twb --ref base.twb`: exit 0, read with a redirect.
  - No zones changed, so `check_geometry.py` does not apply; say so in the
    hand-over.
  - `repack.py edit1.twb pull-<date>/base.twbx edit1.twbx`: exit 0.
- [ ] **Step 9: Publish a review copy.**
  - Ask the owner which non-production project to use; the default is
    `GPA-monitor-temp`, `c74d8e08-b856-4430-a759-ebacb061e376`. Set that id as
    `TEMP_PROJECT`, and add it to the allowlist if it is new.
  - Name: `ZZ-REVIEW <YYYY-MM-DD> Promo Status edit 1`.
  - `hidden_views=["School - Roll-up"]` (publishable sheets minus production's
    live views `Roll-Up` and `MTSS Eligibility Roster`).
  - Keep `show_tabs=True`, which matches production.
- [ ] **Step 10: Render and look.** Render view `Roll-Up` with parameter
      `Detail Type` set to `Standard`, then to `HS Detail`, for the base and the
      edit. Crop the bars and the roster and read them. Expected: fewer
      "On-Track (Attendance Warning)" students and more Off-Track, matching Step
      7's totals for the visible filter. Check for no `####`, no blank labels,
      and no literal tokens.
- [ ] **Step 11: Hand over.**
  - Give the owner the `.twbx` path, the review copy, and the before and after
    crops.
  - Report what was verified (assertion, mutant, checker, repack, render, data
    transitions) and what was not: a Desktop open, and connection credentials,
    which a publish does not carry.
  - Give production's revision number before any publish, as the owner's restore
    point.
  - The owner publishes to production, or names production as the target and
    confirms twice.
  - Delete the throwaway test file.

### Task 6: Owner adds the new column to the workbook (after the PR deploys)

Gate: `promo_status_overall_detail` is a column of the prod view. Check with
`INFORMATION_SCHEMA.COLUMNS` on `kipptaf_tableau.rpt_tableau__promo_status`.

- [ ] **Step 1: Tell the owner the column is live.** Ask them to open the
      production workbook in Desktop and refresh its promo status data source,
      so `promo_status_overall_detail` appears in the Data pane and the extract
      holds values. Then republish to production. This step stays manual: adding
      an extract column through XML is outside what the skill has verified.
- [ ] **Step 2: Confirm the republish.** Pull fresh with the Task 5 test file.
      Expected: the `.twb` declares `[promo_status_overall_detail]` in the promo
      status datasource. The edit-1 formulas are still present (or the owner
      says edit 1 was not published yet; then Task 7 includes it).

### Task 7: Workbook edit 2, show the label

**Files:** as in Task 5, with `edit2.py`, `assert_edit2.py`, `edit2.twb(x)`.

**Interfaces:**

- Consumes: the field `[promo_status_overall_detail]` (Task 3, added in Task 6)
  and the edit-1 formulas (Task 5).

- [ ] **Step 1: Pull fresh and diff against Task 6's pull** (skill recipe).
      Expected: only the owner's datasource refresh.
- [ ] **Step 2: Write `assert_edit2.py <twb>`, which exits 1 unless all of these
      hold:**
  - Each Standard copy (5) has this as its third branch, directly after the
    manual-retention branch:
    `ELSEIF [promo_status_overall] = 'Off-Track' AND [promo_status_overall_detail] <> 'Off-Track' THEN [promo_status_overall_detail]`
  - Each HS Detail copy (4) starts with
    `IF [promo_status_overall] = 'Off-Track' AND ISNULL([exemption]) AND [promo_status_overall_detail] <> 'Off-Track' THEN [promo_status_overall_detail]`,
    and its old first `IF` is now `ELSEIF`.
  - The datasource-level color encodings for
    `[none:Calculation_1208653583569915904:nk]`,
    `[none:Calculation_6836323538891632640:nk]` and
    `[none:Calculation_6836323538906984450:nk]` each map `"Automatic Retention"`
    to `#c85200`, exactly once.
  - The shape encoding for `[none:Calculation_1208653583569915904:nk]` maps it
    to `KPI/09.png`, exactly once.
  - Every worksheet whose `<datasource-dependencies>` carries either calc also
    lists the `[promo_status_overall_detail]` column (Inferred requirement; the
    Desktop open is the real check).
  - Nothing else differs from the base.
- [ ] **Step 3: Run it on the base.** Expected: exit 1.
- [ ] **Step 4: Write and run `edit2.py`.**
  - Formula replacement works as in Task 5, with the same round-trip and count
    guards.
  - Insert each `<map>` before the `</encoding>` of its own block. Copy the
    block's indentation and CRLF, and assert one match per anchor.
  - Each worksheet's dependency `<column>` is copied from the datasource's own
    definition of `[promo_status_overall_detail]`.
- [ ] **Step 5: Run the assertion on the output.** Expected: exit 0. Then the
      mutant: remove the color map from one encoding and run it again. Expected:
      exit 1.
- [ ] **Step 6: Check, repack, publish the review copy, and render**, as in Task
      5 Steps 8–10. The name is `ZZ-REVIEW <date> Promo Status edit 2`. Expected
      render, under both parameter values: an `Automatic Retention` bar segment.
      Sample its pixels to assert `#c85200` within tolerance. The roster rows
      show the Off-Track icon and the label text. Exempt students show their
      exemption; if Task 3 Step 4 counted any, find one in the render or say
      none was visible under the default filter.
- [ ] **Step 7: Hand over**, as in Task 5 Step 11. Remind the owner that a
      future sheet label shows automatically but needs its own color entry.

## Hand-off notes

- The #6775 family doc and skill should describe the label once this ships.
- The `tableau-workbook-xml` skill has no verified recipe for adding an extract
  column. If Task 6's manual step is the only gap found, propose it as a skill
  note.
