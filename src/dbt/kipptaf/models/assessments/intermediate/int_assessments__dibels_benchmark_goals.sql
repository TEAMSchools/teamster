select
    g.academic_year,
    g.region,
    g.school,
    g.assessment_grade_int,
    g.`period`,
    g.benchmark_goal_season,
    g.grade_goal,
    g.grade_range_goal,
    g.n_admin_season_school_gl_all,
    g.n_admin_season_school_gl_at_above,
    g.n_admin_season_school_gl_bl_wb,
    g.n_admin_season_school_gl_at_above_expected,
    g.n_admin_season_school_gl_at_above_gap,
    g.n_admin_season_region_gl_all,
    g.n_admin_season_region_gl_at_above,
    g.n_admin_season_region_gl_bl_wb,
    g.n_admin_season_region_gl_at_above_expected,
    g.n_admin_season_region_gl_at_above_gap,

    l.location_key,
    l.business_unit_code,
from {{ ref("stg_google_sheets__dibels_bm_goals") }} as g
left join
    {{ ref("stg_google_sheets__people__locations") }} as l
    on g.school = l.abbreviation
    and not l.is_campus
    and not l.is_pathways
