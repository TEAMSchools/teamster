with
    enrollments as (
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

            coalesce(enr.districtcoderesident_stint, 'Unknown') as resident_district,

            coalesce(enr.rn_undergrad = 1, false) as is_latest_enrollment,
            coalesce(
                enr.school_level = 'MS' and enr.rn_school_level = 1, false
            ) as is_latest_middle_school_enrollment,
        from {{ ref("int_students__student_enrollments") }} as enr
        left join
            {{ ref("int_students__schools") }} as sch
            on enr.schoolid = sch.school_number
            and enr._dbt_source_project = sch._dbt_source_project
    ),

    stint_enrolled_days as (
        select student_enrollment_key, logical_or(is_enrolled) as has_enrolled_day,
        from {{ ref("fct_student_attendance_enrollment_daily") }}
        group by student_enrollment_key
    )

select
    e.student_enrollment_key,
    e.student_key,
    e.location_key,
    e.entry_date_key,
    e.last_enrolled_date_key,
    e.academic_year,
    e.grade_level,
    e.graduation_year,
    e.is_retained_year,
    e.year_in_network,
    e.resident_district,
    e.is_latest_enrollment,
    e.is_latest_middle_school_enrollment,

    coalesce(sed.has_enrolled_day, false) as has_enrolled_day,
from enrollments as e
left join
    stint_enrolled_days as sed on e.student_enrollment_key = sed.student_enrollment_key
