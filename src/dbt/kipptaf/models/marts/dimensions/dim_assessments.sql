with
    {%- set union_cols -%}
        assessment_type, source_assessment_id, title, subject_area, scope,
        module_code, module_type, grade_level, is_internal_assessment,
        assessment_scope, assessment_family, combined_academic_subject,
        aligned_academic_subject, credit_category, test_type, bucket_subject
    {%- endset %}

    all_assessments as (
        -- Member-grain: one row per actual Illuminate assessment_id. Bridge
        -- table `bridge_assessment_administration_members` maps each
        -- canonical-grain `dim_assessment_administrations` row to its member(s)
        -- via this dim's `assessment_key`.
        select
            m.source as assessment_type,
            m.assessment_id as source_assessment_id,
            m.title,
            m.subject_area,
            m.scope,
            m.module_code,
            m.module_type,
            m.grade_level_id - 1 as grade_level,
            m.is_internal_assessment,

            'enrollment' as assessment_scope,
            'internal' as assessment_family,

            cast(null as string) as combined_academic_subject,
            cast(null as string) as aligned_academic_subject,
            cast(null as string) as credit_category,
            cast(null as string) as test_type,

            m.bucket_subject,
        from {{ ref("int_assessments__assessments_members") }} as m
        where m.is_internal_assessment

        union all

        select {{ union_cols }},
        from {{ ref("int_assessments__administrations_union") }}
        where rn_assessment = 1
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
