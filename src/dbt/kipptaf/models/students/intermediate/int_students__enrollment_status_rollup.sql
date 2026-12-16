select
    student_number,
    _dbt_source_project,
    academic_year,
    entrydate,

    max(iep_classification) as iep_classification,
    max(special_education_code) as special_education_code,
    max(special_education_name) as special_education_name,
    max(special_education_placement) as special_education_placement,
    max(meal_eligibility) as meal_eligibility,

    coalesce(logical_or(is_ell), false) as is_ell,
    coalesce(logical_or(is_iep), false) as is_iep,
    coalesce(logical_or(is_meal_eligible), false) as is_meal_eligible,
from {{ ref("int_students__enrollment_status_union") }}
where rn_status = 1
group by student_number, _dbt_source_project, academic_year, entrydate
