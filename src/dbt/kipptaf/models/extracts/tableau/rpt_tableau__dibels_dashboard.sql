select
    s._dbt_source_relation,
    s.academic_year,
    s.academic_year_display,
    s.district,
    s.state,
    s.region,
    s.school_level,
    s.schoolid,
    s.school,
    s.studentid,
    s.student_number,
    s.student_name,
    s.grade_level as grade_level_int,
    s.is_out_of_district,
    s.gender,
    s.ethnicity,
    s.is_homeless,
    s.iep_status,
    s.is_504,
    s.lep_status,
    s.lunch_status,
    s.gifted_and_talented,
    s.enroll_status,
    s.advisory,
    s.cohort,
    s.hos,
    s.nj_student_tier,
    s.is_tutoring as tutoring_nj,
    s.is_sipps,
    s.mtss_enrollment,

    'Benchmark' as assessment_type,
    'BM' as model_type,

    t.expected_start_date,
    t.expected_end_date,
    t.expected_test,
    t.expected_month_round,
    t.grade_level as expected_grade_level_int,
    t.expected_measure_name_code,
    t.expected_measure_name,
    t.expected_measure_standard,

    g.benchmark_goal_season as admin_goal_season,
    g.grade_goal as admin_goal,
    g.grade_range_goal as admin_goal_grade_range,
    g.n_admin_season_school_gl_all,
    g.n_admin_season_school_gl_at_above,
    g.n_admin_season_school_gl_bl_wb,
    g.n_admin_season_school_gl_at_above_expected,
    g.n_admin_season_school_gl_at_above_gap,
    g.n_admin_season_region_gl_all,
    g.n_admin_season_region_gl_at_above,
    g.n_admin_season_region_gl_bl_wb,
    g.n_admin_season_region_gl_at_above_expected,
    g.n_admin_season_region_gl_at_above_gap,

    t.grade_level,
    t.expected_grade_level,

    cast(null as int64) as average_starting_words,
    cast(null as int64) as pm_round_days,
    cast(null as int64) as pm_days,
    cast(null as float64) as benchmark_goal,
    cast(null as float64) as benchmark_goal_padded,
    cast(null as int64) as required_growth_words,
    cast(null as float64) as daily_growth_rate,
    cast(null as int64) as round_growth_words_goal,
    cast(null as float64) as goal,
    cast(null as float64) as aimline_season_student_goal,
    cast(null as float64) as aimline_season_student_goal_gap,
    cast(null as float64) as benchmark_goal_gap,

    c.students_student_number as schedule_student_number,
    c.cc_teacherid as teacherid,
    c.teacher_lastfirst as teacher_name,
    c.standard_course_name as course_name,
    c.cc_course_number as course_number,
    c.cc_section_number as section_number,

    if(t.measure_standard is not null, t.student_number, null) as mclass_student_number,
    t.assessment_grade,
    if(t.measure_standard is not null, t.expected_test, null) as `period`,
    t.client_date,
    t.assessment_start_date as start_date,
    t.assessment_end_date as end_date,
    t.measure_name,
    t.measure_name_code,
    t.measure_standard,
    t.measure_standard_score,
    t.measure_standard_level,
    t.measure_standard_level_int,
    t.measure_percentile,
    t.measure_semester_growth,
    t.measure_year_growth,
    t.boy_composite,
    t.moy_composite,
    t.eoy_composite,
    t.aggregated_measure_standard_level,
    t.foundation_measure_standard_level,

    t.expected_row_count,
    t.actual_row_count,
    t.completed_test_round,
    t.completed_test_round_int,
    t.participation_group,
    t.round_test_status,

    cast(null as int64) as met_measure_standard_goal,
    cast(null as int64) as met_admin_benchmark_goal,
    cast(null as int64) as met_admin_benchmark_goal_unpadded,
    cast(null as int64) as met_measure_name_code_goal,
    cast(null as int64) as met_pm_round_criteria,
    cast(null as int64) as met_pm_round_overall_criteria,
    cast(null as string) as measure_standard_goal_status,
    cast(null as string) as measure_name_code_goal_status,
    cast(null as string) as admin_benchmark_goal_status,
    cast(null as string) as pm_round_status,
    cast(null as string) as measure_name_code_benchmark_status,
    cast(null as string) as round_benchmark_status,
    cast(null as string) as measure_name_code_aimline_benchmark_status,
    cast(null as string) as measure_name_code_trajectory_status,
    cast(null as string) as round_trajectory_status,
    cast(null as string) as aimline_cohort_level,
    cast(null as int64) as missed_aimline_consecutive,
    cast(null as string) as aimline_category,

    cast(t.expected_round_number as string) as expected_round_number,
    cast(null as string) as expected_round_label,

    t.expected_round_selection,
    cast(null as string) as measure_standard_round_verdicts,

    right(c.standard_course_name, 1) as schedule_student_grade_level,

    t.measure_test_status,

    if(t.is_scheduled, 1, 0) as scheduled,

    cast(null as string) as aimline_trajectory_category,
    cast(null as string) as aimline_round_category,

from {{ ref("int_assessments__benchmark_expected_tests") }} as t
inner join
    {{ ref("int_extracts__student_enrollments_subjects") }} as s
    on t.academic_year = s.academic_year
    and t.student_number = s.student_number
    and t.entrydate = s.entrydate
    and t._dbt_source_project = s._dbt_source_project
    and s.iready_subject = 'Reading'
left join
    {{ ref("stg_google_sheets__dibels_bm_goals") }} as g
    on t.academic_year = g.academic_year
    and t.region = g.region
    and t.grade_level = g.assessment_grade_int
    and t.expected_test = g.period
    and t.school = g.school
-- the section the scores fact and the expectation bridges use, so a student
-- reads under one teacher everywhere
left join
    {{ ref("int_assessments__resolved_section_enrollments") }} as rs
    on t.student_number = rs.student_number
    and t.academic_year = rs.academic_year
    and t.expected_test = rs.administration_period
    and t._dbt_source_project = rs._dbt_source_project
    and t.score_source = rs.source_type
left join
    {{ ref("int_students__course_enrollments") }} as c
    on rs.section_enrollment_id = c.cc_dcid
    and rs.section_enrollment_source_project = c._dbt_source_project
where t.score_source = 'dibels'

union all

select
    s._dbt_source_relation,
    s.academic_year,
    s.academic_year_display,
    s.district,
    s.state,
    s.region,
    s.school_level,
    s.schoolid,
    s.school,
    s.studentid,
    s.student_number,
    s.student_name,
    s.grade_level as grade_level_int,
    s.is_out_of_district,
    s.gender,
    s.ethnicity,
    s.is_homeless,
    s.iep_status,
    s.is_504,
    s.lep_status,
    s.lunch_status,
    s.gifted_and_talented,
    s.enroll_status,
    s.advisory,
    s.cohort,
    s.hos,
    s.nj_student_tier,
    s.is_tutoring as tutoring_nj,
    s.is_sipps,
    s.mtss_enrollment,

    'PM' as assessment_type,
    'Internal' as model_type,

    t.expected_start_date,
    t.expected_end_date,
    t.expected_test,
    t.expected_month_round,
    t.expected_grade_level_int,
    t.expected_measure_name_code,
    t.expected_measure_name,
    t.expected_measure_standard,

    cast(null as string) as admin_goal_season,
    cast(null as float64) as admin_goal,
    cast(null as float64) as admin_goal_grade_range,
    cast(null as int64) as n_admin_season_school_gl_all,
    cast(null as int64) as n_admin_season_school_gl_at_above,
    cast(null as int64) as n_admin_season_school_gl_bl_wb,
    cast(null as int64) as n_admin_season_school_gl_at_above_expected,
    cast(null as float64) as n_admin_season_school_gl_at_above_gap,
    cast(null as int64) as n_admin_season_region_gl_all,
    cast(null as int64) as n_admin_season_region_gl_at_above,
    cast(null as int64) as n_admin_season_region_gl_bl_wb,
    cast(null as int64) as n_admin_season_region_gl_at_above_expected,
    cast(null as float64) as n_admin_season_region_gl_at_above_gap,

    t.expected_grade_level_int as grade_level,
    t.expected_grade_level,
    t.average_starting_words,
    t.pm_round_days,
    t.pm_days,
    t.benchmark_goal,
    t.benchmark_goal_padded,
    t.required_growth_words,
    t.daily_growth_rate,
    t.round_growth_words_goal,
    t.goal,

    cast(null as float64) as aimline_season_student_goal,
    cast(null as float64) as aimline_season_student_goal_gap,

    t.benchmark_goal_gap,

    c.students_student_number as schedule_student_number,
    c.cc_teacherid as teacherid,
    c.teacher_lastfirst as teacher_name,
    c.standard_course_name as course_name,
    c.cc_course_number as course_number,
    c.cc_section_number as section_number,

    if(t.measure_standard is not null, t.student_number, null) as mclass_student_number,
    t.assessment_grade,
    if(t.measure_standard is not null, t.expected_test, null) as `period`,
    t.client_date,
    t.assessment_start_date as start_date,
    t.assessment_end_date as end_date,
    t.measure_name,
    t.measure_name_code,
    t.measure_standard,
    t.measure_standard_score,
    t.measure_standard_level,
    t.measure_standard_level_int,
    t.measure_percentile,
    t.measure_semester_growth,
    t.measure_year_growth,
    t.boy_composite,
    t.moy_composite,
    t.eoy_composite,

    cast(null as string) as aggregated_measure_standard_level,
    cast(null as string) as foundation_measure_standard_level,

    t.expected_row_count,
    t.actual_row_count,
    t.completed_test_round,
    t.completed_test_round_int,
    t.participation_group,
    t.round_test_status,
    t.met_measure_standard_goal,
    t.met_admin_benchmark_goal,
    t.met_admin_benchmark_goal_unpadded,
    t.met_measure_name_code_goal,
    t.met_pm_round_criteria,
    t.met_pm_round_overall_criteria,
    t.measure_standard_goal_status,
    t.measure_name_code_goal_status,
    t.admin_benchmark_goal_status,
    t.pm_round_status,
    t.measure_name_code_benchmark_status,
    t.round_benchmark_status,

    cast(null as string) as measure_name_code_aimline_benchmark_status,
    cast(null as string) as measure_name_code_trajectory_status,
    cast(null as string) as round_trajectory_status,
    cast(null as string) as aimline_cohort_level,
    cast(null as int64) as missed_aimline_consecutive,
    cast(null as string) as aimline_category,
    cast(t.expected_round_number as string) as expected_round_number,

    t.expected_round_label,
    t.expected_round_selection,
    t.measure_standard_round_verdicts,

    right(c.standard_course_name, 1) as schedule_student_grade_level,

    t.measure_test_status,

    if(t.is_scheduled, 1, 0) as scheduled,

    cast(null as string) as aimline_trajectory_category,
    cast(null as string) as aimline_round_category,

from {{ ref("int_assessments__dibels_internal_expected_tests") }} as t
inner join
    {{ ref("int_extracts__student_enrollments_subjects") }} as s
    on t.academic_year = s.academic_year
    and t.student_number = s.student_number
    and t.entrydate = s.entrydate
    and t._dbt_source_project = s._dbt_source_project
    and s.iready_subject = 'Reading'
left join
    {{ ref("int_students__course_enrollments") }} as c
    on t.ela_section_cc_dcid = c.cc_dcid
    and t._dbt_source_project = c._dbt_source_project

union all

select
    s._dbt_source_relation,
    s.academic_year,
    s.academic_year_display,
    s.district,
    s.state,
    s.region,
    s.school_level,
    s.schoolid,
    s.school,
    s.studentid,
    s.student_number,
    s.student_name,
    s.grade_level as grade_level_int,
    s.is_out_of_district,
    s.gender,
    s.ethnicity,
    s.is_homeless,
    s.iep_status,
    s.is_504,
    s.lep_status,
    s.lunch_status,
    s.gifted_and_talented,
    s.enroll_status,
    s.advisory,
    s.cohort,
    s.hos,
    s.nj_student_tier,
    s.is_tutoring as tutoring_nj,
    s.is_sipps,
    s.mtss_enrollment,

    'PM' as assessment_type,
    'Aimline' as model_type,

    t.expected_start_date,
    t.expected_end_date,
    t.expected_test,
    t.expected_month_round,
    t.expected_grade_level_int,
    t.expected_measure_name_code,
    t.expected_measure_name,
    t.expected_measure_standard,

    cast(null as string) as admin_goal_season,
    cast(null as float64) as admin_goal,
    cast(null as float64) as admin_goal_grade_range,
    cast(null as int64) as n_admin_season_school_gl_all,
    cast(null as int64) as n_admin_season_school_gl_at_above,
    cast(null as int64) as n_admin_season_school_gl_bl_wb,
    cast(null as int64) as n_admin_season_school_gl_at_above_expected,
    cast(null as float64) as n_admin_season_school_gl_at_above_gap,
    cast(null as int64) as n_admin_season_region_gl_all,
    cast(null as int64) as n_admin_season_region_gl_at_above,
    cast(null as int64) as n_admin_season_region_gl_bl_wb,
    cast(null as int64) as n_admin_season_region_gl_at_above_expected,
    cast(null as float64) as n_admin_season_region_gl_at_above_gap,

    t.expected_grade_level_int as grade_level,
    t.expected_grade_level,

    cast(null as int64) as average_starting_words,
    cast(null as int64) as pm_round_days,
    cast(null as int64) as pm_days,

    t.benchmark_goal,

    cast(null as float64) as benchmark_goal_padded,
    cast(null as int64) as required_growth_words,
    cast(null as float64) as daily_growth_rate,
    cast(null as int64) as round_growth_words_goal,

    t.goal,
    t.aimline_season_student_goal,
    t.aimline_season_student_goal_gap,
    t.benchmark_goal_gap,

    c.students_student_number as schedule_student_number,
    c.cc_teacherid as teacherid,
    c.teacher_lastfirst as teacher_name,
    c.standard_course_name as course_name,
    c.cc_course_number as course_number,
    c.cc_section_number as section_number,

    if(t.measure_standard is not null, t.student_number, null) as mclass_student_number,
    t.assessment_grade,
    if(t.measure_standard is not null, t.expected_test, null) as `period`,
    t.client_date,
    t.assessment_start_date as start_date,
    t.assessment_end_date as end_date,
    t.measure_name,
    t.measure_name_code,
    t.measure_standard,
    t.measure_standard_score,
    t.measure_standard_level,
    t.measure_standard_level_int,
    t.measure_percentile,
    t.measure_semester_growth,
    t.measure_year_growth,
    t.boy_composite,
    t.moy_composite,
    t.eoy_composite,

    cast(null as string) as aggregated_measure_standard_level,
    cast(null as string) as foundation_measure_standard_level,

    t.expected_row_count,
    t.actual_row_count,
    t.completed_test_round,
    t.completed_test_round_int,
    t.participation_group,
    t.round_test_status,
    t.met_measure_standard_goal,
    t.met_admin_benchmark_goal,

    cast(null as int64) as met_admin_benchmark_goal_unpadded,

    t.met_measure_name_code_goal,
    t.met_pm_round_criteria,
    t.met_pm_round_overall_criteria,
    t.measure_standard_goal_status,
    t.measure_name_code_goal_status,
    t.admin_benchmark_goal_status,
    t.pm_round_status,
    t.measure_name_code_benchmark_status,
    t.round_benchmark_status,
    t.measure_name_code_aimline_benchmark_status,
    t.measure_name_code_trajectory_status,
    t.round_trajectory_status,
    t.aimline_cohort_level,
    t.missed_aimline_consecutive,
    t.aimline_category,

    cast(t.expected_round_number as string) as expected_round_number,

    t.expected_round_label,
    t.expected_round_selection,
    t.measure_standard_round_verdicts,

    right(c.standard_course_name, 1) as schedule_student_grade_level,

    t.measure_test_status,

    if(t.is_scheduled, 1, 0) as scheduled,

    t.aimline_trajectory_category,
    t.aimline_round_category,

from {{ ref("int_assessments__dibels_aimline_expected_tests") }} as t
inner join
    {{ ref("int_extracts__student_enrollments_subjects") }} as s
    on t.academic_year = s.academic_year
    and t.student_number = s.student_number
    and t.entrydate = s.entrydate
    and t._dbt_source_project = s._dbt_source_project
    and s.iready_subject = 'Reading'
left join
    {{ ref("int_students__course_enrollments") }} as c
    on t.ela_section_cc_dcid = c.cc_dcid
    and t._dbt_source_project = c._dbt_source_project
