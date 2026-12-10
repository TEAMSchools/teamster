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

    located as (
        -- trunk-ignore(sqlfluff/AM04): union_relations produces dynamic columns
        select
            u.* except (_dbt_source_relation, sync_date) replace (
                coalesce(u.device_date, u.sync_date) as device_date
            ),

            lc.location_region as region,
            lc.location_abbreviation as school,
            lc.location_powerschool_school_id as schoolid,

            -- Amplify files 2 children under one id now and then; every row of
            -- a colliding probe is dropped rather than guessed between
            count(*) over (
                partition by
                    lc.location_region,
                    u.student_primary_id,
                    u.school_year,
                    u.pm_period,
                    u.measure,
                    u.assessment_grade,
                    u.probe_number
            ) as n_probe_rows,
        from union_relations as u
        left join
            {{ ref("int_people__location_crosswalk") }} as lc
            on u.school_name = lc.location_name
    )

select * except (n_probe_rows),
from located
where n_probe_rows = 1
