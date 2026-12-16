select
    {{
        student_enrollment_key(
            "enr.student_number",
            "enr._dbt_source_project",
            "enr.academic_year",
            "enr.entrydate",
        )
    }} as student_enrollment_key,

    {{ student_key("enr.student_number") }} as student_key,

    sch.location_key,

    enr.entrydate as entry_date_key,
    enr.last_enrolled_date as last_enrolled_date_key,

    enr.academic_year,
    enr.grade_level,
    enr.cohort_primary as graduation_year,
    enr.is_retained_year,
    enr.year_in_network,
    enr.has_enrolled_day,

    wide.is_sipps,

    pf.is_tutoring,

    enr.is_self_contained,

    sr.iep_classification,
    sr.special_education_code,
    sr.special_education_name,
    sr.special_education_placement,
    sr.meal_eligibility,
    sr.is_ell,
    sr.is_iep,
    sr.is_meal_eligible,

    coalesce(enr.districtcoderesident_stint, 'Unknown') as resident_district,
    coalesce(pf.is_504, false) as is_504,
    coalesce(enr.is_out_of_district, false) as is_out_of_district,

    coalesce(enr.rn_undergrad = 1, false) as is_latest_enrollment,
    coalesce(
        enr.school_level = 'MS' and enr.rn_school_level = 1, false
    ) as is_latest_middle_school_enrollment,

from {{ ref("int_students__enrollment_stints") }} as enr
left join
    {{ ref("int_students__enrollment_program_flags") }} as pf
    on enr.student_number = pf.student_number
    and enr._dbt_source_project = pf._dbt_source_project
    and enr.academic_year = pf.academic_year
    and enr.entrydate is not distinct from pf.entrydate
    and enr.schoolid is not distinct from pf.schoolid
-- TODO: Task 4 moves is_sipps off the wide model
left join
    {{ ref("int_students__student_enrollments") }} as wide
    on enr.student_number = wide.student_number
    and enr._dbt_source_project = wide._dbt_source_project
    and enr.academic_year = wide.academic_year
    and enr.entrydate is not distinct from wide.entrydate
    and enr.schoolid is not distinct from wide.schoolid
left join
    {{ ref("int_students__schools") }} as sch
    on enr.schoolid = sch.school_number
    and enr._dbt_source_project = sch._dbt_source_project
left join
    {{ ref("int_students__enrollment_status_rollup") }} as sr
    on enr.student_number = sr.student_number
    and enr._dbt_source_project = sr._dbt_source_project
    and enr.academic_year = sr.academic_year
    -- graduate placeholders have no entrydate
    and enr.entrydate is not distinct from sr.entrydate
