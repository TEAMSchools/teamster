with
    dibels_pm_probes as (
        select
            _dbt_source_project,
            student_number,
            academic_year,
            client_date,
            measure_standard,
            measure_name,
            measure_name_code,
            measure_standard_score,

            {{ dibels_pm_round_label("`period`", "round_number") }} as round_label,
        from {{ ref("int_assessments__dibels_all_assessments") }}
        -- a probe with no kept Benchmark sitting at its grade counts under
        -- neither method
        where
            assessment_type = 'PM'
            and rn_highest = 1
            and round_number is not null
            and overall_aimline_composite_level is not null
    ),

    dibels_pm_sat as (
        select
            academic_year,
            student_number,
            _dbt_source_project,
            model_type,
            expected_round_label,
            expected_measure_standard,
            expected_measure_name_code,
            client_date,
            met_measure_standard_goal,
            met_measure_name_code_goal,
            met_pm_round_overall_criteria,
            met_admin_benchmark_goal,
            missed_aimline_consecutive,
            goal,
            aimline_round_category,
            aimline_season_student_goal,
            aimline_category,
            measure_name_code_benchmark_status,
            measure_name_code_aimline_benchmark_status,
            round_benchmark_status,
            completed_test_round,
            rn_measure_name_code,
            rn_round,
        from {{ ref("int_assessments__dibels_pm_expected") }}
        where client_date is not null
    ),

    dibels_pm_codes as (
        select
            _dbt_source_project,
            student_number,
            academic_year,
            round_label,
            measure_name_code,

            max(client_date) as test_date,
        from dibels_pm_probes
        group by
            _dbt_source_project,
            student_number,
            academic_year,
            round_label,
            measure_name_code
    ),

    dibels_pm_rounds as (
        select
            _dbt_source_project,
            student_number,
            academic_year,
            round_label,

            max(client_date) as test_date,
        from dibels_pm_probes
        group by _dbt_source_project, student_number, academic_year, round_label
    ),

    unioned as (
        select
            _dbt_source_project,
            student_id as student_number,
            academic_year_int as academic_year,
            test_round as administration_period,
            completion_date as test_date,
            completion_date as assessment_date,
            `subject` as raw_subject,
            `subject` as module_code,
            discipline,

            cast(overall_scale_score as numeric) as scale_score,
            cast(percentile as numeric) as national_percentile,

            overall_relative_placement as proficiency_level,
            overall_relative_placement_int as proficiency_level_int,

            overall_relative_placement_int >= 4 as is_mastery,

            is_proficient,

            'overall' as response_type,

            cast(null as string) as response_type_code,
            cast(null as string) as response_type_description,

            rn_subj_day,
            rn_subj_round,

            cast(null as bool) as is_latest_in_year,
            cast(null as string) as assessment_id,

            cast(null as int64) as proficiency_level_change_since_first_period,
            cast(null as int64) as proficiency_level_change_since_second_period,
            cast(null as string) as vendor_growth_rating_since_prior_period,
            cast(null as string) as vendor_growth_rating_since_first_period,

            rn_subj_day = 1
            and _dbt_source_project is not null
            and completion_date is not null
            and overall_scale_score is not null as is_reportable_score,

            'iready' as score_source,
            'iready' as source_system,

            cast(null as string) as test_type,

            cast(null as bool) as is_aimline_met,
            cast(null as numeric) as aimline_score_goal,
            cast(null as bool) as is_padded_benchmark_met,
            cast(null as bool) as is_next_benchmark_met,
            cast(null as bool) as is_two_rounds_below_aimline,
            cast(null as bool) as is_round_complete,
            cast(null as numeric) as aimline_season_score_goal,
            cast(null as string) as aimline_category,
        from {{ ref("int_assessments__iready_diagnostic_results") }}

        union all

        select
            _dbt_source_project,
            student_display_id as student_number,
            academic_year,
            screening_period_window_name as administration_period,
            completed_date_value as test_date,
            completed_date_value as assessment_date,
            _dagster_partition_subject as raw_subject,
            star_subject as module_code,

            cast(null as string) as discipline,
            cast(unified_score as numeric) as scale_score,
            cast(percentile_rank as numeric) as national_percentile,

            state_benchmark_category_name as proficiency_level,

            cast(null as int64) as proficiency_level_int,

            state_benchmark_proficient = 'Yes' as is_mastery,

            cast(null as bool) as is_proficient,

            'overall' as response_type,

            cast(null as string) as response_type_code,
            cast(null as string) as response_type_description,
            cast(null as int64) as rn_subj_day,
            cast(null as int64) as rn_subj_round,
            cast(null as bool) as is_latest_in_year,

            assessment_id,

            cast(null as int64) as proficiency_level_change_since_first_period,
            cast(null as int64) as proficiency_level_change_since_second_period,
            cast(null as string) as vendor_growth_rating_since_prior_period,
            cast(null as string) as vendor_growth_rating_since_first_period,

            completed_date_value is not null
            and unified_score is not null
            and _dbt_source_project is not null as is_reportable_score,

            'star' as score_source,
            'renlearn' as source_system,

            cast(null as string) as test_type,

            cast(null as bool) as is_aimline_met,
            cast(null as numeric) as aimline_score_goal,
            cast(null as bool) as is_padded_benchmark_met,
            cast(null as bool) as is_next_benchmark_met,
            cast(null as bool) as is_two_rounds_below_aimline,
            cast(null as bool) as is_round_complete,
            cast(null as numeric) as aimline_season_score_goal,
            cast(null as string) as aimline_category,
        from {{ ref("stg_renlearn__star") }}

        union all

        select
            _dbt_source_project,
            student_number,
            academic_year,
            `period` as administration_period,
            client_date as test_date,

            -- Amplify sends a sitting with no Composite undated
            coalesce(client_date, end_date) as assessment_date,

            'DIBELS' as raw_subject,
            'Composite' as module_code,

            cast(null as string) as discipline,
            cast(measure_standard_score as numeric) as scale_score,
            cast(measure_percentile as numeric) as national_percentile,

            measure_standard_level as proficiency_level,
            measure_standard_level_int as proficiency_level_int,

            measure_standard_level_int >= 3 as is_mastery,

            aggregated_measure_standard_level = 'At/Above' as is_proficient,

            if(measure_standard = 'Composite', 'overall', 'standard') as response_type,

            case
                when measure_standard != 'Composite' then measure_standard
            end as response_type_code,

            case
                when measure_standard != 'Composite' then measure_name
            end as response_type_description,

            cast(null as int64) as rn_subj_day,
            cast(null as int64) as rn_subj_round,

            is_latest_in_year,

            cast(null as string) as assessment_id,

            measure_standard_level_change_since_boy
            as proficiency_level_change_since_first_period,
            measure_standard_level_change_since_moy
            as proficiency_level_change_since_second_period,
            measure_semester_growth as vendor_growth_rating_since_prior_period,
            measure_year_growth as vendor_growth_rating_since_first_period,

            coalesce(client_date, end_date) is not null as is_reportable_score,

            'dibels' as score_source,
            'amplify' as source_system,
            -- DIBELS test_type, an administration key input: keep in step across models
            'Benchmark' as test_type,

            cast(null as bool) as is_aimline_met,
            cast(null as numeric) as aimline_score_goal,
            cast(null as bool) as is_padded_benchmark_met,
            cast(null as bool) as is_next_benchmark_met,
            cast(null as bool) as is_two_rounds_below_aimline,
            cast(null as bool) as is_round_complete,
            cast(null as numeric) as aimline_season_score_goal,
            cast(null as string) as aimline_category,
        from {{ ref("int_assessments__dibels_all_assessments") }}
        where assessment_type = 'Benchmark'

        union all

        select
            p._dbt_source_project,
            p.student_number,
            p.academic_year,
            p.round_label as administration_period,
            p.client_date as test_date,
            p.client_date as assessment_date,

            'DIBELS' as raw_subject,
            'Composite' as module_code,

            cast(null as string) as discipline,
            cast(p.measure_standard_score as numeric) as scale_score,
            cast(null as numeric) as national_percentile,
            cast(null as string) as proficiency_level,
            cast(null as int64) as proficiency_level_int,

            i.met_measure_standard_goal = 1 as is_mastery,

            cast(null as bool) as is_proficient,

            'standard' as response_type,

            p.measure_standard as response_type_code,
            p.measure_name as response_type_description,

            cast(null as int64) as rn_subj_day,
            cast(null as int64) as rn_subj_round,
            cast(null as bool) as is_latest_in_year,
            cast(null as string) as assessment_id,
            cast(null as int64) as proficiency_level_change_since_first_period,
            cast(null as int64) as proficiency_level_change_since_second_period,
            cast(null as string) as vendor_growth_rating_since_prior_period,
            cast(null as string) as vendor_growth_rating_since_first_period,

            true as is_reportable_score,

            'dibels_pm' as score_source,
            'amplify' as source_system,
            'Progress Monitoring' as test_type,

            a.met_measure_standard_goal = 1 as is_aimline_met,

            cast(a.goal as numeric) as aimline_score_goal,

            i.met_admin_benchmark_goal = 1 as is_padded_benchmark_met,
            a.met_admin_benchmark_goal = 1 as is_next_benchmark_met,
            a.missed_aimline_consecutive = 1 as is_two_rounds_below_aimline,

            cast(null as bool) as is_round_complete,
            cast(a.aimline_season_student_goal as numeric) as aimline_season_score_goal,

            a.aimline_category,
        from dibels_pm_probes as p
        left join
            dibels_pm_sat as i
            on p.academic_year = i.academic_year
            and p.student_number = i.student_number
            and p._dbt_source_project = i._dbt_source_project
            and p.round_label = i.expected_round_label
            and p.measure_standard = i.expected_measure_standard
            and p.client_date = i.client_date
            and i.model_type = 'Internal'
        left join
            dibels_pm_sat as a
            on p.academic_year = a.academic_year
            and p.student_number = a.student_number
            and p._dbt_source_project = a._dbt_source_project
            and p.round_label = a.expected_round_label
            and p.measure_standard = a.expected_measure_standard
            and p.client_date = a.client_date
            and a.model_type = 'Aimline'

        union all

        select
            p._dbt_source_project,
            p.student_number,
            p.academic_year,
            p.round_label as administration_period,
            p.test_date,
            p.test_date as assessment_date,

            'DIBELS' as raw_subject,
            'Composite' as module_code,

            cast(null as string) as discipline,
            cast(null as numeric) as scale_score,
            cast(null as numeric) as national_percentile,
            cast(null as string) as proficiency_level,
            cast(null as int64) as proficiency_level_int,

            i.met_measure_name_code_goal = 1 as is_mastery,

            cast(null as bool) as is_proficient,

            'group' as response_type,

            p.measure_name_code as response_type_code,
            p.measure_name_code as response_type_description,

            cast(null as int64) as rn_subj_day,
            cast(null as int64) as rn_subj_round,
            cast(null as bool) as is_latest_in_year,
            cast(null as string) as assessment_id,
            cast(null as int64) as proficiency_level_change_since_first_period,
            cast(null as int64) as proficiency_level_change_since_second_period,
            cast(null as string) as vendor_growth_rating_since_prior_period,
            cast(null as string) as vendor_growth_rating_since_first_period,

            true as is_reportable_score,

            'dibels_pm' as score_source,
            'amplify' as source_system,
            'Progress Monitoring' as test_type,

            a.met_measure_name_code_goal = 1 as is_aimline_met,

            cast(null as numeric) as aimline_score_goal,

            case
                i.measure_name_code_benchmark_status
                when 'Met Benchmark'
                then true
                when 'Did Not Meet Benchmark'
                then false
            end as is_padded_benchmark_met,

            case
                a.measure_name_code_benchmark_status
                when 'Met Benchmark'
                then true
                when 'Did Not Meet Benchmark'
                then false
            end as is_next_benchmark_met,

            cast(null as bool) as is_two_rounds_below_aimline,
            cast(null as bool) as is_round_complete,
            cast(null as numeric) as aimline_season_score_goal,

            a.measure_name_code_aimline_benchmark_status as aimline_category,
        from dibels_pm_codes as p
        left join
            dibels_pm_sat as i
            on p.academic_year = i.academic_year
            and p.student_number = i.student_number
            and p._dbt_source_project = i._dbt_source_project
            and p.round_label = i.expected_round_label
            and p.measure_name_code = i.expected_measure_name_code
            and i.model_type = 'Internal'
            and i.rn_measure_name_code = 1
        left join
            dibels_pm_sat as a
            on p.academic_year = a.academic_year
            and p.student_number = a.student_number
            and p._dbt_source_project = a._dbt_source_project
            and p.round_label = a.expected_round_label
            and p.measure_name_code = a.expected_measure_name_code
            and a.model_type = 'Aimline'
            and a.rn_measure_name_code = 1

        union all

        select
            p._dbt_source_project,
            p.student_number,
            p.academic_year,
            p.round_label as administration_period,
            p.test_date,
            p.test_date as assessment_date,

            'DIBELS' as raw_subject,
            'Composite' as module_code,

            cast(null as string) as discipline,
            cast(null as numeric) as scale_score,
            cast(null as numeric) as national_percentile,
            cast(null as string) as proficiency_level,
            cast(null as int64) as proficiency_level_int,

            i.met_pm_round_overall_criteria = 1 as is_mastery,

            cast(null as bool) as is_proficient,

            'overall' as response_type,

            cast(null as string) as response_type_code,
            cast(null as string) as response_type_description,

            cast(null as int64) as rn_subj_day,
            cast(null as int64) as rn_subj_round,
            cast(null as bool) as is_latest_in_year,
            cast(null as string) as assessment_id,
            cast(null as int64) as proficiency_level_change_since_first_period,
            cast(null as int64) as proficiency_level_change_since_second_period,
            cast(null as string) as vendor_growth_rating_since_prior_period,
            cast(null as string) as vendor_growth_rating_since_first_period,

            true as is_reportable_score,

            'dibels_pm' as score_source,
            'amplify' as source_system,
            'Progress Monitoring' as test_type,

            a.met_pm_round_overall_criteria = 1 as is_aimline_met,

            cast(null as numeric) as aimline_score_goal,

            case
                i.round_benchmark_status
                when 'Met Benchmark'
                then true
                when 'Did Not Meet Benchmark'
                then false
            end as is_padded_benchmark_met,

            case
                a.round_benchmark_status
                when 'Met Benchmark'
                then true
                when 'Did Not Meet Benchmark'
                then false
            end as is_next_benchmark_met,

            cast(null as bool) as is_two_rounds_below_aimline,

            -- both methods agree on completion wherever both cover the round; a
            -- round sat with no expected measure is not complete
            coalesce(
                i.completed_test_round, a.completed_test_round, false
            ) as is_round_complete,

            cast(null as numeric) as aimline_season_score_goal,

            a.aimline_round_category as aimline_category,
        from dibels_pm_rounds as p
        left join
            dibels_pm_sat as i
            on p.academic_year = i.academic_year
            and p.student_number = i.student_number
            and p._dbt_source_project = i._dbt_source_project
            and p.round_label = i.expected_round_label
            and i.model_type = 'Internal'
            and i.rn_round = 1
        left join
            dibels_pm_sat as a
            on p.academic_year = a.academic_year
            and p.student_number = a.student_number
            and p._dbt_source_project = a._dbt_source_project
            and p.round_label = a.expected_round_label
            and a.model_type = 'Aimline'
            and a.rn_round = 1
    )

select
    u.score_source,
    u.source_system,
    u.test_type,
    u._dbt_source_project,
    u.student_number,
    u.academic_year,
    u.administration_period,
    u.test_date,
    u.assessment_date,
    u.raw_subject,
    u.module_code,
    u.discipline,
    u.scale_score,
    u.national_percentile,
    u.proficiency_level,
    u.proficiency_level_int,
    u.is_mastery,
    u.is_proficient,
    u.response_type,
    u.response_type_code,
    u.response_type_description,
    u.rn_subj_day,
    u.rn_subj_round,
    u.is_latest_in_year,
    u.assessment_id,
    u.proficiency_level_change_since_first_period,
    u.proficiency_level_change_since_second_period,
    u.vendor_growth_rating_since_prior_period,
    u.vendor_growth_rating_since_first_period,
    u.is_reportable_score,
    u.is_aimline_met,
    u.aimline_score_goal,
    u.is_padded_benchmark_met,
    u.is_next_benchmark_met,
    u.is_two_rounds_below_aimline,
    u.is_round_complete,
    u.aimline_season_score_goal,
    u.aimline_category,

    coalesce(x.illuminate_subject_area, u.raw_subject) as illuminate_subject_area,
from unioned as u
left join
    {{ ref("stg_google_sheets__assessments__vendor_subject_crosswalk") }} as x
    on u.source_system = x.source_system
    and u.raw_subject = x.raw_subject
