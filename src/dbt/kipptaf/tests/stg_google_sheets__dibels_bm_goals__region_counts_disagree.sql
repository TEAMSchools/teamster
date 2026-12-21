-- Rationale lives in this test's tests/properties.yml description.
select
    academic_year,
    region,
    assessment_grade_int,
    `period`,

    count(distinct n_admin_season_region_gl_at_above_expected) as n_all_values,
    count(distinct n_admin_season_region_gl_at_above_expected_iep) as n_iep_values,
    count(distinct n_admin_season_region_gl_at_above_expected_mll) as n_mll_values,
    count(distinct n_admin_season_region_gl_all) as n_students_values,
    count(distinct n_admin_season_region_gl_at_above) as n_at_above_values,
    count(distinct n_admin_season_region_gl_at_above_gap) as n_gap_values,
from {{ ref("stg_google_sheets__dibels_bm_goals") }}
group by academic_year, region, assessment_grade_int, `period`
having
    count(distinct n_admin_season_region_gl_at_above_expected) > 1
    or count(distinct n_admin_season_region_gl_at_above_expected_iep) > 1
    or count(distinct n_admin_season_region_gl_at_above_expected_mll) > 1
    or count(distinct n_admin_season_region_gl_all) > 1
    or count(distinct n_admin_season_region_gl_at_above) > 1
    or count(distinct n_admin_season_region_gl_at_above_gap) > 1
