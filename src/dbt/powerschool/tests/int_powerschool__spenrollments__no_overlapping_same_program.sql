with
    enrollments as (
        select
            dcid,
            studentid,
            programid,
            academic_year,
            specprog_name,
            enter_date,

            coalesce(exit_date, '9999-12-31') as exit_date,
        from {{ ref("int_powerschool__spenrollments") }}
        where academic_year = {{ var("current_academic_year") }}
    )

select
    a.studentid,
    a.academic_year,
    a.specprog_name,
    a.dcid as dcid_a,
    a.enter_date as enter_date_a,
    b.dcid as dcid_b,
    b.enter_date as enter_date_b,
from enrollments as a
inner join
    enrollments as b
    on a.studentid = b.studentid
    and a.programid = b.programid
    and a.academic_year = b.academic_year
    and (
        a.enter_date < b.enter_date or (a.enter_date = b.enter_date and a.dcid < b.dcid)
    )
    -- a shared enter date counts even when 1 record exits on or before it enters
    and (a.enter_date = b.enter_date or a.exit_date > b.enter_date)
