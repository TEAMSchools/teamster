with
    -- ADP business units, legal names as ADP spells them
    business_units as (
        select business_unit_code, business_unit_name,
        from
            unnest(
                [
                    struct(
                        'TEAM' as business_unit_code,
                        'TEAM Academy Charter School' as business_unit_name
                    ),
                    struct('KCNA', 'KIPP Cooper Norcross Academy'),
                    struct('KIPP_MIAMI', 'KIPP Miami'),
                    struct('KPAT', 'KIPP Paterson'),
                    struct('KIPP_TAF', 'KIPP TEAM and Family Schools Inc.')
                ]
            )
    )

select
    {{ dbt_utils.generate_surrogate_key(["business_unit_code"]) }} as region_key,

    business_unit_name as legal_entity,
    business_unit_code,

    /* All regions use America/New_York (Eastern) as reporting convention — */
    /* Miami observes ET in practice and FL permanent-EST has not taken effect */
    'America/New_York' as timezone,

    case
        business_unit_code
        when 'TEAM'
        then 'Newark'
        when 'KCNA'
        then 'Camden'
        when 'KIPP_MIAMI'
        then 'Miami'
        when 'KPAT'
        then 'Paterson'
        when 'KIPP_TAF'
        then 'TAF'
    end as `name`,

    case
        business_unit_code
        when 'TEAM'
        then 'kippnewark'
        when 'KCNA'
        then 'kippcamden'
        when 'KIPP_MIAMI'
        then 'kippmiami'
        when 'KPAT'
        then 'kipppaterson'
        when 'KIPP_TAF'
        then 'kipptaf'
    end as dagster_code_location,

    case business_unit_code when 'KIPP_MIAMI' then 'FL' else 'NJ' end as state,

    -- NJDOE codes. Miami's Florida numbers are not needed yet; TAF is not a
    -- school district.
    case
        business_unit_code
        when 'TEAM'
        then '7325'
        when 'KCNA'
        then '1799'
        when 'KPAT'
        then '7899'
    end as state_district_id,

    case
        business_unit_code
        when 'TEAM'
        then '965'
        when 'KCNA'
        then '111'
        when 'KPAT'
        then '925'
    end as state_school_id,
from business_units
