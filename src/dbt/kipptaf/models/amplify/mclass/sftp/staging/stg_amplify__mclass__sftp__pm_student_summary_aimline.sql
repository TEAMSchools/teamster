-- TODO: add kipppaterson source once the file is available on their SFTP
with
    union_relations as (
        {{
            dbt_utils.union_relations(
                relations=[
                    source(
                        "kippnewark_amplify",
                        "stg_amplify__mclass__sftp__pm_student_summary_aimline",
                    ),
                ]
            )
        }}
    ),

    transformations as (
        -- trunk-ignore(sqlfluff/AM04): union_relations produces dynamic columns
        select
            * except (sync_date) replace (
                coalesce(device_date, sync_date) as device_date
            ),
        from union_relations
    ),

    located as (
        select
            t.* except (_dbt_source_relation),

            lc.location_region as region,
            lc.location_abbreviation as school,
            lc.location_powerschool_school_id as schoolid,

            regexp_replace(
                t._dbt_source_relation,
                r'kipp[a-z]+_',
                lc.location_dagster_code_location || '_'
            ) as _dbt_source_relation,

            -- Amplify files 2 children under one id now and then; every row of
            -- a colliding probe is dropped rather than guessed between
            count(*) over (
                partition by
                    lc.location_region,
                    t.student_primary_id,
                    t.school_year,
                    t.pm_period,
                    t.measure,
                    t.assessment_grade,
                    t.probe_number
            ) as n_probe_rows,
        from transformations as t
        left join
            {{ ref("int_people__location_crosswalk") }} as lc
            on t.school_name = lc.location_name
    )

select * except (n_probe_rows),
from located
where n_probe_rows = 1
