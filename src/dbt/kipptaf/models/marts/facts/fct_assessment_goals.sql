with
    goals as (
        select
            academic_year,
            region,
            school,
            location_key,
            _dbt_source_project,
            grade_level,
            administration_period,
            target_administration_period,
            goal_level,
            student_group,
            students_needed_count,

            -- a school row reaches its region through dim_locations
            if(goal_level = 'region', business_unit_code, null) as region_code,
        from {{ ref("int_assessments__benchmark_goal_counts_unpivot") }}
    )

select
    location_key,
    goal_level,
    grade_level,
    student_group,
    target_administration_period,
    students_needed_count,

    'At/Above' as goal_type,

    {{
        dbt_utils.generate_surrogate_key(
            [
                "goal_level",
                "'dibels'",
                "academic_year",
                "region",
                "school",
                "grade_level",
                "administration_period",
                "student_group",
                "'At/Above'",
            ]
        )
    }} as assessment_goal_key,

    {{
        assessment_administration_key(
            "'dibels'",
            "'Composite'",
            "null",
            "academic_year",
            "_dbt_source_project",
            "administration_period",
            "null",
            "null",
        )
    }} as assessment_administration_key,

    {{ region_key("region_code", nullable=true) }} as region_key,
from goals
