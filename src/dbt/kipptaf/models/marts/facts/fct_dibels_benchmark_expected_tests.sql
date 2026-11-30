with
    -- grain projection, not dup-masking: region columns repeat on every school row
    region_goals as (
        select distinct
            academic_year, region, business_unit_code, assessment_grade_int, `period`,
        from {{ ref("int_assessments__dibels_benchmark_goals") }}
        where business_unit_code is not null
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "e.academic_year",
                "e.student_number",
                "e.expected_test",
                "e.expected_round_number",
                "e.expected_measure_standard",
            ]
        )
    }} as dibels_benchmark_expected_test_key,

    {{
        student_enrollment_key(
            "e.student_number",
            "e._dbt_source_project",
            "e.academic_year",
            "e.entrydate",
        )
    }} as student_enrollment_key,

    {{
        student_section_enrollment_key(
            "e.ela_section_cc_dcid", "e._dbt_source_project", nullable=true
        )
    }} as ela_student_section_enrollment_key,

    if(
        sg.location_key is not null,
        {{
            dbt_utils.generate_surrogate_key(
                [
                    "sg.academic_year",
                    "sg.location_key",
                    "sg.assessment_grade_int",
                    "sg.period",
                ]
            )
        }},
        cast(null as string)
    ) as dibels_benchmark_school_goal_key,

    if(
        rg.region is not null,
        {{
            dbt_utils.generate_surrogate_key(
                [
                    "rg.academic_year",
                    "rg.business_unit_code",
                    "rg.assessment_grade_int",
                    "rg.period",
                ]
            )
        }},
        cast(null as string)
    ) as dibels_benchmark_region_goal_key,

    e.academic_year,
    e.expected_test,
    e.expected_round_number,
    e.expected_measure_standard,
    e.expected_measure_name_code,
    e.expected_measure_name,
    e.expected_grade_level,
    e.expected_month_round,
    e.expected_round_selection,
    e.is_scheduled,
    e.assessment_grade,
    e.measure_name,
    e.measure_name_code,
    e.measure_standard,
    e.measure_standard_level,
    e.measure_standard_level_int,
    e.measure_percentile,
    e.measure_semester_growth,
    e.measure_year_growth,
    e.boy_composite,
    e.moy_composite,
    e.eoy_composite,
    e.aggregated_measure_standard_level,
    e.foundation_measure_standard_level,
    e.expected_row_count,
    e.actual_row_count,
    e.participation_group,
    e.round_test_status,
    e.measure_test_status,

    e.expected_start_date as expected_start_date_key,
    e.expected_end_date as expected_end_date_key,
    e.client_date as test_date_key,
    e.measure_standard_score as scale_score,
    e.completed_test_round as is_completed_test_round,
from {{ ref("int_assessments__dibels_benchmark_expected_tests") }} as e
left join
    {{ ref("int_assessments__dibels_benchmark_goals") }} as sg
    on e.academic_year = sg.academic_year
    and e.region = sg.region
    and e.school = sg.school
    and e.grade_level = sg.assessment_grade_int
    and e.expected_test = sg.period
left join
    region_goals as rg
    on e.academic_year = rg.academic_year
    and e.region = rg.region
    and e.grade_level = rg.assessment_grade_int
    and e.expected_test = rg.period
