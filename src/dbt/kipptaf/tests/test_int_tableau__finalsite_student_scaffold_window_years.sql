with
    expected_years as (
        select expected_year,
        from
            unnest(
                [
                    {{ var("finalsite_recruitment_year") }},
                    {{ var("finalsite_recruitment_year") }} + 1
                ]
            ) as expected_year
    ),

    -- grain projection, not dup-masking: one row per enrollment year present
    model_years as (
        select distinct enrollment_academic_year,
        from {{ ref("int_tableau__finalsite_student_scaffold") }}
    )

select e.expected_year,
from expected_years as e
left join model_years as m on e.expected_year = m.enrollment_academic_year
where m.enrollment_academic_year is null
