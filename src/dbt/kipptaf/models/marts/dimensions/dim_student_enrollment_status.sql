select
    iep_classification,
    special_education_code,
    special_education_name,
    special_education_placement,
    meal_eligibility,
    is_ell,
    is_iep,
    is_meal_eligible,
    ela_bucket,
    math_bucket,

    {{
        student_enrollment_key(
            "student_number", "_dbt_source_project", "academic_year", "entrydate"
        )
    }} as student_enrollment_key,
from {{ ref("int_students__enrollment_status_rollup") }}
