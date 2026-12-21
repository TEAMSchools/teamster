select _dbt_source_relation, countif(dbt_valid_to = '9999-12-31') as open_versions,
from {{ ref("snapshot_finalsite__status_report") }}
group by _dbt_source_relation
having countif(dbt_valid_to = '9999-12-31') = 0
