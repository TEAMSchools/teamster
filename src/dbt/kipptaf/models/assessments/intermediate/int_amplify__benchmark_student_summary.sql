with
    data_farming as (
        select *, concat('kipp', lower(region)) as _dbt_source_project,
        from {{ source("amplify", "int_amplify__dds__data_farming_unpivot") }}
    ),

    -- two sittings in one window: the one at the student's SIS grade, then the
    -- latest
    sittings as (
        select
            bss.*,

            row_number() over (
                partition by
                    bss.academic_year, bss.student_primary_id, bss.benchmark_period
                order by
                    (bss.assessment_grade_int = enr.grade_level) desc,
                    bss.device_date desc,
                    bss.sync_date desc,
                    bss.assessment_grade desc
            ) as rn_sitting,
        from {{ ref("int_amplify__mclass__benchmark_student_summary") }} as bss
        left join
            {{ ref("int_students__student_enrollments") }} as enr
            on bss.student_primary_id = enr.student_number
            and bss.academic_year = enr.academic_year
            and bss._dbt_source_project = enr._dbt_source_project
            and enr.rn_year = 1
        where
            bss.enrollment_grade = bss.assessment_grade
            and bss.assessment_grade is not null
    ),

    assessments_scores as (
        select
            bss.academic_year,
            bss.region,
            bss.student_primary_id as student_number,
            bss.assessment_grade,
            bss.assessment_grade_int,
            bss.benchmark_period as `period`,
            bss.device_date as client_date,
            bss.sync_date,
            bss._dbt_source_project,

            u.measure_name,
            u.measure_name_code,
            u.measure_standard,
            u.measure_standard_score,
            u.measure_standard_level,
            u.measure_standard_level_int,
            u.measure_percentile,
            u.measure_semester_growth,
            u.measure_year_growth,

            e.assessment_type,
            e.round_number,
            e.month_round,
            e.start_date,
            e.end_date,
            e.matching_pm_season as matching_season,

        from sittings as bss
        inner join
            {{ ref("int_amplify__mclass__benchmark_student_summary_unpivot") }} as u
            on bss.student_primary_id = u.student_primary_id
            and bss.school_year = u.school_year
            and bss.benchmark_period = u.benchmark_period
            and bss.assessment_grade = u.assessment_grade
        inner join
            {{ ref("int_google_sheets__dibels_expected_assessments") }} as e
            on bss.academic_year = e.academic_year
            and bss.region = e.region
            and bss.assessment_grade_int = e.grade
            and bss.benchmark_period = e.admin_season
            and u.measure_standard = e.expected_measure_standard
            and e.assessment_type = 'Benchmark'
            and e.assessment_include is null
        where bss.rn_sitting = 1

        union all

        -- 7/8 benchmark scores SY24 only
        select
            df.academic_year,
            df.region,
            df.student_id as student_number,
            df.assessment_grade,
            df.assessment_grade_int,

            df.period,
            df.`date` as client_date,
            df.`date` as sync_date,
            df._dbt_source_project,

            df.measure_name,
            df.measure_name_code,
            df.measure_standard,
            df.measure_standard_score,
            df.measure_standard_level,
            df.measure_standard_level_int,
            df.measure_percentile,

            null as measure_semester_growth,
            null as measure_year_growth,

            e.assessment_type,
            e.round_number,
            e.month_round,
            e.start_date,
            e.end_date,
            e.matching_pm_season as matching_season,

        from data_farming as df
        inner join
            {{ ref("int_google_sheets__dibels_expected_assessments") }} as e
            on df.academic_year = e.academic_year
            and df.region = e.region
            and df.assessment_grade_int = e.grade
            and df.period = e.admin_season
            and df.measure_standard = e.expected_measure_standard
            and e.assessment_type = 'Benchmark'
            and e.assessment_include is null
    ),

    composite_only as (
        select academic_year, student_number, `period`, measure_standard_level,
        from assessments_scores
        where measure_standard = 'Composite'
    ),

    composite_by_window as (
        select *,
        from
            composite_only
            pivot (max(measure_standard_level) for `period` in ('BOY', 'MOY', 'EOY'))
    ),

    probe_eligible_tag as (
        select
            s.*,

            coalesce(c.boy, 'No data') as boy_composite,
            coalesce(c.moy, 'No data') as moy_composite,
            coalesce(c.eoy, 'No data') as eoy_composite,

            if(
                c.boy in ('Below Benchmark', 'Well Below Benchmark'), 'Yes', 'No'
            ) as boy_probe_eligible,

            if(
                c.moy in ('Below Benchmark', 'Well Below Benchmark'), 'Yes', 'No'
            ) as moy_probe_eligible,

        from assessments_scores as s
        left join
            composite_by_window as c
            on s.academic_year = c.academic_year
            and s.student_number = c.student_number
    ),

    custom_composite_labels as (
        select
            *,

            'BM' as model_type,

            case
                period when 'BOY' then 'MOY' when 'MOY' then 'EOY'
            end as benchmark_goal_season,

            case
                when measure_standard_level_int >= 3
                then 'At/Above'
                when measure_standard_level_int <= 2
                then 'Below/Well Below'
            end as aggregated_measure_standard_level,

            case
                when measure_standard_level_int >= 3
                then 'At/Above'
                when measure_standard_level_int = 2
                then 'Below'
                when measure_standard_level_int = 1
                then 'Well Below'
            end as foundation_measure_standard_level,

            if(
                period = 'BOY',
                boy_probe_eligible,
                if(period = 'MOY', moy_probe_eligible, null)
            ) as overall_probe_eligible,

            if(
                period = 'BOY',
                boy_composite,
                if(period = 'MOY', moy_composite, 'No data')
            ) as overall_aimline_composite_level,

            count(*) over (
                partition by
                    academic_year,
                    region,
                    assessment_grade,
                    period,
                    round_number,
                    student_number
            ) as actual_row_count,

        from probe_eligible_tag
    )

select
    academic_year,
    region,
    student_number,
    assessment_grade,
    assessment_grade_int,
    `period`,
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
    assessment_type,
    round_number,
    month_round,
    start_date,
    end_date,
    matching_season,
    boy_composite,
    moy_composite,
    eoy_composite,
    boy_probe_eligible,
    moy_probe_eligible,
    model_type,
    benchmark_goal_season,
    aggregated_measure_standard_level,
    foundation_measure_standard_level,
    overall_probe_eligible,
    overall_aimline_composite_level,
    actual_row_count,

    -- one row per student per benchmark administration
    row_number() over (
        partition by academic_year, student_number, `period`
        order by (measure_standard = 'Composite') desc, measure_standard
    ) as rn_pm_eligibility,

    -- one row per student per measure per year: the latest sitting
    row_number() over (
        partition by academic_year, student_number, measure_standard
        order by client_date desc, round_number desc
    ) as rn_measure_year,

from custom_composite_labels
