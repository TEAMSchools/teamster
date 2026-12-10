-- a duplicated region and year has no correct row, so drop every copy
with
    counted as (
        select *, count(*) over (partition by region, academic_year) as rows_per_key,
        from {{ source("google_sheets", "src_google_sheets__finance__ade_rules") }}
        where region is not null
    )

-- trunk-ignore(sqlfluff/AM04): sheet columns are declared on the source
select * except (rows_per_key),
from counted
where rows_per_key = 1
