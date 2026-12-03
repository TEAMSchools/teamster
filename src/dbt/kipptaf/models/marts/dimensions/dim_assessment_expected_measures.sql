with
    -- grain projection, not dup-masking: the intermediate holds one row per
    -- student, and the measure's code and name are fixed per measure
    expected_measures as (
        select distinct
            academic_year,
            _dbt_source_project,
            expected_test,
            grade_level,
            expected_measure_standard as measure,
            expected_measure_name_code as measure_code,
            expected_measure_name as measure_name,
        from {{ ref("int_assessments__benchmark_expected_tests") }}
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "'dibels'",
                "academic_year",
                "_dbt_source_project",
                "expected_test",
                "grade_level",
                "measure",
            ]
        )
    }} as assessment_expected_measure_key,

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
    measure,
    measure_code,
    measure_name,

    if(measure = 'Composite', 'overall', 'group') as response_type,
    if(measure = 'Composite', null, measure) as response_type_code,
from expected_measures
