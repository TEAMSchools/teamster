with
    weekly_demos as (
        select school, week_start, count(*) as demos_completed_in_week,
        from {{ ref("int_people__recruitment_interview_events") }}
        where counts_as_demo
        group by school, week_start
    ),

    goal_weeks as (
        select
            g.week_start_date,
            g.event_type,
            g.school,
            g.region,
            g.seats,
            g.goal_completed,
            g.notes,
            g.cadence,

            coalesce(d.demos_completed_in_week, 0) as demos_completed_in_week,
        from {{ ref("stg_google_sheets__recruitment__weekly_goals") }} as g
        left join
            weekly_demos as d
            on g.school = d.school
            and g.week_start_date = d.week_start
    ),

    with_previous as (
        select
            *,

            lag(demos_completed_in_week) over (
                partition by school order by week_start_date
            ) as demos_completed_previous_week,
        from goal_weeks
    ),

    final as (
        select
            week_start_date,
            event_type,
            school,
            region,
            seats,
            goal_completed,
            notes,
            cadence,
            demos_completed_in_week,

            if(
                cadence = 'biweekly',
                demos_completed_in_week + coalesce(demos_completed_previous_week, 0),
                demos_completed_in_week
            ) as demos_completed,
        from with_previous
    )

select
    week_start_date,
    event_type,
    school,
    region,
    seats,
    goal_completed,
    notes,
    cadence,
    demos_completed_in_week,
    demos_completed,

    demos_completed >= goal_completed as is_goal_met,
from final
