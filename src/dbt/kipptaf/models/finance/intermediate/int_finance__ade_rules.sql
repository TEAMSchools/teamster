with
    counted as (
        select
            region,
            academic_year,
            rounding_rule,
            rounding_status,
            self_contained_handling,
            full_year_credit_date,
            notes,

            count(*) over (partition by region, academic_year) as rows_per_key,
        from {{ ref("stg_google_sheets__finance__ade_rules") }}
    )

-- a repeated region and year has no correct row to keep, so the region gets no rule
-- for that year until the sheet is fixed
select
    region,
    academic_year,
    rounding_rule,
    rounding_status,
    self_contained_handling,
    full_year_credit_date,
    notes,
from counted
where rows_per_key = 1
