select
    region,
    school,
    student_number,
    student_name,
    grade_level,
    advisory_name,
    advisor_lastfirst,
    student_web_id as username,
    student_email as email,

    student_name || ' (' || student_number || ')' as dropdown_hash,

    -- the sheet's header stays exitdate; the value is the last enrolled day
    if(enroll_status = 2, last_enrolled_date, null) as exitdate,

    case
        when enroll_status = 0
        then 'Currently Enrolled'
        when enroll_status = 2
        then 'Transferred Out'
        when enroll_status = -1
        then 'Pre-Registered'
    end as enroll_status,
from {{ ref("int_extracts__student_enrollments") }}
where
    is_enrolled_y1
    and rn_year = 1
    and academic_year = {{ var("current_academic_year") }}
    and last_enrolled_date >= date({{ var("current_academic_year") }}, 8, 15)
order by student_name asc
