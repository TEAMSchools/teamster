-- trunk-ignore(sqlfluff/ST06)
select
    -- trunk-ignore-begin(sqlfluff/RF05)
    student_number as `01 Student ID`,
    state_studentnumber as `02 Ssid`,
    student_last_name as `03 Last Name`,
    student_first_name as `04 First Name`,

    null as `05 Middle Name`,

    dob as `06 Birth Date`,
    schoolid as `07 Site ID`,
    entrydate as `08 Entry Date`,
    -- Illuminate expects the day after the last enrolled day
    date_add(last_enrolled_date, interval 1 day) as `09 Leave Date`,

    case
        when grade_level in (-2, -1)
        then 15
        when grade_level = 99
        then 14
        else grade_level + 1
    end as `10 Grade Level ID`,

    concat(academic_year, '-', (academic_year + 1)) as `11 Academic Year`,

    1 as `12 Is Primary Ada`,
    null as `13 Attendance Program ID`,
    null as `14 Exit Code ID`,
    null as `15 Session Type ID`,
    null as `16 Enrollment Entry Code`,
-- trunk-ignore-end(sqlfluff/RF05)
from {{ ref("int_extracts__student_enrollments") }}
-- Miami left Illuminate ahead of AY2026-27 (#4777, #5537)
where
    region in ('Newark', 'Camden', 'Paterson')
    and academic_year = {{ current_school_year(var("local_timezone")) }}
    and rn_year = 1
