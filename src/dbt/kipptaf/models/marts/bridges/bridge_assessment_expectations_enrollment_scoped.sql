with
    expectations as (
        select
            assessment_goal_key,
            response_type_code,
            is_internal_expected,
            is_aimline_expected,
            aimline_cohort_level,

            {{
                student_section_enrollment_key(
                    "section_enrollment_id", "section_enrollment_source_project"
                )
            }} as student_section_enrollment_key,

            {{
                assessment_administration_key(
                    "admin_source",
                    "admin_module_code",
                    "admin_administered_date",
                    "admin_academic_year",
                    "admin_source_project",
                    "admin_period",
                    "admin_source_assessment_id",
                    "admin_test_type",
                )
            }} as assessment_administration_key,
        from {{ ref("int_assessments__expected_tests_union") }}
        -- rows with no section live in the student-scoped bridge
        where section_enrollment_id is not null
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "student_section_enrollment_key",
                "assessment_administration_key",
                "response_type_code",
            ]
        )
    }} as assessment_expectation_key,

    student_section_enrollment_key,
    assessment_administration_key,
    response_type_code,
    assessment_goal_key,
    is_internal_expected,
    is_aimline_expected as is_progress_goal_expected,
    aimline_cohort_level as progress_goal_cohort_level,
from expectations
