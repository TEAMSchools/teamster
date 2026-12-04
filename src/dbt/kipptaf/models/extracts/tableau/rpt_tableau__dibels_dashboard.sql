with
    -- every stint overlapping an expected window, with the date that decides
    -- which stint owns the row: the test date, else the window's last day
    stint_candidates as (
        select
            s.academic_year,
            s.student_number,
            s.entrydate,
            s.exitdate,

            e.admin_season,
            e.round_number,
            e.expected_measure_standard,

            'Internal' as model_type,

            coalesce(a.client_date, e.end_date) as anchor_date,
        from {{ ref("int_extracts__student_enrollments_subjects") }} as s
        inner join
            {{ ref("int_google_sheets__dibels_pm_expectations") }} as e
            on s.academic_year = e.academic_year
            and s.region = e.region
            and s.grade_level = e.grade
            and (
                e.start_date between s.entrydate and s.exitdate
                or e.end_date between s.entrydate and s.exitdate
            )
            and e.pm_goal_include is null
        left join
            {{ ref("int_assessments__dibels_all_assessments") }} as a
            on e.academic_year = a.academic_year
            and e.admin_season = a.period
            and e.round_number = a.round_number
            and e.expected_measure_standard = a.measure_standard
            and s.student_number = a.student_number
            and a.model_type = 'Internal'
        where
            s.iready_subject = 'Reading'
            and s.is_self_contained is not true
            and not s.is_out_of_district
            and s.enroll_status in (0, 2, 3)

        union all

        select
            s.academic_year,
            s.student_number,
            s.entrydate,
            s.exitdate,

            e.admin_season,
            e.round_number,
            e.expected_measure_standard,

            'Aimline' as model_type,

            coalesce(a.client_date, e.end_date) as anchor_date,
        from {{ ref("int_extracts__student_enrollments_subjects") }} as s
        inner join
            {{ ref("int_assessments__dibels_benchmark_student_summary") }} as r
            on s.academic_year = r.academic_year
            and s.student_number = r.student_number
            and s.grade_level = r.assessment_grade_int
            and r.rn_pm_eligibility = 1
        inner join
            {{ ref("int_google_sheets__dibels__expected_assessments_by_levels") }} as e
            on s.academic_year = e.academic_year
            and s.region = e.region
            and s.grade_level = e.grade
            and r.matching_season = e.admin_season
            and r.overall_aimline_composite_level = e.measure_standard_level
            and (
                e.start_date between s.entrydate and s.exitdate
                or e.end_date between s.entrydate and s.exitdate
            )
            and e.assessment_include is null
            and e.pm_goal_include is null
        left join
            {{ ref("int_assessments__dibels_all_assessments") }} as a
            on e.academic_year = a.academic_year
            and e.admin_season = a.period
            and e.round_number = a.round_number
            and e.expected_measure_standard = a.measure_standard
            and s.student_number = a.student_number
            and a.model_type = 'Aimline'
        where
            s.iready_subject = 'Reading'
            and s.is_self_contained is not true
            and not s.is_out_of_district
            and s.enroll_status in (0, 2, 3)
    ),

    -- inclusive on exitdate: Focus stores the last enrolled day, PowerSchool
    -- the first day out; on a shared boundary day the later stint wins below
    stint_anchors as (
        select
            model_type,
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard,
            entrydate,

            if(
                entrydate <= anchor_date and exitdate >= anchor_date, entrydate, null
            ) as anchor_entrydate,
        from stint_candidates
    ),

    -- the latest stint holding the anchor date; when none does (left before the
    -- window closed, or tested outside their dates), the latest overlapping one
    picked_stints as (
        select
            model_type,
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard,

            coalesce(max(anchor_entrydate), max(entrydate)) as entrydate,
        from stint_anchors
        group by
            model_type,
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard
    )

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

    e.start_date as expected_start_date,
    e.end_date as expected_end_date,
    e.admin_season as expected_test,
    e.month_round as expected_month_round,
    e.grade as expected_grade_level_int,
    e.expected_measure_name_code,
    e.expected_measure_name,
    e.expected_measure_standard,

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

    g.assessment_grade_int as grade_level,
    g.assessment_grade as expected_grade_level,
    g.starting_words as average_starting_words,
    g.pm_round_days,
    g.pm_days,
    g.benchmark_goal,
    g.benchmark_goal_padded,
    g.required_growth_words,
    g.daily_growth_rate,
    g.round_growth_words_goal,
    g.cumulative_growth_words as goal,
    cast(null as float64) as aimline_season_student_goal,
    cast(null as float64) as aimline_season_student_goal_gap,
    a.measure_standard_score - g.benchmark_goal as benchmark_goal_gap,

    c.students_student_number as schedule_student_number,
    c.cc_teacherid as teacherid,
    c.teacher_lastfirst as teacher_name,
    c.standard_course_name as course_name,
    c.cc_course_number as course_number,
    c.cc_section_number as section_number,

    a.student_number as mclass_student_number,
    a.assessment_grade,
    a.period,
    a.client_date,
    a.start_date,
    a.end_date,
    a.measure_name,
    a.measure_name_code,
    a.measure_standard,
    a.measure_standard_score,
    a.measure_standard_level,
    a.measure_standard_level_int,
    a.measure_percentile,
    a.measure_semester_growth,
    a.measure_year_growth,

    r.boy_composite,
    r.moy_composite,
    r.eoy_composite,

    cast(null as string) as aggregated_measure_standard_level,
    cast(null as string) as foundation_measure_standard_level,

    rs.expected_row_count,
    rs.actual_row_count,
    rs.completed_test_round,
    rs.completed_test_round_int,
    rs.participation_group,
    rs.round_test_status,

    pm.met_measure_standard_goal,
    pm.met_admin_benchmark_goal,
    pm.met_admin_benchmark_goal_unpadded,
    pm.met_measure_name_code_goal,
    pm.met_pm_round_criteria,
    pm.met_pm_round_overall_criteria,
    -- int_assessments__dibels_pm_met_criteria holds scored rows only, so a
    -- student who was expected to test and did not has no row there and arrives
    -- null. Naming that state here keeps every PM row carrying a real label,
    -- which leaves null on these three columns meaning one thing only: a
    -- Benchmark row.
    coalesce(
        pm.measure_standard_goal_status, 'Not Tested'
    ) as measure_standard_goal_status,
    coalesce(
        pm.measure_name_code_goal_status, 'Not Tested'
    ) as measure_name_code_goal_status,
    coalesce(
        pm.admin_benchmark_goal_status, 'Not Tested'
    ) as admin_benchmark_goal_status,
    coalesce(
        max(pm.pm_round_status) over (
            partition by
                s.academic_year,
                s.region,
                s.student_number,
                e.admin_season,
                e.round_number
        ),
        'Not Tested'
    ) as pm_round_status,
    coalesce(
        pm.measure_name_code_benchmark_status, 'Not Tested'
    ) as measure_name_code_benchmark_status,
    coalesce(
        max(pm.round_benchmark_status) over (
            partition by
                s.academic_year,
                s.region,
                s.student_number,
                e.admin_season,
                e.round_number
        ),
        'Not Tested'
    ) as round_benchmark_status,
    cast(null as string) as measure_name_code_aimline_benchmark_status,
    cast(null as string) as measure_name_code_trajectory_status,
    cast(null as string) as round_trajectory_status,
    cast(null as string) as aimline_cohort_level,
    cast(null as int64) as missed_aimline_consecutive,
    cast(null as string) as aimline_category,

    cast(e.round_number as string) as expected_round_number,
    concat(
        e.admin_season, ': R', cast(e.round_number as string)
    ) as expected_round_label,

    if(
        e.round_number = max(
            if(
                e.start_date <= current_date('{{ var("local_timezone") }}'),
                e.round_number,
                null
            )
        ) over (partition by s.academic_year, s.region, e.grade),
        'Current',
        concat(e.admin_season, ': R', cast(e.round_number as string))
    ) as expected_round_selection,
    string_agg(
        case
            when pm.measure_standard_goal_status is null
            then '.'
            when pm.met_measure_standard_goal = 1
            then 'A'
            when pm.met_measure_standard_goal = 0
            then 'B'
            else '?'
        end,
        '-'
    ) over (
        partition by
            s.academic_year,
            s.region,
            s.student_number,
            e.expected_measure_standard,
            e.admin_season
        order by e.round_number
        rows between unbounded preceding and unbounded following
    ) as measure_standard_round_verdicts,

    right(c.standard_course_name, 1) as schedule_student_grade_level,

    if(a.measure_standard is null, 'Not Tested', 'Tested') as measure_test_status,

    if(c.students_student_number = s.student_number, 1, 0) as scheduled,

    cast(null as string) as aimline_trajectory_category,
    cast(null as string) as aimline_round_category,

from {{ ref("int_extracts__student_enrollments_subjects") }} as s
inner join
    {{ ref("int_google_sheets__dibels_pm_expectations") }} as e
    on s.academic_year = e.academic_year
    and s.region = e.region
    and s.grade_level = e.grade
    and (
        e.start_date between s.entrydate and s.exitdate
        or e.end_date between s.entrydate and s.exitdate
    )
    and e.pm_goal_include is null
inner join
    picked_stints as p
    on s.academic_year = p.academic_year
    and s.student_number = p.student_number
    and s.entrydate = p.entrydate
    and e.admin_season = p.admin_season
    and e.round_number = p.round_number
    and e.expected_measure_standard = p.expected_measure_standard
    and p.model_type = 'Internal'
inner join
    {{ ref("stg_google_sheets__dibels_pm_goals") }} as g
    on e.academic_year = g.academic_year
    and e.region = g.region
    and e.admin_season = g.admin_season
    and e.round_number = g.round_number
    and e.grade = g.assessment_grade_int
    and e.expected_measure_standard = g.measure_standard
    and g.pm_goal_include is null
inner join
    {{ ref("int_assessments__dibels_all_assessments") }} as r
    on s.academic_year = r.academic_year
    and s.student_number = r.student_number
    and s.grade_level = r.assessment_grade_int
    and e.admin_season = r.matching_season
    and r.measure_standard = 'Composite'
    and r.overall_probe_eligible = 'Yes'
left join
    {{ ref("int_students__course_enrollments") }} as c
    on s.academic_year = c.cc_academic_year
    and s.schoolid = c.cc_schoolid
    and s.student_number = c.students_student_number
    and s._dbt_source_project = c._dbt_source_project
    and c.core_subject = 'ELA'
    and c.rn_core_subject_year = 1
    and c.cc_section_number not like '%SC%'
-- this branch is the INTERNAL method's: it reads the internal expectation gate,
-- the frozen custom goals sheet and int_assessments__dibels_pm_met_criteria. Both joins
-- below now carry a row per data method, so without model_type each one matches
-- Internal AND Aimline -- measured at exactly 2 rows per group on every group,
-- compounding to 4x across the pair.
left join
    {{ ref("int_assessments__dibels_all_assessments") }} as a
    on e.academic_year = a.academic_year
    and e.admin_season = a.period
    and e.round_number = a.round_number
    and e.expected_measure_standard = a.measure_standard
    and s.student_number = a.student_number
    and a.model_type = 'Internal'
left join
    {{ ref("int_students__dibels_participation_roster") }} as rs
    on e.academic_year = rs.academic_year
    and e.grade = rs.grade_level
    and e.admin_season = rs.admin_season
    and e.round_number = rs.round_number
    and s.student_number = rs.student_number
    and rs.model_type = 'Internal'
left join
    {{ ref("int_assessments__dibels_pm_met_criteria") }} as pm
    on e.academic_year = pm.academic_year
    and e.grade = pm.assessment_grade_int
    and e.admin_season = pm.admin_season
    and e.round_number = pm.round_number
    and e.expected_measure_standard = pm.measure_standard
    and s.student_number = pm.student_number
where
    s.iready_subject = 'Reading'
    and s.is_self_contained is not true
    and not s.is_out_of_district
    and s.enroll_status in (0, 2, 3)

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

    e.start_date as expected_start_date,
    e.end_date as expected_end_date,
    e.admin_season as expected_test,
    e.month_round as expected_month_round,
    e.grade as expected_grade_level_int,
    e.expected_measure_name_code,
    e.expected_measure_name,
    e.expected_measure_standard,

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

    e.grade as grade_level,
    e.grade_level_text as expected_grade_level,

    cast(null as int64) as average_starting_words,
    cast(null as int64) as pm_round_days,
    cast(null as int64) as pm_days,

    e.benchmark_goal,

    cast(null as float64) as benchmark_goal_padded,
    cast(null as int64) as required_growth_words,
    cast(null as float64) as daily_growth_rate,
    cast(null as int64) as round_growth_words_goal,
    pm.aimline_value_by_date as goal,
    pm.aimline_season_student_goal,
    a.measure_standard_score
    - pm.aimline_season_student_goal as aimline_season_student_goal_gap,
    a.measure_standard_score - e.benchmark_goal as benchmark_goal_gap,

    c.students_student_number as schedule_student_number,
    c.cc_teacherid as teacherid,
    c.teacher_lastfirst as teacher_name,
    c.standard_course_name as course_name,
    c.cc_course_number as course_number,
    c.cc_section_number as section_number,

    a.student_number as mclass_student_number,
    a.assessment_grade,
    a.period,
    a.client_date,
    a.start_date,
    a.end_date,
    a.measure_name,
    a.measure_name_code,
    a.measure_standard,
    a.measure_standard_score,
    a.measure_standard_level,
    a.measure_standard_level_int,
    a.measure_percentile,
    a.measure_semester_growth,
    a.measure_year_growth,

    r.boy_composite,
    r.moy_composite,
    r.eoy_composite,

    cast(null as string) as aggregated_measure_standard_level,
    cast(null as string) as foundation_measure_standard_level,

    rs.expected_row_count,
    rs.actual_row_count,
    rs.completed_test_round,
    rs.completed_test_round_int,
    rs.participation_group,
    rs.round_test_status,

    pm.met_measure_standard_goal,
    pm.met_admin_benchmark_goal,
    cast(null as int64) as met_admin_benchmark_goal_unpadded,
    pm.met_measure_name_code_goal,
    pm.met_pm_round_criteria,
    pm.met_pm_round_overall_criteria,

    coalesce(
        pm.measure_standard_goal_status, 'Not Tested'
    ) as measure_standard_goal_status,
    coalesce(
        pm.measure_name_code_goal_status, 'Not Tested'
    ) as measure_name_code_goal_status,
    coalesce(
        pm.admin_benchmark_goal_status, 'Not Tested'
    ) as admin_benchmark_goal_status,
    coalesce(
        max(pm.pm_round_status) over (
            partition by
                s.academic_year,
                s.region,
                s.student_number,
                e.admin_season,
                e.round_number
        ),
        'Not Tested'
    ) as pm_round_status,
    coalesce(
        pm.measure_name_code_benchmark_status, 'Not Tested'
    ) as measure_name_code_benchmark_status,
    coalesce(
        max(pm.round_benchmark_status) over (
            partition by
                s.academic_year,
                s.region,
                s.student_number,
                e.admin_season,
                e.round_number
        ),
        'Not Tested'
    ) as round_benchmark_status,
    coalesce(
        pm.measure_name_code_aimline_benchmark_status, 'Not Tested'
    ) as measure_name_code_aimline_benchmark_status,
    coalesce(
        pm.measure_name_code_trajectory_status, 'Not Tested'
    ) as measure_name_code_trajectory_status,
    coalesce(
        max(pm.round_trajectory_status) over (
            partition by
                s.academic_year,
                s.region,
                s.student_number,
                e.admin_season,
                e.round_number
        ),
        'Not Tested'
    ) as round_trajectory_status,

    r.overall_aimline_composite_level as aimline_cohort_level,

    pm.missed_aimline_consecutive,

    coalesce(pm.aimline_category, 'Not Tested') as aimline_category,

    cast(e.round_number as string) as expected_round_number,
    concat(
        e.admin_season, ': R', cast(e.round_number as string)
    ) as expected_round_label,

    if(
        e.round_number = max(
            if(
                e.start_date <= current_date('{{ var("local_timezone") }}'),
                e.round_number,
                null
            )
        ) over (partition by s.academic_year, s.region, e.grade),
        'Current',
        concat(e.admin_season, ': R', cast(e.round_number as string))
    ) as expected_round_selection,
    string_agg(
        case
            when pm.measure_standard_goal_status is null
            then '.'
            when pm.met_measure_standard_goal = 1
            then 'A'
            when pm.met_measure_standard_goal = 0
            then 'B'
            else '?'
        end,
        '-'
    ) over (
        partition by
            s.academic_year,
            s.region,
            s.student_number,
            e.expected_measure_standard,
            e.admin_season
        order by e.round_number
        rows between unbounded preceding and unbounded following
    ) as measure_standard_round_verdicts,

    right(c.standard_course_name, 1) as schedule_student_grade_level,

    if(a.measure_standard is null, 'Not Tested', 'Tested') as measure_test_status,

    if(c.students_student_number = s.student_number, 1, 0) as scheduled,

    -- academics' four reporting buckets plus the untested row, deliberately
    -- ignoring round completeness: their legend has no Round Incomplete slice,
    -- so a row classifies on its own verdict. Read off the two flags rather
    -- than aimline_category, which applies T&L's benchmark-wins rule and would
    -- report a below-aimline row as meeting one.
    case
        when a.measure_standard is null
        then 'Not Tested'
        when pm.met_measure_standard_goal is null
        then 'No Aimline Data'
        when pm.met_measure_standard_goal = 0
        then 'Below Aimline'
        when pm.met_admin_benchmark_goal = 1
        then 'On Track to Benchmark'
        else 'On Aimline, Below Benchmark'
    end as aimline_trajectory_category,

    -- pm is null on the measures a student skipped, so the roster's
    -- round-grain status supplies those rows rather than a window broadcast.
    case
        when rs.round_test_status = 'Not Tested'
        then 'Not Tested'
        when rs.round_test_status = 'Round Incomplete'
        then 'Round Incomplete'
        else coalesce(pm.aimline_round_category, 'Not Tested')
    end as aimline_round_category,

from {{ ref("int_extracts__student_enrollments_subjects") }} as s
inner join
    {{ ref("int_assessments__dibels_benchmark_student_summary") }} as r
    on s.academic_year = r.academic_year
    and s.student_number = r.student_number
    and s.grade_level = r.assessment_grade_int
    and r.rn_pm_eligibility = 1
inner join
    {{ ref("int_google_sheets__dibels__expected_assessments_by_levels") }} as e
    on s.academic_year = e.academic_year
    and s.region = e.region
    and s.grade_level = e.grade
    and r.matching_season = e.admin_season
    and r.overall_aimline_composite_level = e.measure_standard_level
    and (
        e.start_date between s.entrydate and s.exitdate
        or e.end_date between s.entrydate and s.exitdate
    )
    and e.assessment_include is null
    and e.pm_goal_include is null
inner join
    picked_stints as p
    on s.academic_year = p.academic_year
    and s.student_number = p.student_number
    and s.entrydate = p.entrydate
    and e.admin_season = p.admin_season
    and e.round_number = p.round_number
    and e.expected_measure_standard = p.expected_measure_standard
    and p.model_type = 'Aimline'
left join
    {{ ref("int_students__course_enrollments") }} as c
    on s.academic_year = c.cc_academic_year
    and s.schoolid = c.cc_schoolid
    and s.student_number = c.students_student_number
    and s._dbt_source_project = c._dbt_source_project
    and c.core_subject = 'ELA'
    and c.rn_core_subject_year = 1
    and c.cc_section_number not like '%SC%'
left join
    {{ ref("int_assessments__dibels_all_assessments") }} as a
    on e.academic_year = a.academic_year
    and e.admin_season = a.period
    and e.round_number = a.round_number
    and e.expected_measure_standard = a.measure_standard
    and s.student_number = a.student_number
    and a.model_type = 'Aimline'
left join
    {{ ref("int_students__dibels_participation_roster") }} as rs
    on e.academic_year = rs.academic_year
    and e.grade = rs.grade_level
    and e.admin_season = rs.admin_season
    and e.round_number = rs.round_number
    and s.student_number = rs.student_number
    and rs.model_type = 'Aimline'
left join
    {{ ref("int_assessments__dibels_pm_met_criteria_aimline") }} as pm
    on e.academic_year = pm.academic_year
    and e.grade = pm.assessment_grade_int
    and e.admin_season = pm.admin_season
    and e.round_number = pm.round_number
    and e.expected_measure_standard = pm.measure_standard
    and s.student_number = pm.student_number
where
    s.iready_subject = 'Reading'
    and s.is_self_contained is not true
    and not s.is_out_of_district
    and s.enroll_status in (0, 2, 3)
