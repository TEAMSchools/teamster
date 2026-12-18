select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "item_id",
                "assignment_type",
                "effective_date_start",
            ]
        )
    }} as work_assignment_organizational_unit_key,

    {{ dbt_utils.generate_surrogate_key(["item_id"]) }} as work_assignment_key,

    assignment_type,
    business_unit_code,
    business_unit_name,
    department_code,
    department_name,
    cost_number_code as cost_center_code,
    cost_number_name as cost_center_name,
    effective_date_start as effective_start_date,
    effective_date_end as effective_end_date,

    if(effective_date_end = '9999-12-31', true, false) as is_current,
from {{ ref("int_people__work_assignment_periods_union") }}
where period_type = 'organizational_unit'
