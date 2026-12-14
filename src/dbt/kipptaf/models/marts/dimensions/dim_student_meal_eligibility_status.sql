select
    _dbt_source_project,
    meal_eligibility,
    is_meal_eligible,
    is_current,

    effective_date_start as effective_date_start_key,
    effective_date_end as effective_date_end_key,

    {{
        dbt_utils.generate_surrogate_key(
            ["student_number", "_dbt_source_project", "effective_date_start"]
        )
    }} as student_meal_eligibility_status_key,

    {{ student_key("student_number") }} as student_key,

    {{
        student_enrollment_key(
            "student_number", "_dbt_source_project", "academic_year", "entrydate"
        )
    }} as student_enrollment_key,
from {{ ref("int_students__meal_eligibility_status") }}
