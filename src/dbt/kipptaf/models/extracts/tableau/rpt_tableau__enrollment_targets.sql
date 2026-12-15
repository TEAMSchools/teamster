select
    et.location_key,
    et.academic_year,
    et.grade_level,
    et.is_self_contained,
    et.target_enrollment,
    et.financial_model_enrollment as target_ade,

    l.`name` as school_name,

    r.`name` as region_name,
from {{ ref("int_tableau__enrollment_targets") }} as et
left join {{ ref("dim_locations") }} as l on et.location_key = l.location_key
left join {{ ref("dim_regions") }} as r on l.region_key = r.region_key
-- 5-year trend window: the current academic year and the 4 before it
where et.academic_year >= {{ var("current_academic_year") }} - 4
