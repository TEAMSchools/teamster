with
    /* The scaffold's `academic_year` is `academic_year_clean` (+1 vs raw)
       which doesn't match the value hashed into
       `dim_assessment_administrations.assessment_administration_key`.
       Re-join to int_assessments__assessments_members to recover the raw
       `academic_year`. */
    expectations as (
        select
            sc.cc_dcid,
            sc.cc_source_project,
            sc.source,
            sc.assessment_id,
            sc.administered_at,
            sc._dbt_source_project,
            sc.canonical_assessment_id,

            a.module_code,
            a.academic_year,

            c.administered_date as canonical_administered_at,
        from {{ ref("int_assessments__scaffold") }} as sc
        inner join
            {{ ref("int_assessments__assessments_members") }} as a
            on sc.source = a.source
            and sc.assessment_id = a.assessment_id
        inner join
            {{ ref("int_assessments__assessments_canonical") }} as c
            on sc.source = c.source
            and sc.canonical_assessment_id = c.canonical_assessment_id
        -- ES Writing and other NULL-cc_dcid rows are excluded here because
        -- cc_dcid + _dbt_source_project form the student_section_enrollment_key
        -- and NULL cc_dcid would collide on the placeholder hash. Those rows
        -- live in bridge_assessment_expectations_student_scoped instead.
        where
            sc.is_internal_assessment
            and not sc.is_replacement
            and sc.cc_dcid is not null
            and sc.cc_source_project is not null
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

    -- the section the scores fact resolves for the same student and window
    dibels_expectations as (
        select
            w.student_number,
            w.academic_year,
            w._dbt_source_project,
            w.expected_test,
            w.grade_level,

            rs.cc_dcid,
            rs.cc_source_project,
        from dibels_windows as w
        inner join
            {{ ref("int_assessments__resolved_section_enrollments") }} as rs
            on w.student_number = rs.student_number
            and w.academic_year = rs.academic_year
            and w.expected_test = rs.administration_period
            and w._dbt_source_project = rs._dbt_source_project
            and rs.source_type = 'dibels'
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "cc_dcid",
                "cc_source_project",
                "source",
                "assessment_id",
                "administered_at",
            ]
        )
    }} as assessment_expectation_key,

    {{ dbt_utils.generate_surrogate_key(["cc_dcid", "cc_source_project"]) }}
    as student_section_enrollment_key,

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

    {{ student_section_enrollment_key("cc_dcid", "cc_source_project") }}
    as student_section_enrollment_key,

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

    grade_level,
from dibels_expectations
