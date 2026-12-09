{#- T&L's quarterly assessment goal applies to QA and CRQ modules in every
grade, and to MQQ modules in grades K-2 (0 is kindergarten). -#}
{% macro is_quarterly_assessment_goal_module(module_type, grade_level) %}
    (
        {{ module_type }} in ('QA', 'CRQ')
        or ({{ module_type }} = 'MQQ' and {{ grade_level }} between 0 and 2)
    )
{% endmacro %}
