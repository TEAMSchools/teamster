with
    live as (
        select {{ dbt_utils.star(from=ref("stg_finalsite__status_report")) }},
        from {{ ref("stg_finalsite__status_report") }}
    ),

    saved as (
        select {{ dbt_utils.star(from=ref("stg_finalsite__status_report")) }},
        from {{ ref("snapshot_finalsite__status_report") }}
        where dbt_valid_to = '9999-12-31'
    ),

    live_not_saved as (select *, from live {{ dbt.except() }} select *, from saved),

    saved_not_live as (select *, from saved {{ dbt.except() }} select *, from live)

select
    _dbt_source_relation,
    finalsite_enrollment_id,
    _dagster_partition_key,

    'live_not_saved' as which_diff,
from live_not_saved

union all

select
    _dbt_source_relation,
    finalsite_enrollment_id,
    _dagster_partition_key,

    'saved_not_live' as which_diff,
from saved_not_live
