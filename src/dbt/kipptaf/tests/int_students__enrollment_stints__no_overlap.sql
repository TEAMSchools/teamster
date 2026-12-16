select a.student_number, a._dbt_source_project, a.academic_year, a.entrydate,
from {{ ref("int_students__enrollment_stints") }} as a
inner join
    {{ ref("int_students__enrollment_stints") }} as b
    on a.student_number = b.student_number
    and a._dbt_source_project = b._dbt_source_project
    and a.academic_year = b.academic_year
    and a.entrydate < b.entrydate
    and a.last_enrolled_date >= b.entrydate
