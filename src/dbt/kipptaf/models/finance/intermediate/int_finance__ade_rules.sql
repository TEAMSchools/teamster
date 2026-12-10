select region, academic_year, self_contained_handling, full_year_credit_date, notes,
from {{ ref("stg_google_sheets__finance__ade_rules") }}
