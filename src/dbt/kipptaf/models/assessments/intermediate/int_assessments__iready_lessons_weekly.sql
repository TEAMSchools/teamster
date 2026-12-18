with
    stint_weeks as (
        select
            enr._dbt_source_project,
            enr.student_number,
            enr.academic_year,
            enr.entrydate,

            cw.week_start_monday,
            cw.week_end_sunday,

            row_number() over (
                partition by
                    enr.student_number, enr._dbt_source_project, cw.week_start_monday
                order by enr.last_enrolled_date desc, enr.entrydate desc
            ) as rn_student_week,
        from {{ ref("int_students__enrollment_stints") }} as enr
        inner join
            {{ ref("int_students__calendar_week") }} as cw
            on enr.schoolid = cw.schoolid
            and enr.academic_year = cw.academic_year
            and enr._dbt_source_project = cw._dbt_source_project
            and enr.entrydate <= cw.school_week_end_date
            and enr.last_enrolled_date >= cw.school_week_start_date
            and cw.week_start_monday <= current_date('{{ var("local_timezone") }}')
        where
            -- Kindergarten through grade 8, the grades lessons are reported for.
            enr.grade_level between 0 and 8
            -- First academic year the i-Ready weekly summary holds rows for.
            and enr.academic_year >= 2024
    ),

    student_weeks as (
        select
            stw._dbt_source_project,
            stw.student_number,
            stw.academic_year,
            stw.entrydate,
            stw.week_start_monday,
            stw.week_end_sunday,

            subj.iready_subject,
            subj.discipline,
        from stint_weeks as stw
        cross join
            unnest(
                [
                    struct('Math' as iready_subject, 'Math' as discipline),
                    struct('Reading' as iready_subject, 'ELA' as discipline)
                ]
            ) as subj
        where stw.rn_student_week = 1
    )

select
    sw._dbt_source_project,
    sw.student_number,
    sw.academic_year,
    sw.entrydate,
    sw.week_start_monday,
    sw.week_end_sunday,
    sw.discipline,

    pi.all_lessons_passed as n_lessons_passed,
    pi.all_lessons_completed as n_lessons_completed,
    pi.percent_all_lessons_passed as percent_lessons_passed,
    pi.total_lesson_time_on_task_min as time_on_task_minutes,

    cast(pi.all_lessons_passed >= 1 as int64) as is_passed_1_lesson,
    cast(pi.all_lessons_passed >= 2 as int64) as is_passed_2_lessons,
    cast(pi.all_lessons_passed >= 4 as int64) as is_passed_4_lessons,
from student_weeks as sw
left join
    {{ ref("stg_iready__personalized_instruction_summary") }} as pi
    on sw.student_number = pi.student_id
    and sw.academic_year = pi.academic_year_int
    and sw.iready_subject = pi.subject
    and sw.week_start_monday = pi.date_range_start
    and pi.date_range = 'Weekly'
