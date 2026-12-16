with
    subjects as (
        select
            discipline,

            case
                discipline when 'ELA' then 'Text Study' when 'Math' then 'Mathematics'
            end as illuminate_subject_area,

            case
                discipline when 'ELA' then 'Reading' when 'Math' then 'Math'
            end as bucket_subject,
        from unnest(['ELA', 'Math']) as discipline
    ),

    fte_survey_availability as (
        select
            academic_year,

            countif(survey_2 is not null) > 0 as has_fte2_data,
            countif(survey_3 is not null) > 0 as has_fte3_data,
        from {{ ref("int_fldoe__fte_pivot") }}
        group by academic_year
    ),

    prior_year as (
        select
            es.student_number,
            es.academic_year,
            es.grade_level,
            es._dbt_source_project,

            sj.discipline,
            sj.illuminate_subject_area,
            sj.bucket_subject,

            py.state_student_id as prior_year_state_student_id,
            py.test_grade as prior_year_test_grade,
            py.raw_subject as prior_year_raw_subject,
            py.aggregated_proficiency as prior_year_aggregated_proficiency,
            py.performance_level_label as prior_year_performance_level_label,
            py.performance_level as prior_year_performance_level,

            cast(py.scale_score as int64) as prior_year_scale_score,

            -- for Florida the annual state test is FAST PM3
            coalesce(py.score_source = 'state_fl', false) as has_prior_year_fast,

            case
                when fa.has_fte3_data
                then fte.survey_2 is not null and fte.survey_3 is not null
                when fa.has_fte2_data
                then fte.survey_2 is not null
                else ss.enroll_status = 0
            end as is_valid_dynamic,
        from {{ ref("int_students__enrollment_stints") }} as es
        cross join subjects as sj
        left join
            {{ ref("int_students__students") }} as ss
            on es.student_number = ss.student_number
            and es._dbt_source_project = ss._dbt_source_project
        left join
            {{ ref("int_assessments__state_scores") }} as py
            on ss.state_test_student_id = py.state_student_id
            and es.academic_year = py.benchmark_academic_year
            and es._dbt_source_project = py._dbt_source_project
            and sj.illuminate_subject_area = py.illuminate_subject_area
            and py.is_annual_state_test
        left join fte_survey_availability as fa on es.academic_year = fa.academic_year
        left join
            {{ ref("int_fldoe__fte_pivot") }} as fte
            on ss.state_studentnumber = fte.student_id
            and es.academic_year = fte.academic_year
            and es._dbt_source_project = fte._dbt_source_project
        -- grade 99 marks a graduate placeholder row, not an enrollment
        where es.rn_year = 1 and es.grade_level != 99
    ),

    -- the FAST ranks: rows without a FAST score fall in their own partition
    -- and are nulled in the final select
    ranked as (
        select
            *,

            round(
                rank() over (
                    partition by
                        has_prior_year_fast,
                        academic_year,
                        prior_year_test_grade,
                        prior_year_raw_subject
                    order by prior_year_scale_score asc
                ) / count(*) over (
                    partition by
                        has_prior_year_fast,
                        academic_year,
                        prior_year_test_grade,
                        prior_year_raw_subject
                ),
                4
            ) as fast_percentile_rank,

            round(
                rank() over (
                    partition by
                        has_prior_year_fast,
                        academic_year,
                        prior_year_test_grade,
                        prior_year_raw_subject,
                        is_valid_dynamic
                    order by prior_year_scale_score asc
                ) / count(*) over (
                    partition by
                        has_prior_year_fast,
                        academic_year,
                        prior_year_test_grade,
                        prior_year_raw_subject,
                        is_valid_dynamic
                ),
                4
            ) as fast_validity_group_percentile_rank,
        from prior_year
    )

select
    student_number,
    academic_year,
    grade_level,
    _dbt_source_project,
    discipline,
    illuminate_subject_area,
    bucket_subject,
    prior_year_state_student_id,
    prior_year_test_grade,
    prior_year_raw_subject,
    prior_year_aggregated_proficiency,
    prior_year_performance_level_label,
    prior_year_performance_level,
    prior_year_scale_score,
    has_prior_year_fast,

    if(has_prior_year_fast, is_valid_dynamic, null) as is_valid_dynamic,
    if(has_prior_year_fast, fast_percentile_rank, null) as fast_percentile_rank,

    if(
        has_prior_year_fast and is_valid_dynamic,
        fast_validity_group_percentile_rank,
        null
    ) as fast_dynamic_percentile_rank,
from ranked
