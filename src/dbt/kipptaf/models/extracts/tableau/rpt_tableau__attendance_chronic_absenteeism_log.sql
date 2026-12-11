with
    abs_count as (
        select
            co._dbt_source_relation,
            co._dbt_source_project,
            co.student_number,
            co.student_name,
            co.academic_year,
            co.region,
            co.reporting_schoolid,
            co.school,
            co.grade_level,
            co.advisor_lastfirst,

            count(att.calendardate) as n_absences,
        from {{ ref("int_extracts__student_enrollments") }} as co
        inner join
            {{ ref("int_students__attendance_daily") }} as att
            on co.student_number = att.student_number
            and att.calendardate between co.entrydate and co.last_enrolled_date
            and co._dbt_source_project = att._dbt_source_project
            -- 'A%' covers A, AD, and AE. Focus's U is conformed to A upstream,
            -- so Miami is counted by the same predicate rather than a branch.
            and att.att_code like 'A%'  -- change to exclude AE
        where
            co.academic_year = {{ var("current_academic_year") }}
            and co.rn_year = 1
            and co.enroll_status = 0
        group by
            co._dbt_source_relation,
            co._dbt_source_project,
            co.student_number,
            co.student_name,
            co.academic_year,
            co.region,
            co.reporting_schoolid,
            co.school,
            co.grade_level,
            co.advisor_lastfirst
    )

select
    ac.student_number,
    ac.student_name as lastfirst,
    ac.region,
    ac.reporting_schoolid,
    ac.school as school_abbreviation,
    ac.grade_level,
    ac.advisor_lastfirst as team,
    ac.n_absences,

    cl.user_full_name as commlog_staff_name,
    cl.reason as commlog_reason,
    cl.response as commlog_notes,
    cl.topic as commlog_topic,

    null as followup_staff_name,
    null as followup_init_notes,
    null as followup_close_notes,
    null as followup_outstanding,
    null as homeroom,
from abs_count as ac
left join
    {{ ref("int_deanslist__comm_log") }} as cl
    on ac.student_number = cl.student_school_id
    and ac.academic_year = cl.academic_year
    and ac._dbt_source_project = cl._dbt_source_project
    and cl.reason like 'Chronic%'
