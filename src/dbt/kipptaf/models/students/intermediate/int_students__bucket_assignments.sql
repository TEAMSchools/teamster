with
    assignment_union as (
        select
            academic_year,
            _dbt_source_project,
            student_number,
            `subject`,
            bucket,
            assignment_date,
            exit_date,
            n_active_assignments,

            'powerschool' as bucket_store,
        from {{ ref("int_powerschool__bucket_programs") }}

        union all

        select
            academic_year,
            _dbt_source_project,
            student_number,
            `subject`,
            bucket,
            assignment_date,
            exit_date,
            n_active_assignments,

            'focus' as bucket_store,
        from {{ ref("int_focus__bucket_memberships") }}
    )

select
    academic_year,
    _dbt_source_project,
    student_number,
    `subject`,
    bucket,
    bucket_store,
    assignment_date,
    exit_date,
    n_active_assignments,

    row_number() over (
        partition by academic_year, _dbt_source_project, student_number, `subject`
        order by assignment_date desc
    ) as rn_assignment_year_desc,
from assignment_union
