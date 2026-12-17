with
    -- 1 pass over members: regions come from every member of the group, and
    -- the attributes from the canonical member, which is always in its own
    -- group (members picks the group's min assessment_id)
    canonical as (
        select
            m.source,
            rg.canonical_assessment_id,

            array_agg(distinct rg.region order by rg.region) as regions_array,

            max(
                if(m.assessment_id = rg.canonical_assessment_id, m.title, null)
            ) as title,
            max(
                if(
                    m.assessment_id = rg.canonical_assessment_id,
                    m.administered_at,
                    null
                )
            ) as administered_date,
            max(
                if(m.assessment_id = rg.canonical_assessment_id, m.subject_area, null)
            ) as subject_area,
            max(
                if(m.assessment_id = rg.canonical_assessment_id, m.scope, null)
            ) as scope,
            max(
                if(m.assessment_id = rg.canonical_assessment_id, m.module_code, null)
            ) as module_code,
            max(
                if(m.assessment_id = rg.canonical_assessment_id, m.module_type, null)
            ) as module_type,
            max(
                if(m.assessment_id = rg.canonical_assessment_id, m.academic_year, null)
            ) as academic_year,
            max(
                if(
                    m.assessment_id = rg.canonical_assessment_id,
                    m.academic_year_clean,
                    null
                )
            ) as academic_year_clean,
            max(
                if(m.assessment_id = rg.canonical_assessment_id, m.grade_level_id, null)
            ) as grade_level_id,
        from {{ ref("int_assessments__assessments_members") }} as m
        cross join unnest(m.region_groups) as rg
        group by m.source, rg.canonical_assessment_id
    )

select
    source,
    canonical_assessment_id,
    regions_array,
    title,
    administered_date,
    subject_area,
    scope,
    module_code,
    module_type,
    academic_year,
    academic_year_clean,
    grade_level_id,

    grade_level_id - 1 as grade_level,
from canonical
