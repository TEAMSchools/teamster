select
    discipline,
    n_lessons_passed,
    n_lessons_completed,
    percent_lessons_passed,
    time_on_task_minutes,
    is_passed_1_lesson,
    is_passed_2_lessons,
    is_passed_4_lessons,

    week_start_monday as week_start_date_key,

    {{
        dbt_utils.generate_surrogate_key(
            [
                "student_number",
                "_dbt_source_project",
                "discipline",
                "week_start_monday",
            ]
        )
    }} as iready_lessons_weekly_key,

    {{
        student_enrollment_key(
            "student_number", "_dbt_source_project", "academic_year", "entrydate"
        )
    }} as student_enrollment_key,
from {{ ref("int_assessments__iready_lessons_weekly") }}
