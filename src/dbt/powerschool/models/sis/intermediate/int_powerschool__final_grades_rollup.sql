with
    grade_rollup as (
        select
            studentid,
            academic_year,
            schoolid,
            storecode,

            sum(potential_credit_hours) as enrolled_credit_hours,

            sum(if(y1_letter_grade_adjusted in ('F', 'F*'), 1, 0)) as n_failing,
            sum(
                if(
                    y1_letter_grade_adjusted in ('F', 'F*')
                    and credittype in ('ENG', 'MATH', 'SCI', 'SOC'),
                    1,
                    0
                )
            ) as n_failing_core,
            sum(
                {# TODO: exclude credits if current year Y1 is stored #}
                if(
                    y1_letter_grade_adjusted not in ('F', 'F*'),
                    potential_credit_hours,
                    null
                )
            ) as projected_credits_y1_term,
        from {{ ref("base_powerschool__final_grades") }}
        group by studentid, academic_year, schoolid, storecode
    ),

    school_exits as (
        select studentid, academic_year, schoolid, max(exitdate) as school_exitdate,
        from {{ ref("base_powerschool__student_enrollments") }}
        group by studentid, academic_year, schoolid
    )

select
    r.studentid,
    r.academic_year,
    r.schoolid,
    r.storecode,
    r.enrolled_credit_hours,
    r.n_failing,
    r.n_failing_core,
    r.projected_credits_y1_term,

    /* a student with grades at 2 schools: the school they left last wins */
    row_number() over (
        partition by r.studentid, r.academic_year, r.storecode
        order by se.school_exitdate desc, r.schoolid desc
    ) as rn_student_year_term,
from grade_rollup as r
left join
    school_exits as se
    on r.studentid = se.studentid
    and r.academic_year = se.academic_year
    and r.schoolid = se.schoolid
