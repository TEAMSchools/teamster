-- Rationale lives in this test's tests/properties.yml description.
select
    academic_year,
    region,
    admin_season,
    grade,
    round_number,
    measure_standard_level,

    count(distinct coalesce(pm_goal_criteria, 'OR')) as n_criteria,
from {{ ref("stg_google_sheets__dibels__expected_assessments_by_levels") }}
where assessment_include is null and pm_goal_include is null
group by
    academic_year, region, admin_season, grade, round_number, measure_standard_level
having count(distinct coalesce(pm_goal_criteria, 'OR')) > 1
