select
    {{ dbt_utils.generate_surrogate_key(["item_id", "effective_date_start"]) }}
    as work_assignment_reporting_relationship_key,

    {{ dbt_utils.generate_surrogate_key(["item_id"]) }} as work_assignment_key,

    if(
        manager_employee_number is not null,
        {{ dbt_utils.generate_surrogate_key(["manager_employee_number"]) }},
        cast(null as string)
    ) as manager_staff_key,

    effective_date_start as effective_start_date,
    effective_date_end as effective_end_date,

    if(effective_date_end = '9999-12-31', true, false) as is_current,
from {{ ref("int_people__work_assignment_periods_union") }}
where period_type = 'reporting_relationship'
