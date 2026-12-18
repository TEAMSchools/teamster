select
    {{ dbt_utils.generate_surrogate_key(["item_id", "effective_date_start"]) }}
    as work_assignment_job_key,

    {{ dbt_utils.generate_surrogate_key(["item_id"]) }} as work_assignment_key,

    job_title as position_title,
    job_code,
    job_function_code,
    job_function_description,
    job_code_name as job_code_description,
    effective_date_start as effective_start_date,
    effective_date_end as effective_end_date,

    if(effective_date_end = '9999-12-31', true, false) as is_current,
from {{ ref("int_people__work_assignment_periods_union") }}
where period_type = 'job'
