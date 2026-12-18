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
    is_goal_met,
from {{ ref("int_people__recruitment_demo_goals") }}
