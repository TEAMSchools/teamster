with
    goals_by_season as (
        select
            academic_year,
            region,
            grade_level,
            `period`,
            population,
            grade_goal_type,
            grade_goal,
            grade_range_goal,
        from {{ ref("stg_google_sheets__dibels_foundation_goals") }}

        union all

        -- a grade with no MOY row on the sheet takes its EOY goal at MOY
        select
            e.academic_year,
            e.region,
            e.grade_level,

            'MOY' as `period`,

            e.population,
            e.grade_goal_type,
            e.grade_goal,
            e.grade_range_goal,
        from {{ ref("stg_google_sheets__dibels_foundation_goals") }} as e
        left join
            {{ ref("stg_google_sheets__dibels_foundation_goals") }} as m
            on e.academic_year = m.academic_year
            and e.region = m.region
            and e.grade_level = m.grade_level
            and e.population = m.population
            and e.grade_goal_type = m.grade_goal_type
            and m.period = 'MOY'
        where e.period = 'EOY' and m.academic_year is null
    )

select
    academic_year,
    region,
    grade_level,
    `period`,
    population,
    grade_goal_type,
    grade_goal,
    grade_range_goal,

    'dibels' as score_source,
from goals_by_season
