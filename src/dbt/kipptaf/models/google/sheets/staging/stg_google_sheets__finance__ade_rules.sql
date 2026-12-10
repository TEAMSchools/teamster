-- trunk-ignore(sqlfluff/AM04): sheet columns are declared on the source
select *,
from {{ source("google_sheets", "src_google_sheets__finance__ade_rules") }}
where region is not null
