with
    illuminate_administrations as (
        select
            subject_area,
            scope,
            module_code,
            module_type,
            administered_date,
            grade_level,
            title,

            source as assessment_type,
            canonical_assessment_id as source_assessment_id,
            academic_year_clean as academic_year,

            true as is_internal_assessment,
            'enrollment' as assessment_scope,
            'internal' as assessment_family,

            cast(null as string) as administration_period,
            cast(null as string) as test_type,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as string) as bucket_subject,
            cast(null as int64) as rn_title,

            concat('kipp', lower(region)) as _dbt_source_project,
        from {{ ref("int_assessments__assessments_canonical") }}
        cross join unnest(regions_array) as region
    ),

    -- grain projection, not dup-masking
    state_nj_administrations as (
        select distinct
            assessment_type,
            assessment_name as title,
            subject_area,
            discipline as scope,
            module_code,
            test_grade as grade_level,
            academic_year,
            administration_period,
            _dbt_source_project,

            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'state' as assessment_family,

            cast(null as date) as administered_date,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as test_type,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as int64) as rn_title,

            case
                discipline when 'ELA' then 'Reading' when 'Math' then 'Math'
            end as bucket_subject,
        from {{ ref("int_assessments__state_nj_scores") }}
        where scale_score is not null
    ),

    -- grain projection, not dup-masking
    state_fl_administrations as (
        select distinct
            assessment_type,
            assessment_name as title,
            assessment_subject as subject_area,
            discipline as scope,
            test_code as module_code,
            academic_year,
            administration_window as administration_period,
            _dbt_source_project,
            grade_level,

            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'state' as assessment_family,

            cast(null as date) as administered_date,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as test_type,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as int64) as rn_title,

            case
                discipline when 'ELA' then 'Reading' when 'Math' then 'Math'
            end as bucket_subject,
        from {{ ref("int_fldoe__all_assessments") }}
        where scale_score is not null
    ),

    -- grain projection, not dup-masking
    iready_administrations as (
        select distinct
            subject as subject_area,
            subject as module_code,
            subject as bucket_subject,
            academic_year_int as academic_year,
            test_round as administration_period,
            _dbt_source_project,

            'iready' as assessment_type,
            'i-Ready Diagnostic' as title,
            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'vendor_diagnostic' as assessment_family,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as test_type,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as int64) as rn_title,

            if(subject = 'Math', 'Math', 'ELA') as scope,
        from {{ ref("int_assessments__iready_diagnostic_results") }}
        where overall_scale_score is not null and _dbt_source_project is not null
    ),

    -- grain projection, not dup-masking
    star_administrations as (
        select distinct
            star_subject as subject_area,
            star_subject as module_code,
            academic_year,
            screening_period_window_name as administration_period,
            _dbt_source_project,

            'star' as assessment_type,
            'STAR' as title,
            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'vendor_diagnostic' as assessment_family,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as test_type,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as int64) as rn_title,

            if(star_subject = 'Math', 'Math', 'ELA') as scope,
            if(star_subject = 'Math', 'Math', 'Reading') as bucket_subject,
        from {{ ref("stg_renlearn__star") }}
        where
            completed_date_value is not null
            and unified_score is not null
            and _dbt_source_project is not null
    ),

    -- grain projection, not dup-masking
    dibels_windows as (
        select academic_year, `period` as administration_period, _dbt_source_project,
        from {{ ref("int_assessments__dibels_all_assessments") }}
        where assessment_type = 'Benchmark' and measure_standard = 'Composite'

        union distinct

        select
            academic_year, expected_test as administration_period, _dbt_source_project,
        from {{ ref("int_assessments__benchmark_expected_tests") }}
    ),

    dibels_window_dates as (
        select
            academic_year,
            _dbt_source_project,
            expected_test as administration_period,

            min(expected_start_date) as window_start_date,
            max(expected_end_date) as window_end_date,
        from {{ ref("int_assessments__benchmark_expected_tests") }}
        group by academic_year, _dbt_source_project, expected_test
    ),

    dibels_administrations as (
        select
            w.academic_year,
            w.administration_period,
            w._dbt_source_project,

            d.window_start_date,
            d.window_end_date,

            'Composite' as module_code,
            'Reading' as subject_area,
            'dibels' as assessment_type,
            'DIBELS' as title,
            'ELA' as scope,
            'Reading' as bucket_subject,
            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'vendor_diagnostic' as assessment_family,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as int64) as rn_title,

            -- DIBELS test_type, a key input: keep in step across models
            'Benchmark' as test_type,
        from dibels_windows as w
        -- a window with scores but no expectations has no dates
        left join
            dibels_window_dates as d
            on w.academic_year = d.academic_year
            and w.administration_period = d.administration_period
            and w._dbt_source_project = d._dbt_source_project
    ),

    dibels_pm_administrations as (
        select
            academic_year,
            expected_round_label as administration_period,
            _dbt_source_project,

            'Composite' as module_code,
            'Reading' as subject_area,
            'dibels' as assessment_type,
            'DIBELS' as title,
            'ELA' as scope,
            'Reading' as bucket_subject,
            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'vendor_diagnostic' as assessment_family,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as int64) as rn_title,

            -- DIBELS test_type, a key input: keep in step across models
            'Progress Monitoring' as test_type,

            min(expected_start_date) as window_start_date,
            max(expected_end_date) as window_end_date,
        from {{ ref("int_assessments__dibels_pm_expected") }}
        group by academic_year, expected_round_label, _dbt_source_project
    ),

    -- grain projection, not dup-masking
    college_administrations as (
        select distinct
            scope,
            subject_area,
            score_type as module_code,
            test_date as administered_date,
            academic_year,
            administration_round as administration_period,
            aligned_subject as combined_academic_subject,
            aligned_subject_area as aligned_academic_subject,
            course_discipline as credit_category,

            'college' as assessment_type,
            scope as title,
            false as is_internal_assessment,
            'student' as assessment_scope,
            'college' as assessment_family,

            cast(null as int64) as grade_level,
            cast(null as string) as _dbt_source_project,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as module_type,
            cast(null as int64) as rn_title,

            'Official' as test_type,

            case
                course_discipline when 'ENG' then 'Reading' when 'MATH' then 'Math'
            end as bucket_subject,
        from {{ ref("int_assessments__college_assessment") }}
    ),

    -- grain projection, not dup-masking
    practice_administrations as (
        select distinct
            scope,
            subject_area,
            academic_year,
            module_code,

            scope as title,
            test_date as administered_date,
            administration_round as administration_period,

            'college' as assessment_type,
            'Practice' as test_type,
            false as is_internal_assessment,
            'student' as assessment_scope,
            'college' as assessment_family,

            cast(null as string) as _dbt_source_project,
            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as int64) as rn_title,

            case
                when subject_area in ('EBRW', 'English', 'Reading')
                then 'Reading'
                when subject_area = 'Math'
                then 'Math'
            end as bucket_subject,
        from {{ ref("int_assessments__college_assessment_practice") }}
    ),

    -- grain projection, not dup-masking
    ap_administrations as (
        select distinct
            title,
            academic_year,
            rn_exam_code_title as rn_title,

            test_subject as subject_area,
            ps_ap_course_subject_code as module_code,

            'ap' as assessment_type,
            'AP' as scope,
            false as is_internal_assessment,
            'student' as assessment_scope,
            'ap' as assessment_family,

            cast(null as date) as administered_date,
            cast(null as int64) as grade_level,
            cast(null as string) as _dbt_source_project,
            cast(null as int64) as source_assessment_id,
            cast(null as date) as window_start_date,
            cast(null as date) as window_end_date,
            cast(null as string) as administration_period,
            cast(null as string) as test_type,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as string) as bucket_subject,
        from {{ ref("int_assessments__ap_assessments") }}
    ),

    {%- set union_cols -%}
        assessment_type, title, subject_area, scope, module_code, module_type,
        grade_level, administered_date, academic_year, _dbt_source_project,
        source_assessment_id, administration_period, test_type,
        window_start_date, window_end_date, is_internal_assessment,
        assessment_scope, assessment_family, combined_academic_subject,
        aligned_academic_subject, credit_category, bucket_subject, rn_title
    {%- endset %}

    all_administrations as (
        select {{ union_cols }},
        from illuminate_administrations
        union all
        select {{ union_cols }},
        from state_nj_administrations
        union all
        select {{ union_cols }},
        from state_fl_administrations
        union all
        select {{ union_cols }},
        from iready_administrations
        union all
        select {{ union_cols }},
        from star_administrations
        union all
        select {{ union_cols }},
        from dibels_administrations
        union all
        select {{ union_cols }},
        from dibels_pm_administrations
        union all
        select {{ union_cols }},
        from college_administrations
        union all
        select {{ union_cols }},
        from practice_administrations
        union all
        select {{ union_cols }},
        from ap_administrations
    )

select
    assessment_type,
    title,
    subject_area,
    scope,
    module_code,
    module_type,
    grade_level,
    administered_date,
    academic_year,
    _dbt_source_project,
    source_assessment_id,
    administration_period,
    test_type,
    window_start_date,
    window_end_date,
    is_internal_assessment,
    assessment_scope,
    assessment_family,
    combined_academic_subject,
    aligned_academic_subject,
    credit_category,
    bucket_subject,

    -- internal assessments are member grain; dim_assessments reads members
    if(
        is_internal_assessment,
        null,
        row_number() over (
            partition by assessment_type, module_code, source_assessment_id, test_type
            order by
                rn_title asc,
                academic_year asc,
                administration_period asc,
                _dbt_source_project asc,
                administered_date asc
        )
    ) as rn_assessment,
from all_administrations
