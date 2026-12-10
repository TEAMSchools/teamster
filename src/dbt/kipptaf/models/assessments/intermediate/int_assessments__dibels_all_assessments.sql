with
    pm_round_windows as (
        select
            academic_year,
            region,
            grade,
            admin_season,
            round_number,
            month_round,
            `start_date`,
            end_date,
        from {{ ref("int_google_sheets__dibels_expected_assessments") }}
        where assessment_type = 'PM' and rn_round_window = 1
    ),

    pm_scores as (
        select
            p._dbt_source_project,
            p.academic_year,
            p.region,
            p.student_primary_id as student_number,
            p.assessment_grade,
            p.assessment_grade_int,
            p.pm_period as `period`,
            p.matching_season,
            p.device_date as client_date,
            p.sync_date,
            p.measure_name,
            p.measure_name_code,
            p.probe_number,
            p.total_number_of_probes,
            p.measure as measure_standard,
            p.measure_standard_score,
            p.measure_standard_score_change as score_change,
            p.aimline_status,
            p.aimline_season_student_goal,
            p.aimline_value_by_date,

            w.round_number,
            w.month_round,
            w.start_date,
            w.end_date,

            -- null when the probe matches no kept Benchmark sitting at its grade;
            -- every reader's method gate then drops it
            r.boy_probe_eligible,
            r.moy_probe_eligible,
            r.boy_composite,
            r.moy_composite,
            r.eoy_composite,
            r.overall_probe_eligible,
            r.overall_aimline_composite_level,

            case
                when p.aimline_status = 'At or Above'
                then 1
                when p.aimline_status = 'Below'
                then 0
            end as met_measure_standard_goal,

        from {{ ref("int_amplify__mclass__pm_student_summary") }} as p
        left join
            {{ ref("int_assessments__dibels_benchmark_student_summary") }} as r
            on p.academic_year = r.academic_year
            and p.region = r.region
            and p.student_primary_id = r.student_number
            -- probes count at the grade of the Benchmark sitting kept
            and p.assessment_grade = r.assessment_grade
            and p.pm_period = r.matching_season
            and r.rn_pm_eligibility = 1
            -- EOY opens no PM season
            and r.period != 'EOY'
        -- After EOY, and years with no PM rounds, match no window
        left join
            pm_round_windows as w
            on p.academic_year = w.academic_year
            and p.region = w.region
            and p.assessment_grade_int = w.grade
            and p.pm_period = w.admin_season
            and p.device_date between w.start_date and w.end_date
    ),

    max_score as (
        select
            *,

            -- a student's best score for a measure in a round, the later probe
            -- winning a same-day tie and the higher probe number a same-score
            -- same-day tie. academic_year is load-bearing: round numbers restart
            -- every year.
            row_number() over (
                partition by
                    academic_year,
                    student_number,
                    `period`,
                    assessment_grade_int,
                    round_number,
                    measure_standard
                order by
                    measure_standard_score desc, client_date desc, probe_number desc
            ) as rn_highest,

        from pm_scores
    ),

    benchmark_latest as (
        select
            *,

            -- the latest sitting of each measure in a student's year; the
            -- score breaks a same-day tie
            row_number() over (
                partition by
                    _dbt_source_project, student_number, academic_year, measure_standard
                order by client_date desc, measure_standard_score desc
            )
            = 1 as is_latest_in_year,

            -- the student's level on this measure in the year's BOY and MOY
            -- windows; null when that window has no sitting
            max(if(`period` = 'BOY', measure_standard_level_int, null)) over (
                partition by
                    _dbt_source_project, student_number, academic_year, measure_standard
            ) as boy_level_int,

            max(if(`period` = 'MOY', measure_standard_level_int, null)) over (
                partition by
                    _dbt_source_project, student_number, academic_year, measure_standard
            ) as moy_level_int,
        from {{ ref("int_assessments__dibels_benchmark_student_summary") }}
    )

select
    academic_year,
    region,
    student_number,
    assessment_type,
    assessment_grade,
    assessment_grade_int,
    `period`,
    round_number,
    month_round,
    start_date,
    end_date,
    matching_season,
    client_date,
    sync_date,
    _dbt_source_project,
    measure_name,
    measure_name_code,
    measure_standard,
    measure_standard_score,
    measure_standard_level,
    measure_standard_level_int,
    measure_percentile,
    measure_semester_growth,
    measure_year_growth,

    -- PM-only columns, carried as nulls so the union lines up. Typed, because a
    -- bare null infers as INT64 and collides with the PM branch on score_change.
    cast(null as int64) as probe_number,
    cast(null as int64) as total_number_of_probes,
    cast(null as numeric) as score_change,
    cast(null as string) as aimline_status,
    cast(null as numeric) as aimline_season_student_goal,
    cast(null as numeric) as aimline_value_by_date,
    cast(null as int64) as met_measure_standard_goal,

    boy_probe_eligible,
    moy_probe_eligible,
    boy_composite,
    moy_composite,
    eoy_composite,

    model_type,

    benchmark_goal_season,
    aggregated_measure_standard_level,
    foundation_measure_standard_level,
    overall_probe_eligible,

    -- PM-only
    cast(null as string) as overall_aimline_composite_level,

    is_latest_in_year,

    -- PM-only
    cast(null as int64) as rn_highest,

    false as is_internal_gate_probe,

    actual_row_count,

    if(
        `period` != 'BOY', measure_standard_level_int - boy_level_int, null
    ) as measure_standard_level_change_since_boy,

    case
        `period`
        when 'MOY'
        then measure_standard_level_int - boy_level_int
        when 'EOY'
        then measure_standard_level_int - moy_level_int
    end as measure_standard_level_change_since_prior_period,

from benchmark_latest

union all

select
    academic_year,
    region,
    student_number,

    'PM' as assessment_type,

    assessment_grade,
    assessment_grade_int,
    `period`,
    round_number,
    month_round,
    `start_date`,
    end_date,
    matching_season,
    client_date,
    sync_date,
    _dbt_source_project,
    measure_name,
    measure_name_code,
    measure_standard,
    measure_standard_score,

    -- Benchmark-only concepts. PM carries no level, percentile or growth
    -- classification.
    'NA' as measure_standard_level,

    cast(null as int64) as measure_standard_level_int,
    cast(null as float64) as measure_percentile,

    'NA' as measure_semester_growth,
    'NA' as measure_year_growth,

    probe_number,
    total_number_of_probes,
    score_change,
    aimline_status,
    aimline_season_student_goal,
    aimline_value_by_date,
    met_measure_standard_goal,
    boy_probe_eligible,
    moy_probe_eligible,
    boy_composite,
    moy_composite,
    eoy_composite,

    'PM' as model_type,
    'NA' as benchmark_goal_season,

    -- Benchmark-only
    cast(null as string) as aggregated_measure_standard_level,
    cast(null as string) as foundation_measure_standard_level,

    -- UNION ALL binds by position and these are all STRING, so a misplacement
    -- is accepted silently rather than failing on type
    overall_probe_eligible,
    overall_aimline_composite_level,

    -- benchmark-only
    cast(null as bool) as is_latest_in_year,

    rn_highest,

    rn_highest = 1
    and coalesce(overall_probe_eligible = 'Yes', false) as is_internal_gate_probe,

    -- tested measures per round are counted per method, by the participation
    -- roster
    cast(null as int64) as actual_row_count,

    -- benchmark-only
    cast(null as int64) as measure_standard_level_change_since_boy,
    cast(null as int64) as measure_standard_level_change_since_prior_period,

from max_score
