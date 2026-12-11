# SAT and PSAT — crosswalk match

SAT and PSAT share one crosswalk tab, `src_collegeboard__sat_id_crosswalk`, and
both unpivots (`int_collegeboard__sat_unpivot`,
`int_collegeboard__psat_unpivot`) resolve `cb_id` through it with a left join.
AP IDs are a different ID space — see [SKILL.md](../SKILL.md).

The two feed different places. PSAT flows into the CARAT dashboard. SAT feeds
only the KIPP Forward SAT sheets, and reaches CARAT after the user loads those
into Salesforce: see _Step 6_. Tell the user which one a paste affects.

## Step 0: File arrival

College Board sends score files only to the staff member with College Board
score-reporting access, who covers every NJ and FL high school. That person
downloads each file and hands it to the data team, who upload it to Couchdrop
under `/data-team/kipptaf/collegeboard/sat` or `/psat`. The Couchdrop sensor
then materializes the raw asset with no manual step.

Couchdrop paths are folders in a shared Google Drive: the sensor lists the Drive
folder whose ID is `folder_id` in
`src/teamster/code_locations/kipptaf/couchdrop/sensors.py`, which is
`/data-team/kipptaf`. Uploading means dragging the CSV into that Drive
subfolder. When the person who downloads the files asks how to upload, point
them to the data team.

The filename must match the asset's `remote_file_regex` in
`src/teamster/code_locations/kipptaf/collegeboard/assets.py`, and for PSAT the
test-type token must be one of its static partitions. A file that doesn't match
is skipped without an error, so it looks like "no new scores". When the user
says a file was uploaded but Step 1 shows no new raw materialization, check the
filename first, and tell the user to keep the filename College Board gave it.

## Step 1: Ingestion check

Compare `mcp__dagster__get_asset_materializations` for the raw asset
(`kipptaf/collegeboard/sat` or `kipptaf/collegeboard/psat`) against its staging
model (`kipptaf/collegeboard/stg_collegeboard__sat` or `__psat`). A raw
materialization newer than staging's last one means staging has not rebuilt. Ask
before launching anything, the same way as AP Phase 1 in [ap.md](ap.md).

## Step 2: Count the gaps

```sql
with
    ids as (
        select 'SAT' as test, cb_id,
        from `teamster-332318.kipptaf_collegeboard.stg_collegeboard__sat`
        union all
        select 'PSAT' as test, cb_id,
        from `teamster-332318.kipptaf_collegeboard.stg_collegeboard__psat`
    )

select
    ids.test,
    count(distinct ids.cb_id) as distinct_cb_ids,
    count(distinct if(xw.college_board_id is null, ids.cb_id, null)) as gaps,
from ids
left join
    `teamster-332318.kipptaf_google_sheets.stg_google_sheets__collegeboard__sat_id_crosswalk`
    as xw
    on ids.cb_id = xw.college_board_id
group by ids.test
```

Between loads this reads zero gaps, so any gap comes from a new file. Report
today's counts and ask before running the match.

## Step 3: Run the tiered match

```bash
uv run dbt compile --select "path:analyses/collegeboard_sat_psat_tiered_crosswalk_match.sql" \
    --project-dir src/dbt/kipptaf --target prod
```

Run the compiled SQL
(`src/dbt/kipptaf/target/compiled/kipptaf/analyses/collegeboard_sat_psat_tiered_crosswalk_match.sql`)
via the BigQuery MCP. Its header comment defines the tiers. The one AP lacks is
Tier S: SAT and PSAT files carry `secondary_id`, which schools fill with the
PowerSchool `student_number`, accepted only when the DOB also agrees.
`district_student_id` is almost never filled (10 of 4,405 rows) and never agrees
with the crosswalk; ignore it.

Validated 2026-09-24 by running every current ID through the match
(`--vars '{sat_psat_match_all_ids: true}'`) and scoring it against the
crosswalk: all 3,035 `resolved` rows agreed, 30 went to `flagged_for_review` (7
of them Tier S rows whose `secondary_id` named the wrong student), 1 was
`ambiguous`, and 14 were `no_match`. Rerun that validation after changing a
tier.

## Step 4: Deliver, paste, reconcile

Present counts per tier and bucket, then follow _Handing rows to the user_ in
[SKILL.md](../SKILL.md) with destination tab
`src_collegeboard__sat_id_crosswalk`. `flagged_for_review` rows go in chat as a
table (CB name/DOB/gender against PS name/DOB/gender) for the user to decide
individually. `ambiguous` rows (several candidates the first-name tiebreak
couldn't narrow) go in chat the same way, with the candidates listed. For
`no_match` rows, run _No-match root cause review_ in [ap.md](ap.md).

## Step 5: Pipeline QA

Run _Pipeline QA after a crosswalk update_ in [SKILL.md](../SKILL.md).

## Step 6: SAT to Overgrad and Salesforce

Two tabs in the `unified_kfwd_processes_document` exposure (its `url` is the
sheet) list the College Board SAT scores Salesforce doesn't have yet. The user
loads both by hand:

| Model                        | Destination | How                                                |
| ---------------------------- | ----------- | -------------------------------------------------- |
| `rpt_gsheets__kippfwd_ogsat` | Overgrad    | manual upload to student profiles                  |
| `rpt_gsheets__kippfwd_sfsat` | Salesforce  | Dataloader bulk insert into `Standardized_Test__c` |

Order matters. Both models keep only scores with no matching kippadb record, so
once the Salesforce load syncs back (`kipptaf/kippadb/Standardized_Test__c`),
those rows leave both tabs, the Overgrad one included. Tell the user to upload
to Overgrad first, or to save a copy of both tabs before running Dataloader.

Miami is excluded from both models, so FL high school SAT scores never appear on
either tab and have no path into Salesforce or Overgrad. When a load includes FL
schools, say so in the report rather than implying they're on their way.

After the Dataloader insert, confirm it landed: wait for a
`kipptaf/kippadb/Standardized_Test__c` materialization later than the load time
(`mcp__dagster__get_asset_materializations`), then check that `_sfsat` no longer
lists the loaded test dates. Rows still listed mean the insert failed or a
record doesn't match on student, test date and score type. CARAT shows the
scores after `int_assessments__all_college_assessments` rebuilds and the
workbook's next extract refresh.

## Gotcha: unresolved SAT scores vanish instead of showing as unmatched

`int_collegeboard__sat_unpivot` deduplicates on `powerschool_student_number`
(latest `report_date` wins) after the crosswalk left join. Every unresolved row
has a null student number, so they all fall into one partition and only one
survives. A backlog of SAT gaps therefore shows up downstream as a single
null-student row, not as one per student. Count gaps from staging (Step 2),
never from the unpivot. PSAT does not deduplicate, so its unresolved rows
survive with a null student number.

## Gotcha: a second College Board account can hide sittings

The same dedupe keeps one SAT report per student across all of that student's
College Board IDs. Each report lists up to six sittings, so a student with two
accounts loses any sitting that appears only in the older account's report.
After a load that adds a second ID for a student, check that no sitting drops:

```sql
with
    s as (
        select
            xw.powerschool_student_number as sn,
            sat.cb_id,
            sat.report_date,
            [
                admin1_sat_date, admin2_sat_date, admin3_sat_date,
                admin4_sat_date, admin5_sat_date, admin6_sat_date
            ] as dates,
        from `teamster-332318.kipptaf_collegeboard.stg_collegeboard__sat` as sat
        inner join
            `teamster-332318.kipptaf_google_sheets.stg_google_sheets__collegeboard__sat_id_crosswalk`
            as xw
            on sat.cb_id = xw.college_board_id
    ),

    multi as (select sn, from s group by sn having count(distinct cb_id) > 1),

    kept as (
        select sn, dates,
        from s
        where sn in (select sn from multi)
        qualify
            row_number() over (partition by sn order by report_date desc) = 1
    ),

    all_dates as (
        select distinct s.sn, d,
        from s, unnest(s.dates) as d
        where s.sn in (select sn from multi) and d is not null
    )

select
    count(distinct a.sn) as students_with_2plus_ids,
    countif(a.d not in unnest(k.dates)) as sittings_dropped,
from all_dates as a
inner join kept as k using (sn)
```

A nonzero `sittings_dropped` is a code fix in `int_collegeboard__sat_unpivot`,
not a crosswalk fix. Report the count, never the students.
