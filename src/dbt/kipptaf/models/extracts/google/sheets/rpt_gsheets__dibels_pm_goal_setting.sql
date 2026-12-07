with
    avg_scores as (
        select
            academic_year,
            region,
            assessment_grade,
            assessment_grade_int,
            period,
            matching_season,
            measure_standard,

            round(avg(measure_standard_score), 0) as starting_words,

        from {{ ref("int_assessments__dibels_all_assessments") }}
        where
            academic_year = {{ var("current_academic_year") }}
            -- the cohort's starting point is a BENCHMARK score, never a PM
            -- probe, and all_assessments now emits a row per data method. Each
            -- filter below does a different job -- none is redundant:
            -- assessment_type/model_type -- Benchmark rows only. Without
            -- them, only the period values kept PM out, and every Internal
            -- PM row carries overall_probe_eligible = 'Yes', so Internal
            -- and Aimline probes would average into the STARTING score.
            -- period -- excludes EOY, which opens no PM season and therefore
            -- sets no goals. Do not drop this on the grounds that
            -- overall_probe_eligible is null on every EOY row; that is
            -- true, but it is an eligibility column, not a season one.
            and assessment_type = 'Benchmark'
            and model_type = 'BM'
            and measure_standard != 'Composite'
            and overall_probe_eligible = 'Yes'
            and period in ('BOY', 'MOY')
        group by
            academic_year,
            region,
            assessment_grade,
            assessment_grade_int,
            period,
            matching_season,
            measure_standard,
            overall_probe_eligible
    ),

    scores_and_days as (
        select
            a.academic_year,
            a.region,
            a.assessment_grade,
            a.assessment_grade_int,
            a.period,
            a.matching_season,
            a.measure_standard,
            a.starting_words,

            e.code,
            e.round_number,
            e.pm_round_days,
            e.pm_days,
            e.pm_goal_include,
            e.pm_goal_criteria,

            e.benchmark_goal,

            -- the pad is applied here, once, and every calculation below reads
            -- the padded column rather than repeating the arithmetic
            e.benchmark_goal + 3 as benchmark_goal_padded,

            if(e.round_number = e.min_pm_round, true, false) as is_min_round,

            if(e.round_number = e.max_pm_round, true, false) as is_max_round,

        from avg_scores as a
        inner join
            {{ ref("int_google_sheets__dibels_pm_expectations") }} as e
            on a.academic_year = e.academic_year
            and a.region = e.region
            and a.assessment_grade_int = e.grade
            and a.matching_season = e.admin_season
            and a.measure_standard = e.expected_measure_standard
    ),

    required_growth as (
        select
            *,

            round(benchmark_goal_padded - starting_words, 0) as required_growth_words,

        from scores_and_days
    ),

    calcs as (
        select
            academic_year,
            region,
            assessment_grade,
            assessment_grade_int,
            period,
            matching_season,
            measure_standard,
            starting_words,
            code,
            round_number,
            pm_round_days,
            pm_days,
            pm_goal_include,
            pm_goal_criteria,
            benchmark_goal,
            benchmark_goal_padded,
            required_growth_words,
            is_max_round,

            round(safe_divide(required_growth_words, pm_days), 2) as daily_growth_rate,

            round(
                case
                    when is_min_round
                    then
                        safe_divide((pm_round_days * required_growth_words), pm_days)
                        + starting_words
                    else safe_divide((pm_round_days * required_growth_words), pm_days)
                end,
                0
            ) as round_growth_words_goal,

        from required_growth
    )

select
    academic_year,
    region,
    matching_season as admin_season,
    assessment_grade,
    assessment_grade_int,
    measure_standard,
    starting_words,
    round_number,
    pm_goal_include,
    pm_goal_criteria,
    pm_round_days,
    benchmark_goal,
    benchmark_goal_padded,
    required_growth_words,
    pm_days,
    daily_growth_rate,
    round_growth_words_goal,

    case
        when is_max_round
        then benchmark_goal_padded
        else
            sum(round_growth_words_goal) over (
                partition by
                    academic_year,
                    region,
                    matching_season,
                    assessment_grade_int,
                    measure_standard
                order by
                    academic_year,
                    region,
                    matching_season,
                    round_number,
                    assessment_grade_int,
                    measure_standard
            )
    end as cumulative_growth_words,

from calcs
