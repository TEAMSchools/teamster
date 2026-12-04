select
    _dbt_source_relation,
    _dbt_source_project,
    dcid,
    id,
    studentid,
    programid,
    gradelevel,
    sp_comment,
    enter_date,
    exitcode,
    student_number,
    academic_year,
    rn_student_program_year_desc,
    specprog_name,
    is_current,
    is_out_of_district,
    is_self_contained,

    -- PowerSchool stores the day after the last enrolled day
    date_sub(exit_date, interval 1 day) as last_enrolled_date,
from {{ ref("int_powerschool__spenrollments") }}
