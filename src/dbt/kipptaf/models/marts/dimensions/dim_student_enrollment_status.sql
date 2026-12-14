select
    r.iep_classification,
    r.special_education_code,
    r.special_education_name,
    r.special_education_placement,
    r.meal_eligibility,

    se.advisory_name as homeroom_name,
    se.advisory_section_number as homeroom_section_number,

    r.is_ell,
    r.is_iep,
    r.is_meal_eligible,
    r.ela_bucket,
    r.math_bucket,

    {{
        student_enrollment_key(
            "r.student_number",
            "r._dbt_source_project",
            "r.academic_year",
            "r.entrydate",
        )
    }} as student_enrollment_key,
from {{ ref("int_students__enrollment_status_rollup") }} as r
left join
    {{ ref("int_students__student_enrollments") }} as se
    on r.student_number = se.student_number
    and r._dbt_source_project = se._dbt_source_project
    and r.academic_year = se.academic_year
    -- graduate placeholders have no entrydate
    and r.entrydate is not distinct from se.entrydate
