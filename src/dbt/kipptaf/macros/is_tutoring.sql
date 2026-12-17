{#-
    Whether a stint's student is in Tutoring today. Pass the enter and exit dates
    of int_students__program_enrollments, left joined on studentid,
    academic_year and _dbt_source_project with specprog_name = 'Tutoring' and
    rn_student_program_year_desc = 1. Miami has no studentid, so it never
    matches and stays false.
-#}
{% macro is_tutoring(enter_date, exit_date) %}
    if(
        current_date('{{ var("local_timezone") }}')
        between {{ enter_date }} and {{ exit_date }},
        true,
        false
    )
{% endmacro %}
