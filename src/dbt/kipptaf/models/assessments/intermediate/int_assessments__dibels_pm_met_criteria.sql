with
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
            {{ ref("int_assessments__dibels_all_assessments") }} as a
            on g.academic_year = a.academic_year
            and g.region = a.region
            and g.assessment_grade_int = a.assessment_grade_int
            and g.admin_season = a.period
            and g.round_number = a.round_number
            and g.measure_standard = a.measure_standard
            and a.assessment_type = 'PM'
            and a.overall_probe_eligible = 'Yes'
        inner join
            {{ ref("int_students__dibels_participation_roster") }} as p
            on a.academic_year = p.academic_year
            and a.region = p.region
            and a.student_number = p.student_number
            and a.assessment_grade_int = p.grade_level
            and a.period = p.admin_season
            and a.round_number = p.round_number
            and a.model_type = p.model_type
        -- this model evaluates the internal method only: cumulative_growth_words
        -- comes from the custom goals sheet, which has no aimline equivalent.
        -- Both filters are load-bearing -- the roster and all_assessments each
        -- carry a row per method now, so without them a student's Internal and
        -- Aimline rows match each other.
        where g.pm_goal_include is null and a.model_type = 'Internal'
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

    if(met_measure_standard_goal = 1, 'Met', 'Not Met') as measure_standard_goal_status,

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

    -- a round the student did not finish is unmeasurable rather than failed, but
    -- only where the missing measures could still have changed the answer: AND is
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
