with
    expectations as (
        select
            sc.student_number,
            sc.source,
            sc.assessment_id,
            sc.administered_at,
            sc.region,
            sc.powerschool_school_id,
            sc._dbt_source_project,
            sc.canonical_assessment_id,

            a.module_code,
            a.academic_year,

            c.administered_date as canonical_administered_at,

            rt.code as term_code,
            rt.type as term_type,
            rt.name as term_name,
            rt.start_date as term_start_date,
            rt.region as term_region,
            rt.school_id as term_school_id,
            rt.grade_band as term_grade_band,
        from {{ ref("int_assessments__scaffold") }} as sc
        inner join
            {{ ref("int_assessments__assessments_members") }} as a
            on sc.source = a.source
            and sc.assessment_id = a.assessment_id
        inner join
            {{ ref("int_assessments__assessments_canonical") }} as c
            on sc.source = c.source
            and sc.canonical_assessment_id = c.canonical_assessment_id
        left join
            {{ ref("stg_google_sheets__reporting__terms") }} as rt
            on sc.administered_at between rt.start_date and rt.end_date
            and sc.powerschool_school_id = rt.school_id
            and sc.region = rt.region
            and rt.type = 'RT'
        where sc.is_internal_assessment and (sc.is_replacement or sc.cc_dcid is null)
    ),

    -- grain projection, not dup-masking: the intermediate holds one row per
    -- expected measure, and grade_level is fixed per student and window
    dibels_windows as (
        select distinct
            student_number,
            academic_year,
            _dbt_source_project,
            expected_test,
            grade_level,
        from {{ ref("int_assessments__benchmark_expected_tests") }}
    ),

    -- windows the resolver finds no section for; the enrollment-scoped bridge
    -- holds the rest
    dibels_expectations as (
        select
            w.student_number,
            w.academic_year,
            w._dbt_source_project,
            w.expected_test,
            w.grade_level,
        from dibels_windows as w
        left join
            {{ ref("int_assessments__resolved_section_enrollments") }} as rs
            on w.student_number = rs.student_number
            and w.academic_year = rs.academic_year
            and w.expected_test = rs.administration_period
            and w._dbt_source_project = rs._dbt_source_project
            and rs.source_type = 'dibels'
        where rs.student_number is null
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            ["student_number", "source", "assessment_id", "administered_at"]
        )
    }} as assessment_expectation_key,

    {{ student_key("student_number") }} as student_key,

    {{
        assessment_administration_key(
            "source",
            "module_code",
            "cast(canonical_administered_at as date)",
            "academic_year",
            "_dbt_source_project",
            "null",
            "canonical_assessment_id",
            "null",
        )
    }} as assessment_administration_key,

    if(
        term_code is not null,
        {{
            dbt_utils.generate_surrogate_key(
                [
                    "term_type",
                    "term_code",
                    "term_name",
                    "term_start_date",
                    "term_region",
                    "term_school_id",
                    "term_grade_band",
                ]
            )
        }},
        cast(null as string)
    ) as term_key,

    cast(null as int64) as grade_level,
from expectations

union all

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "'dibels'",
                "student_number",
                "academic_year",
                "_dbt_source_project",
                "expected_test",
            ]
        )
    }} as assessment_expectation_key,

    {{ student_key("student_number") }} as student_key,

    {{
        assessment_administration_key(
            "'dibels'",
            "'Composite'",
            "null",
            "academic_year",
            "_dbt_source_project",
            "expected_test",
            "null",
            "null",
        )
    }} as assessment_administration_key,

    cast(null as string) as term_key,

    grade_level,
from dibels_expectations
