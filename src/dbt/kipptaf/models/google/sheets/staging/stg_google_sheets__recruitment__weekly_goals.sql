-- trunk-ignore(sqlfluff/AM04): sheet columns are declared on the source
select * replace (parse_date('%Y-%m-%d', week_start_date) as week_start_date),
from {{ source("google_sheets", "src_google_sheets__recruitment__weekly_goals") }}
where week_start_date is not null
