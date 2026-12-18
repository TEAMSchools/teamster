select
    -- college goals need 3 more key inputs; every other scope keeps its key
    if(
        goal_scope = 'college',
        {{
            assessment_goal_key(
                "goal_scope",
                "academic_year",
                "region",
                "school_id",
                "state_assessment_code",
                "grade_level",
                "illuminate_subject_area",
                "module_type",
                "administration_period",
                "response_type_code",
                extra=["test_type", "category", "goal_metric"],
            )
        }},
        {{
            assessment_goal_key(
                "goal_scope",
                "academic_year",
                "region",
                "school_id",
                "state_assessment_code",
                "grade_level",
                "illuminate_subject_area",
                "module_type",
                "administration_period",
                "response_type_code",
            )
        }}
    ) as assessment_goal_key,

    location_key,

    academic_year,
    state_assessment_code,
    grade_level,
    grade_goal,
    school_goal,
    region_goal,
    organization_goal,
    grade_band_goal,
    assessment_band_goal,
    quarterly_assessment_goal,
    grade_goal_differentiated,
    school_goal_differentiated,
    region_goal_differentiated,
    school_students_needed_count,
    school_students_needed_count_iep,
    school_students_needed_count_mll,
    region_students_needed_count,
    region_students_needed_count_iep,
    region_students_needed_count_mll,
    response_type_code,
    starting_score_goal,
    round_growth_goal,
    cumulative_growth_goal,
    benchmark_goal,
    benchmark_goal_padded,
    category,
    goal_metric,

    illuminate_subject_area as academic_subject,

    if(goal_scope = 'college', test_type, null) as test_type,

    {{
        assessment_administration_key(
            "'dibels'",
            "'Composite'",
            "null",
            "academic_year",
            "code_location",
            "administration_period",
            "null",
            "test_type",
            nullable="code_location",
        )
    }} as assessment_administration_key,
from {{ ref("int_assessments__goals") }}
