with
    -- Member-grain: one row per actual Illuminate assessment_id. Bridge
    -- table `bridge_assessment_administration_members` maps each
    -- canonical-grain `dim_assessment_administrations` row to its member(s)
    -- via this dim's `assessment_key`.
    illuminate_assessments as (
        select
            m.assessment_id as source_assessment_id,
            m.title,
            m.subject_area,
            m.scope,
            m.module_code,
            m.module_type,
            m.is_internal_assessment,
            m.bucket_subject,
            m.source as assessment_type,

            'enrollment' as assessment_scope,
            'internal' as assessment_family,

            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as string) as test_type,

            m.grade_level_id - 1 as grade_level,
        from {{ ref("int_assessments__assessments_members") }} as m
        where m.is_internal_assessment
    ),

    -- grain projection, not dup-masking
    state_nj_assessments as (
        select distinct
            assessment_type,
            assessment_name as title,
            subject_area,
            discipline as scope,
            module_code,
            test_grade as grade_level,

            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'state' as assessment_family,

            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as string) as test_type,

            case
                discipline when 'ELA' then 'Reading' when 'Math' then 'Math'
            end as bucket_subject,
        from {{ ref("int_assessments__state_nj_scores") }}
        where scale_score is not null
    ),

    -- grain projection, not dup-masking
    state_fl_assessments as (
        select distinct
            assessment_type,
            assessment_name as title,
            assessment_subject as subject_area,
            discipline as scope,
            test_code as module_code,
            grade_level,

            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'state' as assessment_family,

            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as string) as test_type,

            case
                discipline when 'ELA' then 'Reading' when 'Math' then 'Math'
            end as bucket_subject,
        from {{ ref("int_fldoe__all_assessments") }}
        where scale_score is not null
    ),

    -- grain projection, not dup-masking
    iready_assessments as (
        select distinct
            subject as subject_area,
            subject as module_code,
            subject as bucket_subject,

            'iready' as assessment_type,
            'i-Ready Diagnostic' as title,
            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'vendor_diagnostic' as assessment_family,

            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as string) as test_type,

            if(subject = 'Math', 'Math', 'ELA') as scope,
        from {{ ref("int_iready__diagnostic_results") }}
        where overall_scale_score is not null
    ),

    -- grain projection, not dup-masking
    star_assessments as (
        select distinct
            star_subject as subject_area,
            star_subject as module_code,

            'star' as assessment_type,
            'STAR' as title,
            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'vendor_diagnostic' as assessment_family,

            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as string) as test_type,

            if(star_subject = 'Math', 'Math', 'ELA') as scope,
            if(star_subject = 'Math', 'Math', 'Reading') as bucket_subject,
        from {{ ref("stg_renlearn__star") }}
        where completed_date_value is not null and unified_score is not null
    ),

    -- grain projection, not dup-masking
    dibels_assessments as (
        select distinct
            measure_standard as module_code,

            'Reading' as subject_area,
            'dibels' as assessment_type,
            'DIBELS' as title,
            'ELA' as scope,
            'Reading' as bucket_subject,
            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'vendor_diagnostic' as assessment_family,

            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            -- DIBELS test_type, a key input: keep in step across models
            'Benchmark' as test_type,
        from {{ ref("int_assessments__dibels_all_assessments") }}
        where assessment_type = 'Benchmark' and measure_standard = 'Composite'
    ),

    -- DIBELS PM: 1 assessment for every round, whatever the measure
    dibels_pm_assessments as (
        select
            'Composite' as module_code,
            'Reading' as subject_area,
            'dibels' as assessment_type,
            'DIBELS' as title,
            'ELA' as scope,
            'Reading' as bucket_subject,
            false as is_internal_assessment,
            'enrollment' as assessment_scope,
            'vendor_diagnostic' as assessment_family,

            cast(null as int64) as grade_level,
            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            -- DIBELS test_type, a key input: keep in step across models
            'Progress Monitoring' as test_type,
    ),

    -- grain projection, not dup-masking
    college_assessments as (
        select distinct
            scope as title,
            subject_area,
            scope,
            score_type as module_code,

            aligned_subject as combined_academic_subject,
            aligned_subject_area as aligned_academic_subject,
            course_discipline as credit_category,

            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as int64) as grade_level,

            'college' as assessment_type,
            false as is_internal_assessment,
            'student' as assessment_scope,
            'college' as assessment_family,

            'Official' as test_type,

            case
                course_discipline when 'ENG' then 'Reading' when 'MATH' then 'Math'
            end as bucket_subject,
        from {{ ref("int_assessments__college_assessment") }}
    ),

    -- grain projection, not dup-masking
    -- One row per (scope, subject_area), matching Official college's per-subject
    -- grain, where Official uses `score_type` as `module_code` (for example
    -- 'sat_math'). Practice reads a parallel `module_code` (scope and subject
    -- area) from the practice model, so SAT Math and SAT Reading each get their
    -- own `assessment_key`.
    practice_assessments as (
        select distinct
            scope,
            subject_area,
            module_code,

            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as int64) as grade_level,

            'college' as assessment_type,
            false as is_internal_assessment,
            'student' as assessment_scope,
            'college' as assessment_family,

            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,

            'Practice' as test_type,

            scope as title,

            case
                when subject_area in ('EBRW', 'English', 'Reading')
                then 'Reading'
                when subject_area = 'Math'
                then 'Math'
            end as bucket_subject,
        from {{ ref("int_assessments__college_assessment_practice") }}
    ),

    -- grain projection, not dup-masking
    ap_assessments as (
        select distinct
            title,
            test_subject as subject_area,
            ps_ap_course_subject_code as module_code,

            cast(null as int64) as source_assessment_id,
            cast(null as string) as module_type,
            cast(null as int64) as grade_level,

            'ap' as assessment_type,
            'AP' as scope,
            false as is_internal_assessment,
            'student' as assessment_scope,
            'ap' as assessment_family,

            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as string) as test_type,
            cast(null as string) as bucket_subject,
        from {{ ref("int_assessments__ap_assessments") }}
    ),

    {%- set union_cols -%}
        assessment_type, source_assessment_id, title, subject_area, scope,
        module_code, module_type, grade_level, is_internal_assessment,
        assessment_scope, assessment_family, combined_academic_subject,
        aligned_academic_subject, credit_category, test_type, bucket_subject
    {%- endset %}

    -- trunk-ignore(sqlfluff/ST03): referenced by string in dbt_utils.deduplicate
    all_assessments_unioned as (
        select {{ union_cols }},
        from illuminate_assessments
        union all
        select {{ union_cols }},
        from state_nj_assessments
        union all
        select {{ union_cols }},
        from state_fl_assessments
        union all
        select {{ union_cols }},
        from iready_assessments
        union all
        select {{ union_cols }},
        from star_assessments
        union all
        select {{ union_cols }},
        from dibels_assessments
        union all
        select {{ union_cols }},
        from dibels_pm_assessments
        union all
        select {{ union_cols }},
        from college_assessments
        union all
        select {{ union_cols }},
        from practice_assessments
        union all
        select {{ union_cols }},
        from ap_assessments
    ),

    -- one row per assessment_key: collapses same-key rows that differ on
    -- non-key attributes, picking every attribute from a single row
    all_assessments as (
        {{
            dbt_utils.deduplicate(
                relation="all_assessments_unioned",
                partition_by="assessment_type, source_assessment_id, module_code, test_type",
                order_by="title",
            )
        }}
    )

select
    {{
        dbt_utils.generate_surrogate_key(
            [
                "assessment_type",
                "module_code",
                "source_assessment_id",
                "test_type",
            ]
        )
    }} as assessment_key,

    title,
    module_code,
    module_type,
    is_internal_assessment,
    assessment_family,
    combined_academic_subject,
    aligned_academic_subject,
    credit_category,
    source_assessment_id,
    test_type,
    bucket_subject,

    assessment_type as `type`,
    subject_area as academic_subject,
    scope as category,
    grade_level as grade_level_tested,
    assessment_scope as scope,
from all_assessments
