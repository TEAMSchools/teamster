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
        where
            a.assessment_type = 'PM'
            and a.rn_highest = 1
            and a.overall_probe_eligible = 'Yes'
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

        from met_measure_code_goal
    ),

    met_round_criteria as (
        select
            *,

            case
                pm_goal_criteria
                when 'AND'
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

            -- a round the student did not finish is unmeasurable rather than failed,
            -- but
            -- only where the missing measures could still have changed the answer:
            -- AND is
            -- settled by any single failure, OR by any single pass.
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

        from code_goal
    ),

    round_criteria as (
        select
            *,

            case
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
    )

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
