select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "enr.student_number",
                "enr._dbt_source_project",
                "enr.academic_year",
                "enr.entrydate",
            ]
        )
    }} as student_enrollment_key,

    {{ dbt_utils.generate_surrogate_key(["enr.student_number"]) }} as student_key,

    sch.location_key,

    enr.entrydate as entry_date_key,
    enr.last_enrolled_date as last_enrolled_date_key,

    enr.academic_year,
    enr.grade_level,
    enr.cohort_primary as graduation_year,
    enr.is_retained_year,
    enr.year_in_network,

    coalesce(enr.districtcoderesident_stint, 'Unknown') as resident_district_code,

    coalesce(enr.rn_undergrad = 1, false) as is_latest_enrollment,
    coalesce(
        enr.school_level = 'MS' and enr.rn_school_level = 1, false
    ) as is_latest_middle_school_enrollment,

from {{ ref("int_students__student_enrollments") }} as enr
left join
    {{ ref("int_students__schools") }} as sch
    on enr.schoolid = sch.school_number
    and enr._dbt_source_project = sch._dbt_source_project
