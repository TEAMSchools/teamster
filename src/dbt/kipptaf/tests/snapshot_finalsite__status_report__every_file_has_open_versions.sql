select _dbt_source_project, _dagster_partition_key,
from {{ ref("snapshot_finalsite__status_report") }}
group by _dbt_source_project, _dagster_partition_key
having countif(dbt_valid_to = '9999-12-31') = 0
