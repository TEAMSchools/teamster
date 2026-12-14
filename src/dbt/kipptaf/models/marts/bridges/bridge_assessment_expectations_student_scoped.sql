with
    expectations as (
        select
            {{ student_key("u.student_number") }} as student_key,

            {{
                assessment_administration_key(
                    "u.admin_source",
                    "u.admin_module_code",
                    "u.admin_administered_date",
                    "u.admin_academic_year",
                    "u.admin_source_project",
                    "u.admin_period",
                    "u.admin_source_assessment_id",
                    "u.admin_test_type",
                )
            }} as assessment_administration_key,

            {{
                term_key(
                    "rt.type",
                    "rt.code",
                    "rt.name",
                    "rt.start_date",
                    "rt.region",
                    "rt.school_id",
                    "rt.grade_band",
                    nullable="rt.code",
                )
            }} as term_key,
        from {{ ref("int_assessments__expected_tests_union") }} as u
        left join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on u.admin_administered_date between rt.start_date and rt.end_date
            and u.powerschool_school_id = rt.school_id
            and u.region = rt.region
            and rt.type = 'RT'
        -- rows with a section live in the enrollment-scoped bridge
        -- no response_type_code in the key: every row here is a whole-test expectation
        where u.section_enrollment_id is null
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            ["student_key", "assessment_administration_key"]
        )
    }} as assessment_expectation_key,

    student_key,
    assessment_administration_key,
    term_key,
from expectations
