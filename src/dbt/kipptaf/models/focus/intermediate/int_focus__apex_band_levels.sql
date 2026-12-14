with
    union_relations as (
        {{
            dbt_utils.union_relations(
                relations=[
                    source("kippmiami_focus", "int_focus__apex_band_levels"),
                ]
            )
        }}
    )

-- a column added upstream reaches consumers only after this view rebuilds
-- trunk-ignore(sqlfluff/AM04): passes through every upstream column
select *, {{ extract_source_project("union_relations") }} as _dbt_source_project,
from union_relations
