select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "academic_year",
                "assessment_type",
                "aligned_test_code",
                "school_level",
                "business_unit_code",
                "comparison_entity",
                "comparison_demographic_group",
                "comparison_demographic_subgroup",
            ]
        )
    }} as assessment_comparison_key,

    {{ assessment_key("assessment_type", "aligned_test_code", "null", "null") }}
    as assessment_key,

    {{ region_key("business_unit_code") }} as region_key,

    academic_year,
    school_level,
    comparison_entity,
    comparison_demographic_group,
    comparison_demographic_subgroup,
    total_proficient_students,
    total_students,
    percent_proficient,
from {{ ref("int_assessments__state_test_comparisons") }}
