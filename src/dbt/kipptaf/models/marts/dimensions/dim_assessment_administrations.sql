with
    -- the latest window that has started, per region, year and kind
    administrations_started as (
        select
            assessment_type,
            module_code,
            administered_date,
            academic_year,
            _dbt_source_project,
            administration_period,
            source_assessment_id,
            test_type,
            window_start_date,
            window_end_date,

            max(
                if(
                    window_start_date <= current_date('{{ var("local_timezone") }}'),
                    window_start_date,
                    null
                )
            ) over (
                partition by
                    academic_year, _dbt_source_project, assessment_type, test_type
            ) as latest_started_window_start_date,
        from {{ ref("int_assessments__administrations_union") }}
    )

select
    {{
        assessment_administration_key(
            "assessment_type",
            "module_code",
            "administered_date",
            "academic_year",
            "_dbt_source_project",
            "administration_period",
            "source_assessment_id",
            "test_type",
        )
    }} as assessment_administration_key,

    {{
        assessment_key(
            "assessment_type",
            "module_code",
            "source_assessment_id",
            "test_type",
        )
    }} as assessment_key,

    administered_date as administered_date_key,

    academic_year,
    _dbt_source_project,
    administration_period,
    source_assessment_id,
    test_type,
    window_start_date,
    window_end_date,

    -- T&L's Current rule on the Literacy Dashboard: a PM round stays current
    -- until the next round starts; a Benchmark window only while it is open
    case
        when assessment_type != 'dibels'
        then null
        when academic_year != {{ var("current_academic_year") }}
        then false
        when test_type = 'Progress Monitoring'
        -- no round has started yet in the region's year
        then coalesce(window_start_date = latest_started_window_start_date, false)
        when test_type = 'Benchmark'
        -- a window with no dates is not current
        then
            coalesce(
                window_start_date <= current_date('{{ var("local_timezone") }}')
                and window_end_date >= current_date('{{ var("local_timezone") }}'),
                false
            )
    end as is_current_administration,
from administrations_started
