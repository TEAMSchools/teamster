select
    {{
        dbt_utils.generate_surrogate_key(
            ["academic_year", "location_key", "assessment_grade_int", "period"]
        )
    }} as dibels_benchmark_school_goal_key,

    location_key,
    academic_year,

    assessment_grade_int as grade_level,
    `period` as administration_period,
    n_admin_season_school_gl_all as n_students,
    n_admin_season_school_gl_at_above as n_students_at_above,
    n_admin_season_school_gl_bl_wb as n_students_below_well_below,
    n_admin_season_school_gl_at_above_expected as n_students_at_above_expected,
    n_admin_season_school_gl_at_above_gap as n_students_at_above_gap,
from {{ ref("int_assessments__dibels_benchmark_goals") }}
-- a sheet school name that matches no school cannot be keyed; the intermediate's
-- warn test lists it
where location_key is not null
