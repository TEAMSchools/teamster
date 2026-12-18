-- Focus's homeroom boolean is null on every schedule and user row, so the
-- homeroom course is identified by its title instead (#4868).
with
    -- trunk-ignore(sqlfluff/ST03): referenced via dbt_utils.deduplicate below
    homeroom_enrollments as (
        select
            sch.student_id,
            sch.academic_year,
            sch.schoolid,
            sch.course_period_id,
            sch.course_period_short_name,
            sch.is_dropped,
            sch.effective_end_date,

            usr.last_name || ', ' || usr.first_name as advisor_lastfirst,
        from {{ ref("int_focus__schedule") }} as sch
        left join {{ ref("int_focus__users") }} as usr on sch.teacher_id = usr.staff_id
        where sch.course_title like 'Homeroom%'
    ),

    deduplicate as (
        {{
            dbt_utils.deduplicate(
                relation="homeroom_enrollments",
                partition_by="student_id, academic_year, schoolid",
                order_by="is_dropped asc, effective_end_date desc, course_period_id desc",
            )
        }}
    )

select
    academic_year,
    schoolid,
    advisor_lastfirst,

    student_id as student_number,
    course_period_short_name as advisory_section_number,

    coalesce(course_period_short_name, advisor_lastfirst) as advisory_name,
from deduplicate
