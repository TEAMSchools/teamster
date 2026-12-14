select
    _dbt_source_project,
    iep_classification,
    special_education_code,
    special_education_name,
    special_education_placement,
    is_iep,
    is_current,

    effective_date_start as effective_date_start_key,
    effective_date_end as effective_date_end_key,

    {{
        dbt_utils.generate_surrogate_key(
            ["student_number", "_dbt_source_project", "effective_date_start"]
        )
    }} as student_iep_status_key,

    {{ student_key("student_number") }} as student_key,

    {{
        student_enrollment_key(
            "student_number", "_dbt_source_project", "academic_year", "entrydate"
        )
    }} as student_enrollment_key,
from {{ ref("int_students__iep_status") }}
