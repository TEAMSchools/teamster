with
    attendance_calls as (
        select
            se.student_key,

            fc.date_key,
            fc.method,
            fc.topic,
            fc.reason,
            fc.outcome,
            fc.notes,

            concat(st.first_name, ' ', st.last_name) as communicator_name,

            -- the key breaks ties between calls logged at the same time
            row_number() over (
                partition by se.student_key, fc.date_key
                order by fc.`timestamp` desc, fc.family_communication_key asc
            ) as rn_date,
        from {{ ref("fct_family_communications") }} as fc
        inner join
            {{ ref("dim_student_enrollments") }} as se
            on fc.student_enrollment_key = se.student_enrollment_key
        left join
            {{ ref("dim_staff") }} as st on fc.communicator_staff_key = st.staff_key
        where
            fc.academic_year = {{ var("current_academic_year") }}
            and fc.is_attendance_call
            and fc.outcome = 'Completed'
    ),

    attendance_days as (
        select
            se.student_key,

            -- exact decimal sums, so a rate on a rounding midpoint rounds the
            -- same way every time
            cast(fa.attendance_value as numeric) as attendance_value,
        from {{ ref("fct_student_attendance_enrollment_daily") }} as fa
        inner join
            {{ ref("dim_student_enrollments") }} as se
            on fa.student_enrollment_key = se.student_enrollment_key
        where
            fa.academic_year = {{ var("current_academic_year") }}
            and fa.membership_value = 1
            and fa.attendance_value is not null
            and fa.date_key <= current_date('{{ var("local_timezone") }}')
    ),

    attendance_year as (
        select
            student_key,

            cast(sum(1 - attendance_value) as float64) as absences_year,
            cast(round(avg(attendance_value), 3) as float64) as ada_year,
        from attendance_days
        group by student_key
    ),

    absences as (
        select
            fa.date_key as att_date,
            fa.attendance_code as att_code,

            se.academic_year,
            se.grade_level,
            se.is_retained_year,

            s.lea_student_identifier as student_number,
            s.gender_identity as gender,

            l.abbreviation as school_abbreviation,

            r.name as region,

            cs.identifier as team,

            t.term_name as term,

            ay.absences_year as abs_count,
            ay.ada_year as ada,

            ac.communicator_name as commlog_staff_name,
            ac.reason as commlog_reason,
            ac.notes as commlog_notes,
            ac.topic as commlog_topic,
            ac.method as commlog_type,
            ac.outcome as commlog_status,

            if(se.is_out_of_district, 'OD', l.grade_band) as school_level,
            if(se.is_iep, 'Has IEP', 'No IEP') as iep_status,

            if(
                ac.student_key is not null and ac.reason not like 'Att: Unknown%',
                true,
                false
            ) as is_successful,

            if(
                ac.student_key is not null and ac.reason not like 'Att: Unknown%', 1, 0
            ) as is_successful_int,

            -- The workbook shows the name as the source system wrote it:
            -- PowerSchool's lastfirst carries the middle name, Miami's Focus
            -- name does not.
            case
                when r.name = 'Miami' or s.middle_name is null
                then s.full_name
                else concat(s.full_name, ' ', s.middle_name)
            end as lastfirst,

            -- The workbook reads the numeric status code. 'Inactive' decodes
            -- both -2 and 1; it maps to 1, the only one students hold.
            case
                s.enrollment_status
                when 'Inactive'
                then 1
                when 'Pre-registered'
                then -1
                when 'Currently Enrolled'
                then 0
                when 'Transferred Out'
                then 2
                when 'Graduated'
                then 3
                when 'Imported as Historical'
                then 4
            end as enroll_status,
        from {{ ref("fct_student_attendance_enrollment_daily") }} as fa
        inner join
            {{ ref("dim_student_enrollments") }} as se
            on fa.student_enrollment_key = se.student_enrollment_key
        inner join {{ ref("dim_students") }} as s on se.student_key = s.student_key
        left join {{ ref("dim_locations") }} as l on se.location_key = l.location_key
        left join {{ ref("dim_regions") }} as r on l.region_key = r.region_key
        left join
            {{ ref("dim_student_section_enrollments") }} as sse
            on se.student_enrollment_key = sse.student_enrollment_key
            and sse.is_current_homeroom
        left join
            {{ ref("dim_course_sections") }} as cs
            on sse.course_section_key = cs.course_section_key
        left join {{ ref("dim_terms") }} as t on fa.term_key = t.term_key
        left join attendance_year as ay on se.student_key = ay.student_key
        left join
            attendance_calls as ac
            on se.student_key = ac.student_key
            and fa.date_key = ac.date_key
            and ac.rn_date = 1
        where
            fa.academic_year = {{ var("current_academic_year") }}
            and fa.is_absent = 1
            and fa.is_suspended is distinct from 1
            and fa.membership_value = 1
    )

select
    student_number,
    lastfirst,
    academic_year,
    region,
    school_level,
    school_abbreviation,
    grade_level,
    team,
    iep_status,
    gender,
    is_retained_year,
    enroll_status,
    abs_count,
    ada,
    att_date,
    att_code,
    commlog_staff_name,
    commlog_reason,
    commlog_notes,
    commlog_topic,
    commlog_type,
    commlog_status,
    term,
    is_successful,
    is_successful_int,

    /* TODO: Remove deprecated columns */
    null as rn_date,
    null as homeroom,
    null as att_comment,
    null as reporting_schoolid,
    null as followup_staff_name,
    null as followup_init_notes,
    null as followup_close_notes,
    null as drill_down,
from absences
