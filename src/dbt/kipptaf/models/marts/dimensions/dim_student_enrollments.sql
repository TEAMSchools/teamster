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
    coalesce(enr.is_504, false) as is_504,
    coalesce(enr.is_out_of_district, false) as is_out_of_district,

    coalesce(enr.rn_undergrad = 1, false) as is_latest_enrollment,
    coalesce(
        enr.school_level = 'MS' and enr.rn_school_level = 1, false
    ) as is_latest_middle_school_enrollment,

    {{
        has_enrolled_day(
            "enr.entrydate",
            "enr.last_enrolled_date",
            "syr.school_first_in_session_date",
            "syr.school_last_in_session_date",
        )
    }} as has_enrolled_day,

    -- Miami has no studentid, so it never matches and stays false
    if(
        current_date('{{ var("local_timezone") }}')
        between tut.enter_date and tut.exit_date,
        true,
        false
    ) as is_tutoring,

from {{ ref("int_students__enrollment_stints") }} as enr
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
left join
    {{ ref("int_students__school_year_rollup") }} as syr
    on enr.schoolid = syr.schoolid
    and enr._dbt_source_project = syr._dbt_source_project
    and enr.academic_year = syr.academic_year
left join
    {{ ref("int_students__program_enrollments") }} as tut
    on enr.studentid = tut.studentid
    and enr.academic_year = tut.academic_year
    and enr._dbt_source_project = tut._dbt_source_project
    and tut.specprog_name = 'Tutoring'
    and tut.rn_student_program_year_desc = 1
