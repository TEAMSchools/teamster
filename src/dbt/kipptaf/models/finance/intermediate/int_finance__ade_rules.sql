select
    region,
    academic_year,
    rounding_rule,
    rounding_status,
    status_as_of_rule,
    self_contained_handling,
    full_year_credit_date,
    notes,
from {{ ref("stg_google_sheets__finance__ade_rules") }}
