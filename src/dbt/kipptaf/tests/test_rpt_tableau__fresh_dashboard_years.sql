select 'progress_to_goals' as model_name, academic_year, count(*) as n_rows,
from {{ ref("rpt_tableau__fresh_dashboard_progress_to_goals") }}
where
    academic_year not between {{ var("finalsite_recruitment_year") }}
    and {{ var("finalsite_recruitment_year") }} + 1
group by academic_year

union all

select 'aggregated' as model_name, academic_year, count(*) as n_rows,
from {{ ref("rpt_tableau__fresh_dashboard_aggregated") }}
where
    academic_year not between {{ var("finalsite_recruitment_year") }}
    and {{ var("finalsite_recruitment_year") }} + 1
group by academic_year

union all

select
    'qc' as model_name, enrollment_academic_year as academic_year, count(*) as n_rows,
from {{ ref("rpt_tableau__fresh_dashboard_qc") }}
where enrollment_academic_year != {{ var("finalsite_recruitment_year") }}
group by enrollment_academic_year
