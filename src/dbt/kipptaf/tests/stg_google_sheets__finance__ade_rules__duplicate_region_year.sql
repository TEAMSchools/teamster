-- depends_on: {{ ref("stg_google_sheets__finance__ade_rules") }}
-- one row per region and academic year that repeats on the rules sheet
select region, academic_year, count(*) as row_count,
from {{ source("google_sheets", "src_google_sheets__finance__ade_rules") }}
where region is not null
group by region, academic_year
having count(*) > 1
