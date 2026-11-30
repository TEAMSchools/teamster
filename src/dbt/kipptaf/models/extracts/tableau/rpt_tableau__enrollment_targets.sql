select
    et.location_key,
    et.academic_year,
    et.grade_level,
    et.target_enrollment,

    r.`name` as region_name,

    l.`name` as school_name,

    -- TODO(#6003): read the targets sheet's self-contained column once it exists
    false as is_self_contained,

    et.financial_model_enrollment as target_ade,
from {{ ref("int_finance__enrollment_targets") }} as et
left join {{ ref("dim_locations") }} as l on et.location_key = l.location_key
left join {{ ref("dim_regions") }} as r on l.region_key = r.region_key
where et.academic_year >= {{ var("current_academic_year") }} - 4
