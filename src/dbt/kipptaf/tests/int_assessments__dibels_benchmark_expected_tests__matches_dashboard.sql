with
    -- the dashboard model is read once: a second reference does not plan
    dashboard_sittings as (
        select
            academic_year,
            student_number,
            expected_test,
            expected_measure_standard,

            cast(expected_round_number as int64) as expected_round_number,

            to_json_string(
                struct(
                    region,
                    schoolid,
                    school,
                    grade_level_int as grade_level,
                    expected_measure_name_code,
                    expected_measure_name,
                    expected_grade_level,
                    expected_month_round,
                    expected_start_date,
                    expected_end_date,
                    scheduled = 1 as is_scheduled,
                    assessment_grade,
                    client_date,
                    measure_name,
                    measure_name_code,
                    measure_standard,
                    measure_standard_score,
                    measure_standard_level,
                    measure_standard_level_int,
                    measure_percentile,
                    measure_semester_growth,
                    measure_year_growth,
                    boy_composite,
                    moy_composite,
                    eoy_composite,
                    aggregated_measure_standard_level,
                    foundation_measure_standard_level,
                    expected_row_count,
                    actual_row_count,
                    completed_test_round,
                    participation_group,
                    round_test_status,
                    measure_test_status
                )
            ) as compared,

            -- the dashboard model holds 2 rows where a student sat a measure at
            -- two grades; the intermediate must carry the enrolled-grade one
            row_number() over (
                partition by
                    academic_year,
                    student_number,
                    expected_test,
                    expected_round_number,
                    expected_measure_standard
                order by
                    if(assessment_grade = expected_grade_level, 1, 0) desc,
                    client_date desc
            ) as rn_sitting,
        from {{ ref("rpt_tableau__dibels_dashboard") }}
        where model_type = 'BM'
    ),

    sides as (
        select
            academic_year,
            student_number,
            expected_test,
            expected_measure_standard,

            'dashboard' as side,

            expected_round_number,
            compared,
        from dashboard_sittings
        where rn_sitting = 1

        union all

        select
            academic_year,
            student_number,
            expected_test,
            expected_measure_standard,

            'intermediate' as side,

            expected_round_number,

            to_json_string(
                struct(
                    region,
                    schoolid,
                    school,
                    grade_level,
                    expected_measure_name_code,
                    expected_measure_name,
                    expected_grade_level,
                    expected_month_round,
                    expected_start_date,
                    expected_end_date,
                    is_scheduled,
                    assessment_grade,
                    client_date,
                    measure_name,
                    measure_name_code,
                    measure_standard,
                    measure_standard_score,
                    measure_standard_level,
                    measure_standard_level_int,
                    measure_percentile,
                    measure_semester_growth,
                    measure_year_growth,
                    boy_composite,
                    moy_composite,
                    eoy_composite,
                    aggregated_measure_standard_level,
                    foundation_measure_standard_level,
                    expected_row_count,
                    actual_row_count,
                    completed_test_round,
                    participation_group,
                    round_test_status,
                    measure_test_status
                )
            ) as compared,
        from {{ ref("int_assessments__dibels_benchmark_expected_tests") }}
    ),

    value_sets as (
        select
            academic_year,
            student_number,
            expected_test,
            expected_round_number,
            expected_measure_standard,
            compared,

            countif(side = 'dashboard') > 0 as is_on_dashboard,
            countif(side = 'intermediate') > 0 as is_on_intermediate,
        from sides
        group by
            academic_year,
            student_number,
            expected_test,
            expected_round_number,
            expected_measure_standard,
            compared
    ),

    key_states as (
        select
            academic_year,
            student_number,
            expected_test,
            expected_round_number,
            expected_measure_standard,

            logical_or(is_on_dashboard) as is_on_dashboard,
            logical_or(is_on_intermediate) as is_on_intermediate,
            logical_or(is_on_dashboard and is_on_intermediate) as is_matched,
        from value_sets
        group by
            academic_year,
            student_number,
            expected_test,
            expected_round_number,
            expected_measure_standard
    ),

    violations as (
        select
            academic_year,
            expected_test,
            expected_measure_standard,

            case
                when not is_on_intermediate
                then 'dashboard_only'
                when not is_on_dashboard
                then 'intermediate_only'
                else 'value_differs'
            end as violation,
        from key_states
        where not is_matched
    )

select
    violation,
    academic_year,
    expected_test,
    expected_measure_standard,
    count(*) as n_keys,
from violations
group by violation, academic_year, expected_test, expected_measure_standard
