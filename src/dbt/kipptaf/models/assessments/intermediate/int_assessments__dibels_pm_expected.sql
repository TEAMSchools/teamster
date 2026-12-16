with
    -- the internal method gate: each round's best probe per measure, for a
    -- probe-eligible student, on a measure the internal expectation sheet lists
    internal_probes as (
        select a.*,
        from {{ ref("int_assessments__dibels_all_assessments") }} as a
        inner join
            {{ ref("int_google_sheets__dibels_expected_assessments") }} as x
            on a.academic_year = x.academic_year
            and a.region = x.region
            and a.assessment_grade_int = x.grade
            and a.period = x.admin_season
            and a.round_number = x.round_number
            and a.measure_standard = x.expected_measure_standard
            and x.assessment_include is null
            and x.pm_goal_include is null
        where a.is_internal_gate_probe
    ),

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

    met_standard_goal as (
        select
            g.academic_year,
            g.region,
            g.admin_season,
            g.assessment_grade,
            g.assessment_grade_int,
            g.measure_standard,
            g.round_number,
            g.benchmark_goal,
            g.round_growth_words_goal,
            g.cumulative_growth_words,
            g.pm_goal_criteria,

            a.student_number,
            a.measure_name_code,
            a.measure_standard_score,
            a.start_date,
            a.end_date,

            p.completed_test_round,
            p.completed_test_round_int,

            g.benchmark_goal_padded,

            if(
                a.measure_standard_score >= g.cumulative_growth_words, 1, 0
            ) as met_measure_standard_goal,

        from {{ ref("stg_google_sheets__dibels_pm_goals") }} as g
        inner join
            internal_probes as a
            on g.academic_year = a.academic_year
            and g.region = a.region
            and g.assessment_grade_int = a.assessment_grade_int
            and g.admin_season = a.period
            and g.round_number = a.round_number
            and g.measure_standard = a.measure_standard
        inner join
            {{ ref("int_students__dibels_participation_roster") }} as p
            on a.academic_year = p.academic_year
            and a.region = p.region
            and a.student_number = p.student_number
            and a.assessment_grade_int = p.grade_level
            and a.period = p.admin_season
            and a.round_number = p.round_number
            -- the roster carries a row per method
            and p.model_type = 'Internal'
        where g.pm_goal_include is null
    ),

    met_measure_code_goal as (
        select
            *,

            if(
                measure_standard_score >= benchmark_goal_padded, 1, 0
            ) as met_admin_benchmark_goal,

            -- not consumed by anything today; see the padding note in the
            -- DIBELS reference before wiring it into a view.
            if(
                measure_standard_score >= benchmark_goal, 1, 0
            ) as met_admin_benchmark_goal_unpadded,

            if(
                avg(met_measure_standard_goal) over (
                    partition by
                        academic_year,
                        admin_season,
                        round_number,
                        measure_name_code,
                        student_number
                )
                = 1,
                1,
                0
            ) as met_measure_name_code_goal,

        from met_standard_goal
    ),

    met_benchmark_rollups as (
        select
            *,

            min(met_admin_benchmark_goal) over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as code_bm_min_met,

            min(met_admin_benchmark_goal) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as round_bm_min_met,

            min(coalesce(pm_goal_criteria, 'OR')) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as round_criteria_min,

            max(coalesce(pm_goal_criteria, 'OR')) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as round_criteria_max,

        from met_measure_code_goal
    ),

    met_round_criteria as (
        select
            *,

            -- sheet rows that disagree on the round's criteria give no verdict
            case
                when round_criteria_min != round_criteria_max
                then null
                when pm_goal_criteria = 'AND'
                then
                    min(met_measure_name_code_goal) over (
                        partition by
                            academic_year, admin_season, round_number, student_number
                    )
                else
                    max(met_measure_name_code_goal) over (
                        partition by
                            academic_year, admin_season, round_number, student_number
                    )
            end as met_pm_round_criteria,

        from met_benchmark_rollups
    ),

    met_round_overall as (
        select
            *,

            case
                when
                    pm_goal_criteria = 'AND'
                    and met_pm_round_criteria = 1
                    and completed_test_round
                then 1
                when pm_goal_criteria is null and met_pm_round_criteria = 1
                then 1
                else 0
            end as met_pm_round_overall_criteria,

        from met_round_criteria
    ),

    internal_results as (
        select
            academic_year,
            region,
            admin_season,
            assessment_grade,
            assessment_grade_int,
            measure_standard,
            round_number,
            benchmark_goal,
            benchmark_goal_padded,
            round_growth_words_goal,
            cumulative_growth_words,
            pm_goal_criteria,
            student_number,
            measure_name_code,
            measure_standard_score,
            `start_date`,
            end_date,
            completed_test_round,
            completed_test_round_int,
            met_measure_standard_goal,
            met_admin_benchmark_goal,
            met_admin_benchmark_goal_unpadded,
            met_measure_name_code_goal,
            met_pm_round_criteria,
            met_pm_round_overall_criteria,

            if(
                met_measure_standard_goal = 1, 'Met', 'Not Met'
            ) as measure_standard_goal_status,

            if(
                met_measure_name_code_goal = 1, 'Met', 'Not Met'
            ) as measure_name_code_goal_status,

            if(
                code_bm_min_met = 1, 'Met Benchmark', 'Did Not Meet Benchmark'
            ) as measure_name_code_benchmark_status,

            if(
                round_bm_min_met = 1, 'Met Benchmark', 'Did Not Meet Benchmark'
            ) as round_benchmark_status,

            case
                when met_admin_benchmark_goal = 1
                then 'Met Benchmark'
                when met_admin_benchmark_goal = 0
                then 'Did Not Meet Benchmark'
            end as admin_benchmark_goal_status,

            -- a round the student did not finish is unmeasurable rather than
            -- failed, but only where the missing measures could still have
            -- changed the answer: AND is settled by any single failure, OR by
            -- any single pass.
            case
                when
                    pm_goal_criteria = 'AND'
                    and met_pm_round_criteria = 1
                    and not completed_test_round
                then 'Round Incomplete'
                when
                    pm_goal_criteria is null
                    and met_pm_round_criteria = 0
                    and not completed_test_round
                then 'Round Incomplete'
                when met_pm_round_overall_criteria = 1
                then 'Met'
                else 'Not Met'
            end as pm_round_status,

        from met_round_overall
    ),

    expected_rounds as (
        select
            *,

            lag(round_number) over (
                partition by
                    academic_year,
                    region,
                    grade,
                    admin_season,
                    measure_standard_level,
                    expected_measure_standard
                order by round_number
            ) as previous_expected_round,

        from {{ ref("int_google_sheets__dibels__expected_assessments_by_levels") }}
        -- filtered before the window deliberately: a cancelled or scaffold round
        -- is not one anyone was expected to sit, so it must not break a streak
        where assessment_include is null and pm_goal_include is null
    ),

    aimline_scores as (
        select
            a.academic_year,
            a.region,
            a.assessment_grade,
            a.assessment_grade_int,
            a.measure_standard,
            a.measure_name_code,
            a.measure_standard_score,
            a.round_number,
            a.student_number,
            a.aimline_status,
            a.aimline_season_student_goal,
            a.aimline_value_by_date,
            a.met_measure_standard_goal,
            a.period as admin_season,
            a.overall_aimline_composite_level as measure_standard_level,

            e.pm_goal_criteria,
            e.start_date,
            e.end_date,
            e.benchmark_goal,
            e.previous_expected_round,

            p.completed_test_round,
            p.completed_test_round_int,

        from aimline_probes as a
        inner join
            expected_rounds as e
            on a.academic_year = e.academic_year
            and a.region = e.region
            and a.assessment_grade_int = e.grade
            and a.period = e.admin_season
            and a.round_number = e.round_number
            and a.measure_standard = e.expected_measure_standard
            and a.overall_aimline_composite_level = e.measure_standard_level
        inner join
            {{ ref("int_students__dibels_participation_roster") }} as p
            on a.academic_year = p.academic_year
            and a.region = p.region
            and a.student_number = p.student_number
            and a.assessment_grade_int = p.grade_level
            and a.period = p.admin_season
            and a.round_number = p.round_number
            and p.model_type = 'Aimline'
    ),

    with_previous as (
        select
            c.*,

            p.met_measure_standard_goal as previous_expected_met_aimline_goal,

            lag(c.met_measure_standard_goal) over (
                partition by
                    c.academic_year,
                    c.student_number,
                    c.admin_season,
                    c.measure_standard
                order by c.round_number
            ) as previous_sat_met_aimline_goal,

        from aimline_scores as c
        left join
            aimline_scores as p
            on c.academic_year = p.academic_year
            and c.student_number = p.student_number
            and c.admin_season = p.admin_season
            and c.measure_standard = p.measure_standard
            and c.previous_expected_round = p.round_number
    ),

    previous_verdict as (
        select
            *,

            coalesce(
                previous_expected_met_aimline_goal, previous_sat_met_aimline_goal
            ) as previous_met_aimline_goal,

        from with_previous
    ),

    measure_flags as (
        select
            *,

            case
                when benchmark_goal is null
                then null
                when measure_standard_score >= benchmark_goal
                then 1
                else 0
            end as met_admin_benchmark_goal,

            countif(met_measure_standard_goal is null) over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as n_code_unpublished,

            min(met_measure_standard_goal) over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as code_min_met,

        from previous_verdict
    ),

    code_goal as (
        select
            *,

            case
                when code_min_met = 0
                then 0
                when n_code_unpublished > 0
                then null
                else 1
            end as met_measure_name_code_goal,

            countif(met_admin_benchmark_goal is null) over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as n_code_bm_unpublished,

            min(met_admin_benchmark_goal) over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as code_bm_min_met,

        from measure_flags
    ),

    round_windows as (
        select
            *,

            countif(met_measure_name_code_goal is null) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as n_round_unpublished,

            min(met_measure_name_code_goal) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as round_min_met,

            max(met_measure_name_code_goal) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as round_max_met,

            countif(met_admin_benchmark_goal is null) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as n_round_bm_unpublished,

            min(met_admin_benchmark_goal) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as round_bm_min_met,

            min(coalesce(pm_goal_criteria, 'OR')) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as round_criteria_min,

            max(coalesce(pm_goal_criteria, 'OR')) over (
                partition by academic_year, admin_season, round_number, student_number
            ) as round_criteria_max,

        from code_goal
    ),

    round_criteria as (
        select
            *,

            -- sheet rows that disagree on the round's criteria give no verdict
            case
                when round_criteria_min != round_criteria_max
                then null
                when pm_goal_criteria = 'AND' and round_min_met = 0
                then 0
                when pm_goal_criteria = 'AND' and n_round_unpublished > 0
                then null
                when pm_goal_criteria = 'AND'
                then 1
                when round_max_met = 1
                then 1
                when n_round_unpublished > 0
                then null
                else 0
            end as met_pm_round_criteria,

        from round_windows
    ),

    round_overall as (
        select
            *,

            case
                when met_pm_round_criteria is null
                then 0
                when met_pm_round_criteria = 0
                then 0
                when pm_goal_criteria = 'AND' and not completed_test_round
                then 0
                else 1
            end as met_pm_round_overall_criteria,

        from round_criteria
    ),

    measure_category as (
        select
            *,

            case
                when
                    met_admin_benchmark_goal = 1
                    and met_measure_standard_goal is not null
                then 'Meeting Aimline, Meeting Benchmark'
                when met_measure_standard_goal = 1
                then 'Meeting Aimline, Not Yet at Benchmark'
                when met_measure_standard_goal = 0
                then 'Below Aimline'
                when met_admin_benchmark_goal = 1
                then 'No Aimline Data, Meeting Benchmark'
                else 'No Aimline Data, Not Yet at Benchmark'
            end as aimline_category,

            case
                when met_measure_standard_goal is null
                then 'No Aimline Data'
                when met_measure_standard_goal = 0
                then 'Below Aimline'
                when met_admin_benchmark_goal = 1
                then 'On Track to Benchmark'
                else 'On Aimline, Below Benchmark'
            end as trajectory_row,

        from round_overall
    ),

    round_category as (
        select
            *,

            countif(aimline_category = 'Below Aimline') over (
                partition by academic_year, admin_season, round_number, student_number
            ) as n_round_below,

            countif(aimline_category like 'No Aimline Data%') over (
                partition by academic_year, admin_season, round_number, student_number
            ) as n_round_no_aimline,

            countif(aimline_category = 'Meeting Aimline, Not Yet at Benchmark') over (
                partition by academic_year, admin_season, round_number, student_number
            ) as n_round_off_track,

            countif(aimline_category = 'Below Aimline') over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as n_code_below,

            countif(aimline_category like 'No Aimline Data%') over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as n_code_no_aimline,

            countif(aimline_category = 'Meeting Aimline, Not Yet at Benchmark') over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as n_code_off_track,

            countif(trajectory_row = 'Below Aimline') over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as n_code_traj_below,

            countif(trajectory_row = 'No Aimline Data') over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as n_code_traj_no_data,

            countif(trajectory_row = 'On Aimline, Below Benchmark') over (
                partition by
                    academic_year,
                    admin_season,
                    round_number,
                    measure_name_code,
                    student_number
            ) as n_code_traj_off,

            countif(trajectory_row = 'Below Aimline') over (
                partition by academic_year, admin_season, round_number, student_number
            ) as n_round_traj_below,

            countif(trajectory_row = 'No Aimline Data') over (
                partition by academic_year, admin_season, round_number, student_number
            ) as n_round_traj_no_data,

            countif(trajectory_row = 'On Aimline, Below Benchmark') over (
                partition by academic_year, admin_season, round_number, student_number
            ) as n_round_traj_off,

        from measure_category
    ),

    aimline_results as (
        select
            academic_year,
            region,
            admin_season,
            assessment_grade,
            assessment_grade_int,
            measure_standard,
            measure_standard_level,
            round_number,
            benchmark_goal,
            aimline_season_student_goal,
            aimline_value_by_date,
            pm_goal_criteria,
            student_number,
            measure_name_code,
            measure_standard_score,
            `start_date`,
            end_date,
            completed_test_round,
            completed_test_round_int,
            aimline_status,
            met_measure_standard_goal,
            met_admin_benchmark_goal,
            met_measure_name_code_goal,
            met_pm_round_criteria,
            met_pm_round_overall_criteria,
            previous_expected_round,
            previous_met_aimline_goal,
            aimline_category,

            if(
                met_measure_standard_goal = 0 and previous_met_aimline_goal = 0, 1, 0
            ) as missed_aimline_consecutive,

            case
                when met_admin_benchmark_goal = 1
                then 'Met Benchmark'
                when met_admin_benchmark_goal = 0
                then 'Did Not Meet Benchmark'
            end as admin_benchmark_goal_status,

            case
                when met_measure_standard_goal = 1
                then 'Meeting Aimline'
                when met_measure_standard_goal = 0
                then 'Below Aimline'
                else 'No Aimline Data'
            end as measure_standard_goal_status,

            case
                when met_measure_name_code_goal = 1
                then 'Meeting Aimline'
                when met_measure_name_code_goal = 0
                then 'Below Aimline'
                else 'No Aimline Data'
            end as measure_name_code_goal_status,

            case
                when not completed_test_round
                then 'Round Incomplete'
                when met_pm_round_overall_criteria = 1
                then 'Meeting Aimline'
                when met_pm_round_criteria is null
                then 'No Aimline Data'
                else 'Below Aimline'
            end as pm_round_status,

            case
                when code_bm_min_met = 0
                then 'Did Not Meet Benchmark'
                when n_code_bm_unpublished > 0
                then null
                else 'Met Benchmark'
            end as measure_name_code_benchmark_status,

            case
                when not completed_test_round
                then 'Round Incomplete'
                when round_bm_min_met = 0
                then 'Did Not Meet Benchmark'
                when n_round_bm_unpublished > 0
                then null
                else 'Met Benchmark'
            end as round_benchmark_status,

            case
                when n_code_below > 0
                then 'Below Aimline'
                when n_code_no_aimline > 0
                then 'No Aimline Data'
                when n_code_off_track > 0
                then 'Meeting Aimline, Not Yet at Benchmark'
                else 'Meeting Aimline, Meeting Benchmark'
            end as measure_name_code_aimline_benchmark_status,

            case
                when n_code_traj_below > 0
                then 'Below Aimline'
                when n_code_traj_no_data > 0
                then 'No Aimline Data'
                when n_code_traj_off > 0
                then 'On Aimline, Below Benchmark'
                else 'On Track to Benchmark'
            end as measure_name_code_trajectory_status,

            case
                when n_round_traj_below > 0
                then 'Below Aimline'
                when n_round_traj_no_data > 0
                then 'No Aimline Data'
                when n_round_traj_off > 0
                then 'On Aimline, Below Benchmark'
                else 'On Track to Benchmark'
            end as round_trajectory_status,

            case
                when not completed_test_round
                then 'Round Incomplete'
                when n_round_below > 0
                then 'Below Aimline'
                when n_round_no_aimline > 0
                then 'No Aimline Data'
                when n_round_off_track > 0
                then 'Meeting Aimline, Not Yet at Benchmark'
                else 'Meeting Aimline, Meeting Benchmark'
            end as aimline_round_category,

        from round_category
    ),

    pm_results as (
        select
            academic_year,
            region,
            admin_season,
            assessment_grade,
            assessment_grade_int,
            measure_standard,
            round_number,
            benchmark_goal,
            benchmark_goal_padded,
            round_growth_words_goal,
            cumulative_growth_words,
            pm_goal_criteria,
            student_number,
            measure_name_code,
            measure_standard_score,
            `start_date`,
            end_date,
            completed_test_round,
            completed_test_round_int,
            met_measure_standard_goal,
            met_admin_benchmark_goal,
            met_admin_benchmark_goal_unpadded,
            met_measure_name_code_goal,
            met_pm_round_criteria,
            met_pm_round_overall_criteria,
            measure_standard_goal_status,
            measure_name_code_goal_status,
            measure_name_code_benchmark_status,
            round_benchmark_status,
            admin_benchmark_goal_status,
            pm_round_status,
            cast(null as string) as measure_standard_level,
            cast(null as numeric) as aimline_season_student_goal,
            cast(null as numeric) as aimline_value_by_date,
            cast(null as string) as aimline_status,
            cast(null as int64) as previous_expected_round,
            cast(null as int64) as previous_met_aimline_goal,
            cast(null as string) as aimline_category,
            cast(null as int64) as missed_aimline_consecutive,
            cast(null as string) as measure_name_code_aimline_benchmark_status,
            cast(null as string) as measure_name_code_trajectory_status,
            cast(null as string) as round_trajectory_status,
            cast(null as string) as aimline_round_category,
            'Internal' as model_type,
        from internal_results

        union all

        select
            academic_year,
            region,
            admin_season,
            assessment_grade,
            assessment_grade_int,
            measure_standard,
            round_number,
            benchmark_goal,
            cast(null as float64) as benchmark_goal_padded,
            cast(null as int64) as round_growth_words_goal,
            cast(null as float64) as cumulative_growth_words,
            pm_goal_criteria,
            student_number,
            measure_name_code,
            measure_standard_score,
            `start_date`,
            end_date,
            completed_test_round,
            completed_test_round_int,
            met_measure_standard_goal,
            met_admin_benchmark_goal,
            cast(null as int64) as met_admin_benchmark_goal_unpadded,
            met_measure_name_code_goal,
            met_pm_round_criteria,
            met_pm_round_overall_criteria,
            measure_standard_goal_status,
            measure_name_code_goal_status,
            measure_name_code_benchmark_status,
            round_benchmark_status,
            admin_benchmark_goal_status,
            pm_round_status,
            measure_standard_level,
            aimline_season_student_goal,
            aimline_value_by_date,
            aimline_status,
            previous_expected_round,
            previous_met_aimline_goal,
            aimline_category,
            missed_aimline_consecutive,
            measure_name_code_aimline_benchmark_status,
            measure_name_code_trajectory_status,
            round_trajectory_status,
            aimline_round_category,
            'Aimline' as model_type,
        from aimline_results
    ),

    -- both methods' gated probes in one set, model_type naming the method
    probes as (
        select
            academic_year,
            student_number,
            period,
            round_number,
            measure_standard,
            assessment_grade,
            client_date,
            measure_name,
            measure_name_code,
            measure_standard_score,
            measure_standard_level,
            measure_standard_level_int,
            measure_percentile,
            measure_semester_growth,
            measure_year_growth,
            start_date,
            end_date,

            'Internal' as model_type,
        from internal_probes

        union all

        select
            academic_year,
            student_number,
            period,
            round_number,
            measure_standard,
            assessment_grade,
            client_date,
            measure_name,
            measure_name_code,
            measure_standard_score,
            measure_standard_level,
            measure_standard_level_int,
            measure_percentile,
            measure_semester_growth,
            measure_year_growth,
            start_date,
            end_date,

            'Aimline' as model_type,
        from aimline_probes
    ),

    enrollments as (
        select
            es.academic_year,
            es.student_number,
            es._dbt_source_project,
            es.entrydate,
            es.last_enrolled_date,
            es.region,
            es.schoolid,
            es.grade_level,

            es.school_abbreviation as school,
        from {{ ref("int_students__enrollment_stints") }} as es
        inner join
            {{ ref("int_students__students") }} as ss
            on es.student_number = ss.student_number
            and es._dbt_source_project = ss._dbt_source_project
            and ss.enroll_status in (0, 2, 3)
        where es.is_self_contained is not true and not es.is_out_of_district
    ),

    -- each method's expected measures for every stint overlapping the window;
    -- the aimline method expects only the measures listed for the student's
    -- composite level at the season that opened the PM period
    scaffold as (
        select
            s.academic_year,
            s.student_number,
            s._dbt_source_project,
            s.entrydate,
            s.last_enrolled_date,
            s.region,
            s.schoolid,
            s.school,
            s.grade_level,

            e.grade,
            e.admin_season,
            e.round_number,
            e.expected_measure_standard,
            e.expected_measure_name_code,
            e.expected_measure_name,
            e.month_round,
            e.start_date,
            e.end_date,

            'Internal' as model_type,

            cast(null as string) as grade_level_text,
            cast(null as float64) as benchmark_goal,
            cast(null as string) as boy_composite,
            cast(null as string) as moy_composite,
            cast(null as string) as eoy_composite,
            cast(null as string) as aimline_cohort_level,
        from enrollments as s
        inner join
            {{ ref("int_google_sheets__dibels_pm_expectations") }} as e
            on s.academic_year = e.academic_year
            and s.region = e.region
            and s.grade_level = e.grade
            and (
                e.start_date between s.entrydate and s.last_enrolled_date
                or e.end_date between s.entrydate and s.last_enrolled_date
            )
            and e.assessment_include is null
            and e.pm_goal_include is null

        union all

        select
            s.academic_year,
            s.student_number,
            s._dbt_source_project,
            s.entrydate,
            s.last_enrolled_date,
            s.region,
            s.schoolid,
            s.school,
            s.grade_level,

            e.grade,
            e.admin_season,
            e.round_number,
            e.expected_measure_standard,
            e.expected_measure_name_code,
            e.expected_measure_name,
            e.month_round,
            e.start_date,
            e.end_date,

            'Aimline' as model_type,

            e.grade_level_text,
            e.benchmark_goal,

            r.boy_composite,
            r.moy_composite,
            r.eoy_composite,
            r.overall_aimline_composite_level as aimline_cohort_level,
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
    ),

    -- every stint overlapping an expected window, with the date that decides
    -- which stint owns the row: the test date, else the window's last day
    stint_candidates as (
        select
            t.academic_year,
            t.student_number,
            t.entrydate,
            t.last_enrolled_date,
            t.admin_season,
            t.round_number,
            t.expected_measure_standard,
            t.model_type,

            coalesce(a.client_date, t.end_date) as anchor_date,
        from scaffold as t
        left join
            probes as a
            on t.academic_year = a.academic_year
            and t.admin_season = a.period
            and t.round_number = a.round_number
            and t.expected_measure_standard = a.measure_standard
            and t.student_number = a.student_number
            and t.model_type = a.model_type
    ),

    stint_anchors as (
        select
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard,
            model_type,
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
            model_type,

            coalesce(max(anchor_entrydate), max(entrydate)) as entrydate,
        from stint_anchors
        group by
            academic_year,
            student_number,
            admin_season,
            round_number,
            expected_measure_standard,
            model_type
    ),

    picked as (
        select t.*,
        from scaffold as t
        inner join
            picked_stints as p
            on t.academic_year = p.academic_year
            and t.student_number = p.student_number
            and t.entrydate = p.entrydate
            and t.admin_season = p.admin_season
            and t.round_number = p.round_number
            and t.expected_measure_standard = p.expected_measure_standard
            and t.model_type = p.model_type
    ),

    -- after the stint pick, the internal method also needs a PM goal row and a
    -- probe-eligible Benchmark composite at the stint's grade
    goal_rows as (
        select
            academic_year,
            student_number,
            _dbt_source_project,
            entrydate,
            region,
            schoolid,
            school,
            grade_level,
            grade,
            admin_season,
            round_number,
            expected_measure_standard,
            expected_measure_name_code,
            expected_measure_name,
            month_round,
            start_date,
            end_date,
            model_type,
            grade_level_text as expected_grade_level,
            benchmark_goal,
            boy_composite,
            moy_composite,
            eoy_composite,
            aimline_cohort_level,

            cast(null as int64) as average_starting_words,
            cast(null as int64) as pm_round_days,
            cast(null as int64) as pm_days,
            cast(null as float64) as benchmark_goal_padded,
            cast(null as int64) as required_growth_words,
            cast(null as float64) as daily_growth_rate,
            cast(null as int64) as round_growth_words_goal,
            cast(null as float64) as cumulative_growth_words,
        from picked
        where model_type = 'Aimline'

        union all

        select
            t.academic_year,
            t.student_number,
            t._dbt_source_project,
            t.entrydate,
            t.region,
            t.schoolid,
            t.school,
            t.grade_level,
            t.grade,
            t.admin_season,
            t.round_number,
            t.expected_measure_standard,
            t.expected_measure_name_code,
            t.expected_measure_name,
            t.month_round,
            t.start_date,
            t.end_date,
            t.model_type,

            g.assessment_grade as expected_grade_level,
            g.benchmark_goal,

            r.boy_composite,
            r.moy_composite,
            r.eoy_composite,

            t.aimline_cohort_level,

            g.starting_words as average_starting_words,
            g.pm_round_days,
            g.pm_days,
            g.benchmark_goal_padded,
            g.required_growth_words,
            g.daily_growth_rate,
            g.round_growth_words_goal,
            g.cumulative_growth_words,
        from picked as t
        inner join
            {{ ref("stg_google_sheets__dibels_pm_goals") }} as g
            on t.academic_year = g.academic_year
            and t.region = g.region
            and t.admin_season = g.admin_season
            and t.round_number = g.round_number
            and t.grade = g.assessment_grade_int
            and t.expected_measure_standard = g.measure_standard
            and g.pm_goal_include is null
        inner join
            {{ ref("int_assessments__dibels_all_assessments") }} as r
            on t.academic_year = r.academic_year
            and t.student_number = r.student_number
            and t.grade_level = r.assessment_grade_int
            and t.admin_season = r.matching_season
            and r.measure_standard = 'Composite'
            and r.overall_probe_eligible = 'Yes'
        where t.model_type = 'Internal'
    ),

    sittings as (
        select
            t.academic_year,
            t.student_number,
            t._dbt_source_project,
            t.entrydate,
            t.region,
            t.schoolid,
            t.school,
            t.grade_level,
            t.model_type,
            t.grade as expected_grade_level_int,
            t.admin_season as expected_test,
            t.round_number as expected_round_number,
            t.expected_measure_standard,
            t.expected_measure_name_code,
            t.expected_measure_name,
            t.expected_grade_level,
            t.month_round as expected_month_round,
            t.start_date as expected_start_date,
            t.end_date as expected_end_date,
            t.average_starting_words,
            t.pm_round_days,
            t.pm_days,
            t.benchmark_goal,
            t.benchmark_goal_padded,
            t.required_growth_words,
            t.daily_growth_rate,
            t.round_growth_words_goal,
            t.boy_composite,
            t.moy_composite,
            t.eoy_composite,
            t.aimline_cohort_level,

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

            pm.met_measure_standard_goal,
            pm.met_admin_benchmark_goal,
            pm.met_admin_benchmark_goal_unpadded,
            pm.met_measure_name_code_goal,
            pm.met_pm_round_criteria,
            pm.met_pm_round_overall_criteria,
            pm.missed_aimline_consecutive,
            pm.aimline_round_category as scored_aimline_round_category,

            -- float64 like goal, which is the internal method's float64 target
            -- on Internal rows
            cast(
                pm.aimline_season_student_goal as float64
            ) as aimline_season_student_goal,

            a.measure_standard_score
            - pm.aimline_season_student_goal as aimline_season_student_goal_gap,
            a.measure_standard_score - t.benchmark_goal as benchmark_goal_gap,

            -- pm_results holds scored rows only, so an expected measure a
            -- student did not sit arrives null and is named here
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

            {{ dibels_pm_round_label("t.admin_season", "t.round_number") }}
            as expected_round_label,

            if(
                t.model_type = 'Internal',
                t.cumulative_growth_words,
                pm.aimline_value_by_date
            ) as goal,

            if(
                t.model_type = 'Aimline',
                coalesce(pm.measure_name_code_aimline_benchmark_status, 'Not Tested'),
                null
            ) as measure_name_code_aimline_benchmark_status,
            if(
                t.model_type = 'Aimline',
                coalesce(pm.measure_name_code_trajectory_status, 'Not Tested'),
                null
            ) as measure_name_code_trajectory_status,
            if(
                t.model_type = 'Aimline',
                coalesce(pm.aimline_category, 'Not Tested'),
                null
            ) as aimline_category,

            if(
                a.measure_standard is null, 'Not Tested', 'Tested'
            ) as measure_test_status,

            -- academics' four reporting buckets plus the untested row, read off
            -- the two flags; aimline_category applies the benchmark-wins rule
            case
                when t.model_type = 'Internal'
                then null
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
                        t.academic_year,
                        t.region,
                        t.student_number,
                        t.model_type,
                        t.admin_season,
                        t.round_number
                ),
                'Not Tested'
            ) as pm_round_status,
            coalesce(
                max(pm.round_benchmark_status) over (
                    partition by
                        t.academic_year,
                        t.region,
                        t.student_number,
                        t.model_type,
                        t.admin_season,
                        t.round_number
                ),
                'Not Tested'
            ) as round_benchmark_status,
            if(
                t.model_type = 'Aimline',
                coalesce(
                    max(pm.round_trajectory_status) over (
                        partition by
                            t.academic_year,
                            t.region,
                            t.student_number,
                            t.model_type,
                            t.admin_season,
                            t.round_number
                    ),
                    'Not Tested'
                ),
                null
            ) as round_trajectory_status,

            if(
                t.round_number = max(
                    if(
                        t.start_date <= current_date('{{ var("local_timezone") }}'),
                        t.round_number,
                        null
                    )
                ) over (partition by t.academic_year, t.region, t.grade, t.model_type),
                'Current',
                {{ dibels_pm_round_label("t.admin_season", "t.round_number") }}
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
                    t.academic_year,
                    t.region,
                    t.student_number,
                    t.model_type,
                    t.expected_measure_standard,
                    t.admin_season
                order by t.round_number
                rows between unbounded preceding and unbounded following
            ) as measure_standard_round_verdicts,
        from goal_rows as t
        left join
            probes as a
            on t.academic_year = a.academic_year
            and t.admin_season = a.period
            and t.round_number = a.round_number
            and t.expected_measure_standard = a.measure_standard
            and t.student_number = a.student_number
            and t.model_type = a.model_type
        left join
            pm_results as pm
            on t.academic_year = pm.academic_year
            and t.grade = pm.assessment_grade_int
            and t.admin_season = pm.admin_season
            and t.round_number = pm.round_number
            and t.expected_measure_standard = pm.measure_standard
            and t.student_number = pm.student_number
            and t.model_type = pm.model_type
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
    t.model_type,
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
    t.average_starting_words,
    t.pm_round_days,
    t.pm_days,
    t.benchmark_goal,
    t.benchmark_goal_padded,
    t.required_growth_words,
    t.daily_growth_rate,
    t.round_growth_words_goal,
    t.goal,
    t.aimline_season_student_goal,
    t.aimline_season_student_goal_gap,
    t.benchmark_goal_gap,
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
    t.met_measure_standard_goal,
    t.met_admin_benchmark_goal,
    t.met_admin_benchmark_goal_unpadded,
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

    rs.expected_row_count,
    rs.actual_row_count,
    rs.completed_test_round,
    rs.completed_test_round_int,
    rs.participation_group,
    rs.round_test_status,

    c.students_student_number is not null as is_scheduled,

    -- pm_results has no row for a measure a student skipped, so the
    -- roster's round status supplies those rows
    case
        when t.model_type = 'Internal'
        then null
        when rs.round_test_status = 'Not Tested'
        then 'Not Tested'
        when rs.round_test_status = 'Round Incomplete'
        then 'Round Incomplete'
        else coalesce(t.scored_aimline_round_category, 'Not Tested')
    end as aimline_round_category,

    -- Internal rows take the cohort of the student's Aimline rows in the round;
    -- Aimline rows keep their own, so 2 cohorts in a round still disagree
    coalesce(
        t.aimline_cohort_level,
        max(t.aimline_cohort_level) over (
            partition by
                t.academic_year,
                t.student_number,
                t._dbt_source_project,
                t.expected_round_label
        )
    ) as aimline_cohort_level,

    row_number() over (
        partition by
            t.academic_year,
            t.student_number,
            t.expected_round_label,
            t.model_type,
            t.expected_measure_name_code
        order by t.client_date is null, t.expected_measure_standard
    ) as rn_measure_name_code,

    row_number() over (
        partition by
            t.academic_year, t.student_number, t.expected_round_label, t.model_type
        order by t.client_date is null, t.expected_measure_standard
    ) as rn_round,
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
    and t.model_type = rs.model_type
