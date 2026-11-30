with
    years as (
        select
            min(enrollment_academic_year) as min_year,
            max(enrollment_academic_year) as max_year,
            count(distinct enrollment_academic_year) as n_years,
        from {{ ref("int_tableau__finalsite_student_scaffold") }}
    )

select min_year, max_year, n_years,
from years
where
    min_year != {{ var("finalsite_recruitment_year") }}
    or max_year != {{ var("finalsite_recruitment_year") }} + 1
    or n_years != 2
