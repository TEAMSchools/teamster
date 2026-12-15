select
    -- trunk-ignore(sqlfluff/AM04): sheet columns are declared on the source
    * except (self_contained),

    self_contained as is_self_contained,

    fiscal_year - 1 as academic_year,
from
    {{
        source(
            "google_sheets", "src_google_sheets__finance__enrollment_targets_lookup"
        )
    }}
where fiscal_year is not null
