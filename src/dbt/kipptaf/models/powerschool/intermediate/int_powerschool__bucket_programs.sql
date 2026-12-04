with
    programs as (
        select
            academic_year,
            student_number,
            last_enrolled_date,
            _dbt_source_project,
            enter_date as assignment_date,

            trim(split(specprog_name, '-')[offset(0)]) as bucket,
            trim(split(specprog_name, '-')[safe_offset(1)]) as discipline,
        from {{ ref("int_students__program_enrollments") }}
        where specprog_name like 'Bucket%'
    ),

    -- trunk-ignore(sqlfluff/ST03): referenced via dbt_utils.deduplicate below
    assignments as (
        select
            academic_year,
            student_number,
            last_enrolled_date,
            _dbt_source_project,
            assignment_date,
            bucket,

            last_enrolled_date is null
            or last_enrolled_date
            >= current_date('{{ var("local_timezone") }}') as is_active,

            case
                discipline when 'ELA' then 'Reading' when 'Math' then 'Math'
            end as `subject`,

            countif(
                last_enrolled_date is null
                or last_enrolled_date >= current_date('{{ var("local_timezone") }}')
            ) over (
                partition by
                    academic_year, _dbt_source_project, student_number, discipline
            ) as n_active_assignments,
        from programs
    ),

    deduped as (
        {{
            dbt_utils.deduplicate(
                relation="assignments",
                partition_by="academic_year, _dbt_source_project, student_number, subject, assignment_date",
                order_by="is_active desc, bucket asc, last_enrolled_date desc",
            )
        }}
    ),

    sequenced as (
        select
            academic_year,
            _dbt_source_project,
            student_number,
            `subject`,
            bucket,
            assignment_date,
            last_enrolled_date,
            n_active_assignments,

            lead(assignment_date) over (
                partition by
                    academic_year, _dbt_source_project, student_number, `subject`
                order by assignment_date asc
            ) as next_assignment_date,
        from deduped
    )

select
    academic_year,
    _dbt_source_project,
    student_number,
    `subject`,
    bucket,
    assignment_date,
    n_active_assignments,

    -- a later assignment ends this one the day before it starts, so 2 never
    -- cover the same day
    (
        select min(d),
        from
            unnest(
                [last_enrolled_date, date_sub(next_assignment_date, interval 1 day)]
            ) as d
    ) as last_enrolled_date,
from sequenced
