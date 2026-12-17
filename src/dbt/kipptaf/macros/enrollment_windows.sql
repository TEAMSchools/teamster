{#-
    A stint's enrolled window: its days clamped to its school's in-session year
    (int_students__school_year_rollup). The clamp is load-bearing: PowerSchool
    rolls NJ stints over on 1 July, so an unclamped window inflates NJ in July.
    Arguments are column expressions as strings. A stint whose school has no
    calendar for the year gets a null window and no enrolled day.
-#}
{% macro enrolled_window_start_date(entrydate, first_in_session_date) %}
    greatest({{ entrydate }}, {{ first_in_session_date }})
{% endmacro %}

{#- an open stint runs to the school's last in-session day; not capped at today -#}
{% macro enrolled_window_end_date(last_enrolled_date, last_in_session_date) %}
    least(
        coalesce({{ last_enrolled_date }}, {{ last_in_session_date }}),
        {{ last_in_session_date }}
    )
{% endmacro %}

{#- the window is not empty once capped at today -#}
{% macro has_enrolled_day(
    entrydate,
    last_enrolled_date,
    first_in_session_date,
    last_in_session_date
) %}
    {%- set start = enrolled_window_start_date(entrydate, first_in_session_date) -%}
    {%- set end = enrolled_window_end_date(last_enrolled_date, last_in_session_date) -%}
    coalesce(
        {{ start }} <= {{ end }}
        and {{ start }} <= current_date('{{ var("local_timezone") }}'),
        false
    )
{% endmacro %}
