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
    enr.exitdate as exit_date_key,

    enr.academic_year,
    enr.grade_level,
    enr.cohort_primary as graduation_year,
    enr.is_retained_year,
    enr.year_in_network,

    coalesce(se.is_out_of_district, false) as is_out_of_district,
    coalesce(enr.districtcoderesident_stint, 'Unknown') as resident_district_code,

from {{ ref("int_students__student_enrollment_union") }} as enr
left join
    {{ ref("int_students__schools") }} as sch
    on enr.schoolid = sch.school_number
    and enr._dbt_source_project = sch._dbt_source_project
left join
    {{ ref("int_students__student_enrollments") }} as se
    on enr.student_number = se.student_number
    and enr._dbt_source_project = se._dbt_source_project
    and enr.academic_year = se.academic_year
    and enr.entrydate = se.entrydate
    and enr.schoolid = se.schoolid
