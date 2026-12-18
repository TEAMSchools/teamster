with
    business_units as (
        select
            ou.namecode.codevalue as business_unit_code,
            coalesce(ou.namecode.longname, ou.namecode.shortname) as legal_entity,
        from {{ ref("stg_adp_workforce_now__workers") }} as w
        cross join unnest(w.work_assignments) as wa
        cross join unnest(wa.assignedorganizationalunits) as ou
        where ou.typecode.codevalue = 'Business Unit'

        union all

        select
            ou.namecode.codevalue as business_unit_code,
            coalesce(ou.namecode.longname, ou.namecode.shortname) as legal_entity,
        from {{ ref("stg_adp_workforce_now__workers") }} as w
        cross join unnest(w.work_assignments) as wa
        cross join unnest(wa.homeorganizationalunits) as ou
        where ou.typecode.codevalue = 'Business Unit'
    )

-- one row per unmatched business unit, not one per work assignment
select distinct bu.business_unit_code, bu.legal_entity,
from business_units as bu
left join
    {{ ref("dim_regions") }} as r
    on bu.business_unit_code = r.business_unit_code
    and bu.legal_entity = r.legal_entity
where r.business_unit_code is null
