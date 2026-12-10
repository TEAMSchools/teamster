with
    powerschool_conformed as (
        select
            asg._dbt_source_project,
            asg.assignmentsectionid,
            asg.sectionsdcid,
            asg.students_dcid,
            asg.student_number,
            asg.academic_year,
            asg.duedate,
            asg.assignment_name,
            asg.category_name,
            asg.category_code,
            asg.points_earned,
            asg.numeric_grade_earned,
            asg.totalpointvalue,
            asg.assign_final_score_percent,
            asg.is_missing,
            asg.is_late,
            asg.is_exempt,
            asg.is_expected,
            asg.iscountedinfinalgrade,

            -- PowerSchool dates assignments rather than storing them by term,
            -- so there is no marking period on a score. Carried as null so the
            -- Focus branch can supply one for int_students__category_grades.
            cast(null as int64) as marking_period_id,

        from {{ ref("int_powerschool__gradebook_assignments_scores") }} as asg
    ),

    focus_conformed as (
        select
            gg._dbt_source_project,

            -- PowerSchool's assignmentsectionid is one row per assignment per
            -- section. Focus's exact analog is the assignment-to-course-period
            -- join row, whose id carries that same grain; the focus package
            -- already resolves it onto gg. Keeping the column name means
            -- fct_grades_assignments' surrogate key expression is untouched,
            -- so no NJ hash moves.
            gg.assignment_course_period_id as assignmentsectionid,

            gg.course_period_id as sectionsdcid,

            -- Focus's internal student row id, the students_dcid analog. Feeds
            -- grades_assignment_key only. The enrollment join in the fact uses
            -- student_number, which both branches carry.
            gg.student_id as students_dcid,

            st.student_number,

            gg.academic_year,
            gg.marking_period_id,

            -- Focus stores day boundaries in local time as UTC: a due date
            -- lands at 03:59:59Z, which is 23:59:59 the PREVIOUS day in
            -- America/New_York. A bare date() shifts every due date forward one
            -- day, misfiling scores across quarter boundaries and against the
            -- enrollment window. The focus package cannot do this cast — its
            -- local_timezone var is UTC.
            date(gg.due_date, '{{ var("local_timezone") }}') as duedate,

            gg.assignment_title as assignment_name,
            gg.assignment_type_title as category_name,

            -- Focus's category titles share PowerSchool's storecode_type
            -- domain. An unmapped title falls through to itself, so a new Focus
            -- category surfaces in the fact rather than vanishing from it.
            case
                gg.assignment_type_title
                when 'Formative'
                then 'F'
                when 'Homework'
                then 'H'
                when 'Work Habits'
                then 'W'
                when 'Summative'
                then 'S'
                else gg.assignment_type_title
            end as category_code,

            -- points = -1 is Focus's not-yet-graded / excused sentinel, not a
            -- score. Left numeric it computes a score percent of -10 and
            -- poisons every category average that contains it.
            if(gg.points >= 0, cast(gg.points as float64), null) as points_earned,

            cast(gg.assignment_points as float64) as totalpointvalue,

            if(
                gg.points >= 0,
                round(
                    safe_divide(
                        cast(gg.points as float64),
                        cast(gg.assignment_points as float64)
                    )
                    * 100,
                    2
                ),
                null
            ) as assign_final_score_percent,

            -- Focus scores are points-based; there is no PERCENT / GRADESCALE
            -- score type carrying a numeric grade distinct from the points.
            cast(null as float64) as numeric_grade_earned,

            -- Focus records no missing flag on a gradebook score.
            cast(null as int64) as is_missing,

            if(gg.late, 1, 0) as is_late,
            if(gg.exclude_from_average, 1, 0) as is_exempt,
            if(gg.assignment_exclude_from_average, 0, 1) as iscountedinfinalgrade,

            (
                not (gg.exclude_from_average or gg.assignment_exclude_from_average)
            ) as is_expected,

        from {{ ref("int_focus__gradebook_grades") }} as gg
        inner join
            {{ ref("int_focus__students") }} as st on gg.student_id = st.student_id
        -- gg.academic_year is null wherever gg.marking_period_id is null (see
        -- int_focus__gradebook_grades). The prior inner join to
        -- stg_focus__marking_periods dropped those rows as a side effect; this
        -- filter preserves that exclusion explicitly now that academic_year
        -- comes from gg directly.
        where gg.academic_year is not null and gg.standard_id is null
    )

select
    _dbt_source_project,
    assignmentsectionid,
    sectionsdcid,
    students_dcid,
    student_number,
    academic_year,
    duedate,
    assignment_name,
    category_name,
    category_code,
    points_earned,
    numeric_grade_earned,
    totalpointvalue,
    assign_final_score_percent,
    is_missing,
    is_late,
    is_exempt,
    is_expected,
    iscountedinfinalgrade,
    marking_period_id,
from powerschool_conformed

union all

select
    _dbt_source_project,
    assignmentsectionid,
    sectionsdcid,
    students_dcid,
    student_number,
    academic_year,
    duedate,
    assignment_name,
    category_name,
    category_code,
    points_earned,
    numeric_grade_earned,
    totalpointvalue,
    assign_final_score_percent,
    is_missing,
    is_late,
    is_exempt,
    is_expected,
    iscountedinfinalgrade,
    marking_period_id,
from focus_conformed
