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

    coalesce(ise.rn_undergrad = 1, false) as is_latest_enrollment,
    coalesce(
        ise.school_level = 'MS' and ise.rn_school_level = 1, false
    ) as is_latest_middle_school_enrollment,

from {{ ref("int_students__student_enrollment_union") }} as enr
left join
    {{ ref("int_students__schools") }} as sch
    on enr.schoolid = sch.school_number
    and enr._dbt_source_project = sch._dbt_source_project
left join
    {{ ref("int_students__student_enrollments") }} as ise
    on enr.student_number = ise.student_number
    and enr._dbt_source_project = ise._dbt_source_project
    and enr.academic_year = ise.academic_year
    and enr.entrydate = ise.entrydate
    and enr.schoolid = ise.schoolid
