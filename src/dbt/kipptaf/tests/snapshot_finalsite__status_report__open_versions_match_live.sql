{% set live_columns = dbt_utils.star(from=ref("stg_finalsite__status_report")) %}

with
    saved as (
        select {{ live_columns }},
        from {{ ref("snapshot_finalsite__status_report") }}
        where dbt_valid_to = '9999-12-31'
    ),

    live_not_saved as (
        select {{ live_columns }},
        from {{ ref("stg_finalsite__status_report") }} {{ dbt.except() }}
        select {{ live_columns }},
        from saved
    ),

    saved_not_live as (
        select {{ live_columns }},
        from saved {{ dbt.except() }}
        select {{ live_columns }},
        from {{ ref("stg_finalsite__status_report") }}
    )

select
    _dbt_source_project,
    finalsite_enrollment_id,
    _dagster_partition_key,

    'live_not_saved' as which_diff,
from live_not_saved

union all

select
    _dbt_source_project,
    finalsite_enrollment_id,
    _dagster_partition_key,

    'saved_not_live' as which_diff,
from saved_not_live
