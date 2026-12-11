-- Rationale lives in this test's tests/properties.yml description.
select
    academic_year,
    region,
    admin_season,
    assessment_grade,
    round_number,

    count(distinct coalesce(pm_goal_criteria, 'OR')) as n_criteria,
from {{ ref("stg_google_sheets__dibels_pm_goals") }}
where pm_goal_include is null
group by academic_year, region, admin_season, assessment_grade, round_number
having count(distinct coalesce(pm_goal_criteria, 'OR')) > 1
