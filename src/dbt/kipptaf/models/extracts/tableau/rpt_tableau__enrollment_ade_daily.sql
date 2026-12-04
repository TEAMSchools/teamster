select
    f.enrollment_ade_daily_key,
    f.rounding_rule,
    f.location_key,
    f.academic_year,
    f.date_key,
    f.grade_level,
    f.is_self_contained,
    f.special_education_code,
    f.is_ell,
    f.meal_eligibility,
    f.is_out_of_district,
    f.resident_district_code,
    f.is_target_self_contained,
    f.next_school_date,
    f.built_timestamp,
    f.n_students_enrolled,
    f.n_students_504_enrolled,
    f.daily_membership,
    f.membership_days_to_date,
    f.ade_so_far,
    f.projected_ade,
    f.projected_ade_rounded,
    f.official_projected_ade,

    l.`name` as school_name,
    l.abbreviation as school_abbreviation,

    r.`name` as region_name,

    ru.rounding_status,
    ru.notes as ade_rule_notes,
from {{ ref("fct_enrollment_ade_daily") }} as f
left join {{ ref("dim_locations") }} as l on f.location_key = l.location_key
left join {{ ref("dim_regions") }} as r on l.region_key = r.region_key
left join
    {{ ref("int_finance__ade_rules") }} as ru
    on r.`name` = ru.region
    and f.academic_year = ru.academic_year
