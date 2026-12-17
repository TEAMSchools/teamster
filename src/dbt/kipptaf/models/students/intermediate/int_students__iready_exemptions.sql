with
    exemptions as (
        select
            _dbt_source_project,
            students_student_number as student_number,
            cc_academic_year as academic_year,

            true as is_magoosh,
            false as is_sipps,

            case
                sections_section_number
                when 'mgmath'
                then 'Math'
                when 'mgela'
                then 'ELA'
            end as discipline,

        from {{ ref("int_students__course_enrollments") }}
        where
            -- LOG300 is the study hall course; mgmath and mgela are its Magoosh
            -- sections
            courses_course_number = 'LOG300'
            and rn_course_number_year = 1
            and not is_dropped_section
            and sections_section_number in ('mgmath', 'mgela')

        union all

        select
            _dbt_source_project,
            students_student_number as student_number,
            cc_academic_year as academic_year,

            false as is_magoosh,
            true as is_sipps,

            discipline,

        from {{ ref("int_students__course_enrollments") }}
        cross join unnest(['ELA', 'Math']) as discipline
        where
            -- SEM01099G1 is the SIPPS foundational reading intervention course; it
            -- exempts both subjects
            courses_course_number = 'SEM01099G1'
            and rn_course_number_year = 1
            and not is_dropped_section
    )

select
    _dbt_source_project,
    student_number,
    academic_year,
    discipline,

    logical_or(is_magoosh) as is_magoosh,
    logical_or(is_sipps) as is_sipps,
from exemptions
group by _dbt_source_project, student_number, academic_year, discipline
