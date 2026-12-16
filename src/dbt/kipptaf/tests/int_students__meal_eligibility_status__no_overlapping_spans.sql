with
    spans as (
        select
            student_number,
            _dbt_source_project,
            effective_date_start,
            effective_date_end,
            lead(effective_date_start) over (
                partition by student_number, _dbt_source_project
                order by effective_date_start
            ) as next_start,
        from {{ ref("int_students__meal_eligibility_status") }}
    )

select
    student_number,
    _dbt_source_project,
    effective_date_start,
    effective_date_end,
    next_start,
from spans
where next_start is not null and next_start <= effective_date_end
