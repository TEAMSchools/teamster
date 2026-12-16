-- PowerSchool only: Focus's student_gpa_calculated has no term-grained row.
-- A Focus branch joins here when Focus produces a term GPA.
select
    _dbt_source_relation,
    _dbt_source_project,
    studentid,
    schoolid,
    yearid,
    academic_year,
    term_name,
    semester,
    gpa_term,
    gpa_y1,
    gpa_y1_unweighted,
    gpa_semester,
    n_failing_y1,
    total_credit_hours_term,
    total_credit_hours_y1,
    grade_avg_term,
    grade_avg_y1,
    students_student_number as student_number,

    -- Miami's frozen PowerSchool archive predates the column; there schoolid
    -- is still the stored-grades school
    coalesce(cumulative_gpa_schoolid, schoolid) as cumulative_gpa_schoolid,
from {{ ref("int_powerschool__gpa") }}
