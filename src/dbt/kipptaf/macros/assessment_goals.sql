{#-
    Join key from an expectation to its assessment goal row: hashes the family
    and only the columns that family's goals are set on. Arguments are column
    expressions as strings; pass only the ones the family uses. Null when any
    of those is null, so a null never matches, as with =. module_type is the
    exception: internal goals match a null module type on purpose.
-#}
{% macro assessment_goal_lookup_key(
    family,
    academic_year,
    school_id=none,
    grade_level=none,
    subject_area=none,
    module_type=none,
    administration_period=none,
    state_assessment_code=none,
    region=none,
    response_type_code=none
) %}
    {%- set required = {
        "internal": [academic_year, school_id, grade_level, subject_area],
        "dibels": [
            academic_year,
            school_id,
            grade_level,
            administration_period,
        ],
        "state": [academic_year, school_id, state_assessment_code],
        "dibels_pm": [
            academic_year,
            region,
            grade_level,
            administration_period,
            response_type_code,
        ],
    }[family] -%}
    {%- set null_safe = [module_type] if family == "internal" else [] -%}
    {%- set hash = dbt_utils.generate_surrogate_key(
        ["'" ~ family ~ "'"] + required + null_safe
    ) -%}
    {{
        return(
            "if(" ~ required
            | join(" is null or ") ~ " is null, cast(null as string), " ~ hash ~ ")"
        )
    }}
{% endmacro %}
