with
    parsed as (
        select
            * replace (
                safe.parse_datetime('%Y-%m-%d %H:%M', start_time) as start_time,
                safe.parse_datetime('%Y-%m-%d %H:%M', end_time) as end_time,
                safe.parse_datetime('%Y-%m-%d %H:%M', canceled_at) as canceled_at,
                safe.parse_datetime('%Y-%m-%d %H:%M', created_at) as created_at,
                safe.parse_datetime(
                    '%Y-%m-%d %H:%M', last_modified_at
                ) as last_modified_at,
                safe.parse_datetime('%Y-%m-%d %H:%M', logged_at) as logged_at
            ),
        from
            {{
                source(
                    "google_sheets",
                    "src_google_sheets__recruitment__interview_events",
                )
            }}
        where event_id is not null
    )

select
    -- trunk-ignore(sqlfluff/AM04): sheet columns are declared on the source
    *,

    -- trunk-ignore(sqlfluff/LT01): sqlfmt writes week( and sqlfluff wants week (
    date_trunc(date(start_time), week(monday)) as week_start,
from parsed
