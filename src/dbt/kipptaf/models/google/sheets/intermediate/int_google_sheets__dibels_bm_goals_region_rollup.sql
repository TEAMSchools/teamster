with
    region_counts as (
        select
            g.academic_year,
            g.region,
            g.assessment_grade_int as grade_level,
            g.period as administration_period,

            l.business_unit_code,
            l.dagster_code_location as _dbt_source_project,

            max(g.n_admin_season_region_gl_at_above_expected) as region_all,
            max(g.n_admin_season_region_gl_at_above_expected_iep) as region_iep,
            max(g.n_admin_season_region_gl_at_above_expected_mll) as region_mll,
            max(g.n_admin_season_region_gl_all) as region_students,
            max(g.n_admin_season_region_gl_at_above) as region_at_above,
            max(g.n_admin_season_region_gl_at_above_gap) as region_gap,
            count(distinct g.n_admin_season_region_gl_at_above_expected) as n_all,
            count(distinct g.n_admin_season_region_gl_at_above_expected_iep) as n_iep,
            count(distinct g.n_admin_season_region_gl_at_above_expected_mll) as n_mll,
            count(distinct g.n_admin_season_region_gl_all) as n_students,
            count(distinct g.n_admin_season_region_gl_at_above) as n_at_above,
            count(distinct g.n_admin_season_region_gl_at_above_gap) as n_gap,
        from {{ ref("stg_google_sheets__dibels_bm_goals") }} as g
        -- drops a school the locations sheet lacks on purpose; the goals
        -- sheet's school relationships test names it
        inner join
            {{ ref("stg_google_sheets__people__locations") }} as l
            on g.school = l.abbreviation
        group by
            g.academic_year,
            g.region,
            g.assessment_grade_int,
            g.period,
            l.business_unit_code,
            l.dagster_code_location
    )

-- a count the school rows disagree on is left null on purpose; the sheet's
-- region_counts_disagree test names the group
select
    academic_year,
    region,
    business_unit_code,
    _dbt_source_project,
    grade_level,
    administration_period,

    if(n_all = 1, region_all, null) as region_all,
    if(n_iep = 1, region_iep, null) as region_iep,
    if(n_mll = 1, region_mll, null) as region_mll,
    if(n_students = 1, region_students, null) as region_students_count,
    if(n_at_above = 1, region_at_above, null) as region_at_above_count,
    if(n_gap = 1, region_gap, null) as region_at_above_gap,
from region_counts
