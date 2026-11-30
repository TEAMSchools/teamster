with
    -- grain projection, not dup-masking: region columns repeat on every school row
    region_goals as (
        select distinct
            academic_year,
            business_unit_code,
            assessment_grade_int,
            `period`,
            benchmark_goal_season,
            grade_goal,
            grade_range_goal,
            n_admin_season_region_gl_all,
            n_admin_season_region_gl_at_above,
            n_admin_season_region_gl_bl_wb,
            n_admin_season_region_gl_at_above_expected,
            n_admin_season_region_gl_at_above_gap,
        from {{ ref("int_assessments__dibels_benchmark_goals") }}
        -- a sheet school name that matches no school carries no region
        where business_unit_code is not null
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            ["academic_year", "business_unit_code", "assessment_grade_int", "period"]
        )
    }} as dibels_benchmark_region_goal_key,

    {{ region_key("business_unit_code") }} as region_key,

    academic_year,
    grade_goal,
    grade_range_goal,

    assessment_grade_int as grade_level,
    `period` as administration_period,
    benchmark_goal_season as goal_season,
    n_admin_season_region_gl_all as n_students,
    n_admin_season_region_gl_at_above as n_students_at_above,
    n_admin_season_region_gl_bl_wb as n_students_below_well_below,
    n_admin_season_region_gl_at_above_expected as n_students_at_above_expected,
    n_admin_season_region_gl_at_above_gap as n_students_at_above_gap,
from region_goals
