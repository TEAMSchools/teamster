with
    -- the aimline method gate: each round's best probe per measure, on a
    -- measure the by-levels sheet lists for the student's composite level
    aimline_probes as (
        select a.*,
        from {{ ref("int_assessments__dibels_all_assessments") }} as a
        inner join
            {{ ref("int_google_sheets__dibels__expected_assessments_by_levels") }} as x
            on a.academic_year = x.academic_year
            and a.region = x.region
            and a.assessment_grade_int = x.grade
            and a.period = x.admin_season
            and a.round_number = x.round_number
            and a.measure_standard = x.expected_measure_standard
            and a.overall_aimline_composite_level = x.measure_standard_level
            and x.assessment_include is null
            and x.pm_goal_include is null
        where a.assessment_type = 'PM' and a.rn_highest = 1
    ),

    enrollments as (
        select
            academic_year,
            student_number,
            _dbt_source_project,
            entrydate,
            last_enrolled_date,
            region,
            schoolid,
            grade_level,

            school_abbreviation as school,
        from {{ ref("int_students__student_enrollments") }}
        where
            is_self_contained is not true
            and not is_out_of_district
            and enroll_status in (0, 2, 3)
    ),

    -- every stint overlapping an expected window, with the date that decides
    -- which stint owns the row: the test date, else the window's last day
    stint_candidates as (
        select
            s.academic_year,
            s.student_number,
            s.entrydate,
            s.last_enrolled_date,

            e.admin_season,
            e.round_number,
            e.expected_measure_standard,

            coalesce(a.client_date, e.end_date) as anchor_date,
        from enrollments as s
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
                e.start_date between s.entrydate and s.last_enrolled_date
                or e.end_date between s.entrydate and s.last_enrolled_date
            )
            and e.assessment_include is null
            and e.pm_goal_include is null
        left join
            aimline_probes as a
            on e.academic_year = a.academic_year
            and e.admin_season = a.period
            and e.round_number = a.round_number
            and e.expected_measure_standard = a.measure_standard
            and s.student_number = a.student_number
    ),

    stint_anchors as (
        select
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard,
            entrydate,

            if(
                entrydate <= anchor_date and last_enrolled_date >= anchor_date,
                entrydate,
                null
            ) as anchor_entrydate,
        from stint_candidates
    ),

    -- the latest stint holding the anchor date; when none does (left before the
    -- window closed, or tested outside their dates), the latest overlapping one
    picked_stints as (
        select
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard,

            coalesce(max(anchor_entrydate), max(entrydate)) as entrydate,
        from stint_anchors
        group by
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard
    ),

    sittings as (
        select
            s.academic_year,
            s.student_number,
            s._dbt_source_project,
            s.entrydate,
            s.region,
            s.schoolid,
            s.school,
            s.grade_level,

            r.boy_composite,
            r.moy_composite,
            r.eoy_composite,
            r.overall_aimline_composite_level as aimline_cohort_level,

            e.grade as expected_grade_level_int,
            e.admin_season as expected_test,
            e.round_number as expected_round_number,
            e.expected_measure_standard,
            e.expected_measure_name_code,
            e.expected_measure_name,
            e.grade_level_text as expected_grade_level,
            e.month_round as expected_month_round,
            e.start_date as expected_start_date,
            e.end_date as expected_end_date,
            e.benchmark_goal,

            a.assessment_grade,
            a.client_date,
            a.measure_name,
            a.measure_name_code,
            a.measure_standard,
            a.measure_standard_score,
            a.measure_standard_level,
            a.measure_standard_level_int,
            a.measure_percentile,
            a.measure_semester_growth,
            a.measure_year_growth,
            a.start_date as assessment_start_date,
            a.end_date as assessment_end_date,

            pm.aimline_value_by_date as goal,
            pm.aimline_season_student_goal,
            pm.met_measure_standard_goal,
            pm.met_admin_benchmark_goal,
            pm.met_measure_name_code_goal,
            pm.met_pm_round_criteria,
            pm.met_pm_round_overall_criteria,
            pm.missed_aimline_consecutive,
            pm.aimline_round_category as scored_aimline_round_category,

            a.measure_standard_score
            - pm.aimline_season_student_goal as aimline_season_student_goal_gap,
            a.measure_standard_score - e.benchmark_goal as benchmark_goal_gap,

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
                pm.measure_name_code_benchmark_status, 'Not Tested'
            ) as measure_name_code_benchmark_status,
            coalesce(
                pm.measure_name_code_aimline_benchmark_status, 'Not Tested'
            ) as measure_name_code_aimline_benchmark_status,
            coalesce(
                pm.measure_name_code_trajectory_status, 'Not Tested'
            ) as measure_name_code_trajectory_status,
            coalesce(pm.aimline_category, 'Not Tested') as aimline_category,

            format('%s: R%d', e.admin_season, e.round_number) as expected_round_label,

            if(
                a.measure_standard is null, 'Not Tested', 'Tested'
            ) as measure_test_status,

            -- academics' four reporting buckets plus the untested row, read off
            -- the two flags; aimline_category applies the benchmark-wins rule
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

            if(
                e.round_number = max(
                    if(
                        e.start_date <= current_date('{{ var("local_timezone") }}'),
                        e.round_number,
                        null
                    )
                ) over (partition by s.academic_year, s.region, e.grade),
                'Current',
                format('%s: R%d', e.admin_season, e.round_number)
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
        from enrollments as s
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
                e.start_date between s.entrydate and s.last_enrolled_date
                or e.end_date between s.entrydate and s.last_enrolled_date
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
        left join
            aimline_probes as a
            on e.academic_year = a.academic_year
            and e.admin_season = a.period
            and e.round_number = a.round_number
            and e.expected_measure_standard = a.measure_standard
            and s.student_number = a.student_number
        left join
            {{ ref("int_assessments__dibels_pm_results_union") }} as pm
            on e.academic_year = pm.academic_year
            and e.grade = pm.assessment_grade_int
            and e.admin_season = pm.admin_season
            and e.round_number = pm.round_number
            and e.expected_measure_standard = pm.measure_standard
            and s.student_number = pm.student_number
            and pm.model_type = 'Aimline'
    )

select
    t.academic_year,
    t.student_number,
    t._dbt_source_project,
    t.entrydate,
    t.region,
    t.schoolid,
    t.school,
    t.grade_level,
    t.expected_grade_level_int,
    t.expected_test,
    t.expected_round_number,
    t.expected_measure_standard,
    t.expected_measure_name_code,
    t.expected_measure_name,
    t.expected_grade_level,
    t.expected_month_round,
    t.expected_start_date,
    t.expected_end_date,
    t.expected_round_label,
    t.expected_round_selection,
    t.benchmark_goal,
    t.assessment_grade,
    t.client_date,
    t.measure_name,
    t.measure_name_code,
    t.measure_standard,
    t.measure_standard_score,
    t.measure_standard_level,
    t.measure_standard_level_int,
    t.measure_percentile,
    t.measure_semester_growth,
    t.measure_year_growth,
    t.assessment_start_date,
    t.assessment_end_date,
    t.boy_composite,
    t.moy_composite,
    t.eoy_composite,
    t.aimline_cohort_level,
    t.goal,
    t.aimline_season_student_goal,
    t.aimline_season_student_goal_gap,
    t.benchmark_goal_gap,
    t.met_measure_standard_goal,
    t.met_admin_benchmark_goal,
    t.met_measure_name_code_goal,
    t.met_pm_round_criteria,
    t.met_pm_round_overall_criteria,
    t.missed_aimline_consecutive,
    t.measure_standard_goal_status,
    t.measure_name_code_goal_status,
    t.admin_benchmark_goal_status,
    t.pm_round_status,
    t.measure_name_code_benchmark_status,
    t.round_benchmark_status,
    t.measure_name_code_aimline_benchmark_status,
    t.measure_name_code_trajectory_status,
    t.round_trajectory_status,
    t.aimline_category,
    t.aimline_trajectory_category,
    t.measure_standard_round_verdicts,
    t.measure_test_status,

    c.cc_dcid as ela_section_cc_dcid,

    rs.expected_row_count,
    rs.actual_row_count,
    rs.completed_test_round,
    rs.completed_test_round_int,
    rs.participation_group,
    rs.round_test_status,

    c.students_student_number is not null as is_scheduled,

    -- the criteria model has no row for a measure a student skipped, so the
    -- roster's round status supplies those rows
    case
        when rs.round_test_status = 'Not Tested'
        then 'Not Tested'
        when rs.round_test_status = 'Round Incomplete'
        then 'Round Incomplete'
        else coalesce(t.scored_aimline_round_category, 'Not Tested')
    end as aimline_round_category,
from sittings as t
left join
    {{ ref("int_students__course_enrollments") }} as c
    on t.academic_year = c.cc_academic_year
    and t.schoolid = c.cc_schoolid
    and t.student_number = c.students_student_number
    and t._dbt_source_project = c._dbt_source_project
    and c.core_subject = 'ELA'
    and c.rn_core_subject_year = 1
    and c.cc_section_number not like '%SC%'
left join
    {{ ref("int_students__dibels_participation_roster") }} as rs
    on t.academic_year = rs.academic_year
    and t.expected_grade_level_int = rs.grade_level
    and t.expected_test = rs.admin_season
    and t.expected_round_number = rs.round_number
    and t.student_number = rs.student_number
    and rs.model_type = 'Aimline'
