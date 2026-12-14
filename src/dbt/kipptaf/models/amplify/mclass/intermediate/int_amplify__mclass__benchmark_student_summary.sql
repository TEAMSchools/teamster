with
    union_relations as (
        {{
            dbt_utils.union_relations(
                relations=[
                    ref("stg_amplify__mclass__sftp__benchmark_student_summary"),
                    ref("stg_amplify__mclass__api__benchmark_student_summary"),
                ],
                source_column_name="_dbt_source_relation_2",
            )
        }}
    ),

    location_xref as (
        select
            ur.*,

            x.location_abbreviation as school,
            x.location_powerschool_school_id as schoolid,
            x.location_dagster_code_location as _dbt_source_project,

            initcap(
                regexp_extract(x.location_dagster_code_location, r'kipp(\w+)')
            ) as region,

            count(*) over (
                partition by
                    ur._dbt_source_relation,
                    ur._dbt_source_relation_2,
                    x.location_dagster_code_location,
                    ur.student_primary_id,
                    ur.school_year,
                    ur.benchmark_period,
                    ur.assessment_grade
            ) as n_grade_collisions,

            -- a null date is not a shared day
            if(
                ur.device_date is not null,
                count(*) over (
                    partition by
                        ur._dbt_source_relation,
                        ur._dbt_source_relation_2,
                        x.location_dagster_code_location,
                        ur.student_primary_id,
                        ur.school_year,
                        ur.benchmark_period,
                        ur.device_date
                ),
                1
            ) as n_day_collisions,
        from union_relations as ur
        left join
            {{ ref("int_people__location_crosswalk") }} as x
            on ur.school_name = x.location_name
    ),

    sittings as (
        select
            *,

            -- a sitting with no grade matches no expectation and must not win a
            -- sitting pick
            n_grade_collisions = 1
            and n_day_collisions = 1
            and assessment_grade is not null as is_trusted_sitting,
        from location_xref
    )

select
    * except (
        student_primary_id, n_grade_collisions, n_day_collisions, is_trusted_sitting
    ),

    {{
        focus_student_number(
            "student_primary_id", "academic_year", "_dbt_source_project"
        )
    }} as student_primary_id,

from sittings
where is_trusted_sitting
