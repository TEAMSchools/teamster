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

    exemption_courses as (
        select
            _dbt_source_project,
            students_student_number as student_number,
            cc_academic_year as academic_year,

            true as is_magoosh,
            false as is_sipps,

            case
                sections_section_number
                when 'mgmath'
                then 'Math'
                when 'mgela'
                then 'ELA'
            end as discipline,

        from {{ ref("int_students__course_enrollments") }}
        where
            -- LOG300 is the study hall course; mgmath and mgela are its Magoosh
            -- sections
            courses_course_number = 'LOG300'
            and rn_course_number_year = 1
            and not is_dropped_section
            and sections_section_number in ('mgmath', 'mgela')

        union all

        select
            _dbt_source_project,
            students_student_number as student_number,
            cc_academic_year as academic_year,

            false as is_magoosh,
            true as is_sipps,

            d as discipline,

        from {{ ref("int_students__course_enrollments") }}
        cross join unnest(['ELA', 'Math']) as d
        where
            -- SEM01099G1 is the SIPPS foundational reading intervention course; it
            -- exempts both subjects
            courses_course_number = 'SEM01099G1'
            and rn_course_number_year = 1
            and not is_dropped_section
    ),

    exemptions as (
        select
            _dbt_source_project,
            student_number,
            academic_year,
            discipline,

            logical_or(is_magoosh) as is_magoosh,
            logical_or(is_sipps) as is_sipps,
        from exemption_courses
        group by _dbt_source_project, student_number, academic_year, discipline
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

            -- crosswalk key, null off FAST so NJ subjects of the same name miss
            if(py.score_source = 'state_fl', py.raw_subject, null) as fast_raw_subject,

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

    fast_sublevel as (
        select
            py.*,

            cw.sublevel_name as prior_year_fast_sublevel_name,
            cw.sublevel_number as prior_year_fast_sublevel_number,

            cw.sublevel_number + 1 as fast_growth_sublevel_number,
        from prior_year as py
        left join
            {{ ref("stg_google_sheets__iready__crosswalk") }} as cw
            on py.fast_raw_subject = cw.test_name
            and py.prior_year_test_grade = cw.grade_level
            and py.prior_year_scale_score between cw.scale_low and cw.scale_high
            and cw.source_system = 'FAST_NEW'
            and cw.destination_system = 'FL'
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
        from fast_sublevel
    )

select
    r.student_number,
    r.academic_year,
    r.grade_level,
    r._dbt_source_project,
    r.discipline,
    r.bucket_subject,
    r.prior_year_state_student_id,
    r.prior_year_test_grade,
    r.prior_year_raw_subject,
    r.prior_year_aggregated_proficiency,
    r.prior_year_performance_level_label,
    r.prior_year_performance_level,
    r.prior_year_scale_score,
    r.has_prior_year_fast,
    r.prior_year_fast_sublevel_name,
    r.prior_year_fast_sublevel_number,

    cg.scale_low as fast_scale_for_growth,

    cs.scale_low as prior_year_fast_sublevel_scale_low,

    coalesce(ie.is_magoosh, false) as is_magoosh,
    coalesce(ie.is_sipps, false) as is_sipps,

    if(r.has_prior_year_fast, r.fast_percentile_rank, null) as fast_percentile_rank,

    if(
        r.has_prior_year_fast and r.is_valid_dynamic,
        r.fast_validity_group_percentile_rank,
        null
    ) as fast_dynamic_percentile_rank,
from ranked as r
-- lowest scale of the next sublevel up, at the current grade
left join
    {{ ref("stg_google_sheets__iready__crosswalk") }} as cg
    on r.fast_raw_subject = cg.test_name
    and r.grade_level = cg.grade_level
    and r.fast_growth_sublevel_number = cg.sublevel_number
    and cg.source_system = 'FAST_NEW'
    and cg.destination_system = 'FL'
-- lowest scale of the prior-year sublevel, at the current grade
left join
    {{ ref("stg_google_sheets__iready__crosswalk") }} as cs
    on r.fast_raw_subject = cs.test_name
    and r.grade_level = cs.grade_level
    and r.prior_year_fast_sublevel_number = cs.sublevel_number
    and cs.source_system = 'FAST_NEW'
    and cs.destination_system = 'FL'
left join
    exemptions as ie
    on r.student_number = ie.student_number
    and r.academic_year = ie.academic_year
    and r._dbt_source_project = ie._dbt_source_project
    and r.discipline = ie.discipline
