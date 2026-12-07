# Update the Finalsite recruitment year

Trigger phrases: "SRE's cycle has rolled over, update FRESH for the new year",
"bump the Finalsite recruitment year", "the goals sheet is now on [year], update
the dashboard". The doc's _Rolling the dashboard over to a new cycle_ has the
owner-by-step table; this is the procedure.

## When

When SRE confirms it no longer needs the ending year, and never before that
school year ends. Expect that around 1 July, when each SIS rolls over. SRE still
decides: don't tie the bump to `current_academic_year`, a calendar date, or
ingested data. There is no revert step: each bump moves one year forward.
Finalsite can carry two academic years of live records at once, which is why
`finalsite_recruitment_year` is a hand-bumped var and not computed (two attempts
to compute it were reverted; `git log` on
`int_tableau__finalsite_student_scaffold.sql`).

If asked to bump in the spring so SRE can see next year's recruitment, push
back: the window already shows next year, and the bump would remove the current
year's open-seat counts while schools are still filling seats.

## Before the bump, in order

A window year with no goals in the sheet does not error; its target cells are
blank. A crosswalk key that does not name the recruitment year fails
`test_int_finalsite__status_order_matches_crosswalk_ranking`.

The dashboard holds two school years, current and next. The bump drops the
current (ending) year, and nothing recovers it afterwards. Before the bump, ask
the user whether the ending year's numbers need keeping; if so, ask Charlie to
snapshot the data first.

**Step 0a: ask for the new SRE workbook.** Ask the user: "Do you have a new SRE
target sheet URL for this cycle?" Read it with the Sheets API
([sre-workbook.md](sre-workbook.md)) and use its cover sheet as the
expected-school list for verification. If it isn't available yet, the rollover
can proceed (the scaffold derives itself), but say the sanity check is deferred.
Don't write the new id into this skill.

**Step 0b: confirm SRE no longer needs the ending year.** This is the real gate
on the rollover, and it never comes before that school year ends.

**Step 0c: new schools or grades.** SRE enters them in Finalsite under their
Finalsite year. They reach the scaffold through `finalsite_new`, which opens per
row for any window year other than `current_academic_year`: while the two vars
are equal, that is the next year, all year round. After the bump the old next
year becomes current, and once `current_academic_year` reaches it, a grade with
nobody enrolled in the SIS has no row until a student enrolls. A school opening
in the new next year also needs a locations-sheet row with a PowerSchool id, or
its records resolve to `schoolid = 0` and `finalsite_new` skips them. Confirm
both before proceeding.

**Step 0d: `status_crosswalk` partition key and columns.**

```sql
select distinct _dagster_partition_key, file_year, count(*) as row_count
from `teamster-332318`.kipptaf_google_sheets.stg_google_sheets__finalsite__status_crosswalk
group by 1, 2
```

Column A (`_dagster_partition_key`) is replaced, not appended: the sheet holds
one year, guarded by
`test_stg_google_sheets__finalsite__status_crosswalk_single_year`, and that
year's mapping applies to both window years. `latest_status_calc` and the
`Current` roster branch join the crosswalk on `enrollment_type` and
`detailed_status` only, so the key does not pick which Finalsite file is read.
Set it to the new recruitment year in the same change as the bump:
`test_int_finalsite__status_order_matches_crosswalk_ranking` reads only rows
whose `file_year` equals the var and fails on any other key. Then ask SRE to
re-confirm columns D, H and I-P ([sheet-upkeep.md](sheet-upkeep.md) has the
questions to ask).

**Step 0e: goals.** Run the reconciliation in [goals-sheet.md](goals-sheet.md)
until it comes back clean, and run its gap-row check.

**Step 0f: exclude_ids.** Ask whether SRE created test records for the new
cycle; add their ids ([sheet-upkeep.md](sheet-upkeep.md)).

**Step 0g: re-confirm the four first-day-of-school dates with SRE.** They are
not derived from either SIS and nothing detects a change. Ask for the new
cycle's first day per region and compare against the `CASE` in
`custom_fdos_dates` (`int_tableau__finalsite_student_scaffold`); AY2026 held
Newark and Paterson August 28, Camden August 24, Miami August 14. Each row's
`enrollment_academic_year` supplies only the year, and both window years share
one month and day per region, so a start date that moved lands silently wrong
for both. They do move: Paterson's first day was around September 3 in AY2024
and August 26-28 in AY2025. Edit the `CASE` and nothing else
([qc-worklist.md](qc-worklist.md)).

## The bump

One line: `finalsite_recruitment_year` in `src/dbt/kipptaf/dbt_project.yml` (for
example `2026` → `2027`). Every site reads the var, as the window (the var and
the var plus one) unless noted:

- `int_tableau__fresh_enrollment_scaffold`: the window-year `unnest` in both
  `school_directory` branches, and `finalsite_new`'s year filter.
- `int_tableau__finalsite_student_scaffold`: `window_year_files` (the window
  filter, and the recruitment year as the fallback file),
  `focus_enrollments_with_finalsite`, and `enrollment_lookup`.
- `rpt_tableau__fresh_dashboard_progress_to_goals`: the `School` and
  `School/Grade Level` goal CTEs.
- `rpt_tableau__fresh_dashboard_qc`: `roster` and `sis_enrollments`, the
  recruitment year only.
- `test_int_finalsite__status_order_matches_crosswalk_ranking`:
  `crosswalk_ranking`, the recruitment year only.
- `test_int_finalsite__status_report_unpivot_window_year_left_in_earlier_file`,
  `test_int_finalsite__status_report_unpivot_window_year_school_unmapped`,
  `test_int_tableau__finalsite_student_scaffold_window_years`, and
  `test_rpt_tableau__fresh_dashboard_years`.

Confirm none reverted to a literal:

```bash
grep -rn 'var("finalsite_recruitment_year")' src/dbt/kipptaf
```

The ad hoc queries in this skill cannot read the var; substitute the year.

## Build and verify

```bash
uv run dbt build \
  --select int_tableau__fresh_enrollment_scaffold+ int_tableau__finalsite_student_scaffold+ \
    test_int_finalsite__status_order_matches_crosswalk_ranking \
    test_int_finalsite__status_report_unpivot_window_year_left_in_earlier_file \
    test_int_finalsite__status_report_unpivot_window_year_school_unmapped \
  --project-dir src/dbt/kipptaf \
  --target dev \
  --defer \
  --favor-state \
  --state target/prod
```

`--favor-state` is required: without it `--defer` resolves unselected upstreams
to your `zz_<user>_*` schema and fails on anything you haven't built. If it
still fails on a recently added upstream, refresh the prod manifest:

```bash
uv run dbt parse --target prod --project-dir src/dbt/kipptaf --target-path target/prod
```

The selection must include `rpt_tableau__fresh_dashboard_qc`, the SRE-facing
worklist: a bump that empties or inflates it is worth catching. Compare the
scaffold's school list against SRE's cover sheet (step 0a).

After the bump, the SIS comparison columns (`enroll_status`, `sis_entry_date`,
the `is_enrolled_*` flags) are NULL on the new next year's rows, as they always
are for next year. In a region whose SIS has not rolled into the new recruitment
year yet, they are NULL on its current-year rows too, and the QC comparison
flags fall silent there; `is_missing_sis_record` carries the volume. Expected,
no action (doc, _Known data model caveats_).

## Parked for the AY2027-2028 rollover

Rename the `focus_student_id` alias in the `finalsite_contact_ids` CTE of both
`int_tableau__finalsite_student_scaffold` and `rpt_tableau__fresh_dashboard_qc`
(#5168). It holds `cast(focus_student_id_prefixed as int)`, the student number,
and shadows the unprefixed `focus_student_id` on
`int_finalsite__contact_id_attributes`. `stg_people__student_logins` names the
same value `student_number`. Rename both models in one change.
