with
    agl_dedup as (
        select assessment_id, min(grade_level_id) as grade_level_id,
        from {{ ref("stg_illuminate__dna_assessments__assessment_grade_levels") }}
        group by assessment_id
    ),

    extended as (
        select
            a.assessment_id,
            a.title,
            a.academic_year,
            a.academic_year_clean,
            a.scope,
            a.creator_first_name,
            a.creator_last_name,
            a.performance_band_set_id,
            a.assessment_type,
            a.tags,

            iae.module_code,
            iae.module_type,
            iae.module_sequence,
            iae.illuminate_grade_level_id as tagged_grade_level_id,
            iae.regions_assessed,
            iae.regions_assessed_array,
            iae.regions_report_card,
            iae.regions_progress_report,

            'illuminate' as `source`,

            coalesce(iae.administered_at, a.administered_at) as administered_at,
            coalesce(iae.subject, a.subject_area) as subject_area,
            coalesce(
                iae.illuminate_grade_level_id, agl.grade_level_id
            ) as grade_level_id,

            if(iae.assessment_id is not null, true, false) as is_internal_assessment,
            if(iae.regions_assessed = 'Miami', true, false) as is_florida_assessment,
        from {{ ref("int_illuminate__assessments") }} as a
        left join
            {{ ref("stg_google_appsheet__illuminate_assessments_extension") }} as iae
            on a.assessment_id = iae.assessment_id
            and iae.source = 'illuminate'
        left join agl_dedup as agl on a.assessment_id = agl.assessment_id

        union all

        -- Apex is Miami-only, so it is internal and Florida with or without a tag
        select
            aa.assessment_id,
            aa.title,

            aa.academic_year + 1 as academic_year,

            aa.academic_year as academic_year_clean,

            cast(null as string) as scope,
            cast(null as string) as creator_first_name,
            cast(null as string) as creator_last_name,

            aa.band_set_id as performance_band_set_id,

            cast(null as string) as assessment_type,
            cast(null as string) as tags,

            iae.module_code,
            iae.module_type,
            iae.module_sequence,
            iae.illuminate_grade_level_id as tagged_grade_level_id,

            coalesce(iae.regions_assessed, 'Miami') as regions_assessed,
            -- staging gives [] for a blank cell, which coalesce would keep
            if(
                array_length(iae.regions_assessed_array) > 0,
                iae.regions_assessed_array,
                ['Miami']
            ) as regions_assessed_array,

            iae.regions_report_card,
            iae.regions_progress_report,

            'apex' as `source`,

            coalesce(iae.administered_at, aa.administered_at) as administered_at,
            coalesce(iae.subject, aa.subject_area) as subject_area,

            iae.illuminate_grade_level_id as grade_level_id,

            true as is_internal_assessment,
            true as is_florida_assessment,
        from {{ ref("int_focus__apex_assessments") }} as aa
        left join
            {{ ref("stg_google_appsheet__illuminate_assessments_extension") }} as iae
            on aa.assessment_id = iae.assessment_id
            and iae.source = 'apex'
        -- keep in step with int_assessments__scaffold (apex_tested)
        where aa.academic_year >= 2026
    ),

    -- extended is read once: 1 row per member and assessed region, and 1 row
    -- with a null region for a member with no regions
    region_copies as (
        select
            e.*,
            region,
            region_offset,

            coalesce(region_offset, 0) as region_position,

            -- only internal members with a region get region groups
            e.is_internal_assessment and region_offset is not null as has_region_group,

            -- untagged Apex assessments share null tags, so grouping them would
            -- merge unrelated assessments; each is its own canonical group
            if(
                e.source = 'illuminate',
                min(e.assessment_id) over (
                    partition by
                        e.source,
                        e.is_internal_assessment,
                        e.is_florida_assessment,
                        e.academic_year,
                        e.scope,
                        e.subject_area,
                        e.module_code,
                        e.grade_level_id,
                        region,
                        region_offset is null
                ),
                e.assessment_id
            ) as canonical_assessment_id,
        from extended as e
        left join unnest(e.regions_assessed_array) as region
        with
        offset as region_offset
    ),

    region_groups as (
        select
            *,

            array_agg(struct(region, canonical_assessment_id)) over (
                partition by source, assessment_id, has_region_group
                order by region
                rows between unbounded preceding and unbounded following
            ) as region_groups_all,
        from region_copies
    ),

    -- grain projection, not dup-masking: the crosswalk maps each subject area
    -- to 1 discipline
    subject_disciplines as (
        select distinct illuminate_subject_area as subject_area, discipline,
        from {{ ref("stg_google_sheets__assessments__course_subject_crosswalk") }}
        where illuminate_subject_area is not null
    )

select
    c.source,
    c.assessment_id,
    c.title,
    c.academic_year,
    c.academic_year_clean,
    c.scope,
    c.creator_first_name,
    c.creator_last_name,
    c.performance_band_set_id,
    c.assessment_type,
    c.tags,
    c.module_code,
    c.module_type,
    c.module_sequence,
    c.tagged_grade_level_id,
    c.regions_assessed,
    c.regions_assessed_array,
    c.regions_report_card,
    c.regions_progress_report,
    c.administered_at,
    c.subject_area,
    c.grade_level_id,
    c.is_internal_assessment,

    if(c.has_region_group, c.region_groups_all, null) as region_groups,

    case
        sd.discipline when 'ELA' then 'Reading' when 'Math' then 'Math'
    end as bucket_subject,
from region_groups as c
left join subject_disciplines as sd on c.subject_area = sd.subject_area
-- back to 1 row per member
where c.region_position = 0
