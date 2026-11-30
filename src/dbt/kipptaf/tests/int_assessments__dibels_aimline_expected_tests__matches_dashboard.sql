with
    -- the dashboard model is read once: a second reference does not plan
    sides as (
        select
            academic_year,
            student_number,
            expected_test,
            expected_measure_standard,

            'dashboard' as side,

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
                    expected_round_label,
                    benchmark_goal,
                    scheduled = 1 as is_scheduled,
                    assessment_grade,
                    client_date,
                    measure_name,
                    measure_name_code,
                    measure_standard,
                    measure_standard_score,
                    boy_composite,
                    moy_composite,
                    eoy_composite,
                    aimline_cohort_level,
                    goal,
                    aimline_season_student_goal,
                    aimline_season_student_goal_gap,
                    benchmark_goal_gap,
                    met_measure_standard_goal,
                    met_admin_benchmark_goal,
                    met_measure_name_code_goal,
                    met_pm_round_criteria,
                    met_pm_round_overall_criteria,
                    missed_aimline_consecutive,
                    measure_standard_goal_status,
                    measure_name_code_goal_status,
                    admin_benchmark_goal_status,
                    pm_round_status,
                    measure_name_code_benchmark_status,
                    round_benchmark_status,
                    measure_name_code_aimline_benchmark_status,
                    measure_name_code_trajectory_status,
                    round_trajectory_status,
                    aimline_category,
                    aimline_trajectory_category,
                    aimline_round_category,
                    measure_standard_round_verdicts,
                    expected_row_count,
                    actual_row_count,
                    completed_test_round,
                    participation_group,
                    round_test_status,
                    measure_test_status
                )
            ) as compared,
        from {{ ref("rpt_tableau__dibels_dashboard") }}
        where model_type = 'Aimline'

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
                    expected_round_label,
                    benchmark_goal,
                    is_scheduled,
                    assessment_grade,
                    client_date,
                    measure_name,
                    measure_name_code,
                    measure_standard,
                    measure_standard_score,
                    boy_composite,
                    moy_composite,
                    eoy_composite,
                    aimline_cohort_level,
                    -- the dashboard model's union widens these two to float64
                    cast(goal as float64) as goal,
                    cast(
                        aimline_season_student_goal as float64
                    ) as aimline_season_student_goal,
                    aimline_season_student_goal_gap,
                    benchmark_goal_gap,
                    met_measure_standard_goal,
                    met_admin_benchmark_goal,
                    met_measure_name_code_goal,
                    met_pm_round_criteria,
                    met_pm_round_overall_criteria,
                    missed_aimline_consecutive,
                    measure_standard_goal_status,
                    measure_name_code_goal_status,
                    admin_benchmark_goal_status,
                    pm_round_status,
                    measure_name_code_benchmark_status,
                    round_benchmark_status,
                    measure_name_code_aimline_benchmark_status,
                    measure_name_code_trajectory_status,
                    round_trajectory_status,
                    aimline_category,
                    aimline_trajectory_category,
                    aimline_round_category,
                    measure_standard_round_verdicts,
                    expected_row_count,
                    actual_row_count,
                    completed_test_round,
                    participation_group,
                    round_test_status,
                    measure_test_status
                )
            ) as compared,
        from {{ ref("int_assessments__dibels_aimline_expected_tests") }}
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
            countif(is_on_dashboard) as n_dashboard_values,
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
                when n_dashboard_values > 1
                then 'dashboard_two_values'
                else 'value_differs'
            end as violation,
        from key_states
        -- the dashboard model may repeat a row, never hold two versions of one
        where not is_matched or n_dashboard_values > 1
    )

select
    violation,
    academic_year,
    expected_test,
    expected_measure_standard,
    count(*) as n_keys,
from violations
group by violation, academic_year, expected_test, expected_measure_standard
