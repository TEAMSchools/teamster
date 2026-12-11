-- one row per region and academic year missing from the rules sheet
with
    expected as (
        select region, academic_year,
        from
            unnest(['Newark', 'Camden', 'Paterson', 'Miami']) as region,
            unnest(
                generate_array(
                    {{ var("current_academic_year") }} - 4,
                    {{ var("current_academic_year") }}
                )
            ) as academic_year
    )

select e.region, e.academic_year,
from expected as e
left join
    {{ ref("stg_google_sheets__finance__ade_rules") }} as r
    on e.region = r.region
    and e.academic_year = r.academic_year
where r.region is null
