select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "academic_year",
                "student_number",
                "expected_test",
                "expected_round_number",
                "expected_measure_standard",
            ]
        )
    }} as dibels_aimline_progress_monitoring_key,

    {{
        student_enrollment_key(
            "student_number", "_dbt_source_project", "academic_year", "entrydate"
        )
    }} as student_enrollment_key,

    {{
        student_section_enrollment_key(
            "ela_section_cc_dcid", "_dbt_source_project", nullable=true
        )
    }} as ela_student_section_enrollment_key,

    academic_year,
    expected_test,
    expected_round_number,
    expected_measure_standard,
    expected_measure_name_code,
    expected_measure_name,
    expected_grade_level,
    expected_month_round,
    expected_round_label,
    expected_round_selection,
    benchmark_goal,
    is_scheduled,
    assessment_grade,
    measure_name,
    measure_name_code,
    measure_standard,
    boy_composite,
    moy_composite,
    eoy_composite,
    aimline_cohort_level,
    goal,
    aimline_season_student_goal,
    aimline_season_student_goal_gap,
    benchmark_goal_gap,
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
    participation_group,
    round_test_status,
    measure_test_status,

    expected_start_date as expected_start_date_key,
    expected_end_date as expected_end_date_key,
    client_date as test_date_key,
    measure_standard_score as scale_score,
    completed_test_round as is_completed_test_round,
    met_measure_standard_goal as has_met_measure_standard_goal,
    met_admin_benchmark_goal as has_met_admin_benchmark_goal,
    met_measure_name_code_goal as has_met_measure_name_code_goal,
    met_pm_round_criteria as has_met_pm_round_criteria,
    met_pm_round_overall_criteria as has_met_pm_round_overall_criteria,
from {{ ref("int_assessments__dibels_aimline_expected_tests") }}
