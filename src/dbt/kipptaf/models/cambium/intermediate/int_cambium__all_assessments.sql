-- union_relations takes the district models' column superset at compile
with
    union_relations as (
        {{
            dbt_utils.union_relations(
                source_column_name="_dbt_source_relation_2",
                relations=[
                    source("kippnewark_cambium", "int_cambium__all_assessments"),
                    source("kippcamden_cambium", "int_cambium__all_assessments"),
                    source("kipppaterson_cambium", "int_cambium__all_assessments"),
                ],
            )
        }}
    )

select
    * except (_dbt_source_relation_2),
    {{ extract_source_project() }} as _dbt_source_project,
from union_relations
