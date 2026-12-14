select
    _dbt_source_project,
    `subject`,
    bucket,
    assignment_date,
    is_latest_in_enrollment,

    effective_date_start as effective_date_start_key,
    effective_date_end as effective_date_end_key,

    {{
        dbt_utils.generate_surrogate_key(
            [
                "student_number",
                "_dbt_source_project",
                "academic_year",
                "entrydate",
                "subject",
                "assignment_date",
            ]
        )
    }} as student_bucket_status_key,

    {{ student_key("student_number") }} as student_key,

    {{
        student_enrollment_key(
            "student_number", "_dbt_source_project", "academic_year", "entrydate"
        )
    }} as student_enrollment_key,
from {{ ref("int_students__bucket_status") }}
